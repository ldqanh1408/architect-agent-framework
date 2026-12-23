"""Which rail settles a decision: the mode, where it was set, and what it means (SPEC_04 S04.3, P02-14).

``auto`` is Rail A (the decision model) when its key is found and Rail B (a reviewer job through the harness) otherwise; ``a`` asks
Rail A and falls to Rail B with a recorded reason when it cannot answer; ``b`` never calls Rail A. The mode is read, first found
wins, from ``AAF_DECISION_RAIL``, the workspace ``.aaf/config.json``, the user ``~/.aaf/config.json`` and then the default.
A value that is not one of the three modes is skipped and named in ``note``: a typo must not silently pick a rail.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.utils.aaf_dir import base_url_problem, ensure_aaf_dir

RAIL_MODES = ("auto", "a", "b")
DEFAULT_MODE = "auto"
ENV_NAME = "AAF_DECISION_RAIL"
CONFIG_KEY = "decision_rail"
# Why Rail A did not settle a decision and Rail B was asked (S04.3 Failure). The gateway names the same six.
FALLBACK_REASONS = ("timeout", "http_4xx", "http_5xx", "malformed", "key_missing", "abstain")


@dataclass(frozen=True)
class RailSetting:
    mode: str
    source: str  # env | workspace | user | default
    note: str = ""  # which layers were skipped and why; empty when none was


@dataclass(frozen=True)
class RailChoice:
    rail: str  # "a" | "b": the rail asked first
    reason: str


def workspace_config_path(workspace: Path) -> Path:
    return Path(workspace) / ".aaf" / "config.json"


def user_config_path(home: Path | None = None) -> Path:
    return (home if home is not None else Path.home()) / ".aaf" / "config.json"


def _mode_of(value: object) -> str | None:
    text = str(value).strip().lower() if isinstance(value, str) else ""
    return text if text in RAIL_MODES else None


def _read_config(path: Path) -> tuple[dict[str, object] | None, str]:
    if not path.is_file():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "is not readable JSON"
    return (data, "") if isinstance(data, dict) else (None, "is not a JSON object")


def _config_layers(workspace: Path | None, home: Path | None) -> tuple[tuple[str, Path], ...]:
    # Package import has no trusted workspace. Resolve only explicit environment settings there.
    if workspace is None:
        return ()
    return (("workspace", workspace_config_path(workspace)), ("user", user_config_path(home)))


def resolve_rail_setting(workspace: Path | None, environ: Mapping[str, str] | None = None, home: Path | None = None) -> RailSetting:
    """The mode and the layer it came from. ``environ`` and ``home`` default to nothing the caller did not pass in."""
    env = environ or {}
    skipped: list[str] = []
    raw = str(env.get(ENV_NAME) or "").strip()
    if raw:
        mode = _mode_of(raw)
        if mode:
            return RailSetting(mode, "env", "; ".join(skipped))
        skipped.append(f"{ENV_NAME}={raw!r} is not one of {', '.join(RAIL_MODES)}")
    for layer, path in _config_layers(workspace, home):
        data, problem = _read_config(path)
        if data is None:
            skipped.append(f"the {layer} config {problem}")
            continue
        if CONFIG_KEY not in data:
            continue
        mode = _mode_of(data[CONFIG_KEY])
        if mode:
            return RailSetting(mode, layer, "; ".join(skipped))
        skipped.append(f"the {layer} config has an unknown {CONFIG_KEY}")
    return RailSetting(DEFAULT_MODE, "default", "; ".join(skipped))


def write_rail_setting(mode: str, workspace: Path, *, here: bool, home: Path | None = None) -> Path:
    """Write the mode to the workspace file (``here``) or the user file, keeping every other key; refuse what it cannot keep."""
    chosen = _mode_of(mode)
    if chosen is None:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"decision-rail must be one of {', '.join(RAIL_MODES)}, not {mode!r}")
    path = workspace_config_path(workspace) if here else user_config_path(home)
    data, problem = _read_config(path)
    if data is None:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} {problem}; fix or remove it, it was not changed")
    data[CONFIG_KEY] = chosen
    ensure_aaf_dir(path.parent)
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return path


DEFAULT_DECISION_TIMEOUT_S = 60.0


def resolve_decision_timeout(kind: str, environ: Mapping[str, str]) -> tuple[float, str]:
    """Use the first valid timeout for this provider and report its configuration layer."""
    names = ("AAF_DECISION_TIMEOUT", "AAF_JEV_TIMEOUT") if kind == "jev" else ("AAF_DECISION_TIMEOUT",)
    for name in names:
        try:
            seconds = float(environ.get(name, ""))
        except ValueError:
            continue
        if math.isfinite(seconds) and seconds > 0:
            return seconds, "environment"
    return DEFAULT_DECISION_TIMEOUT_S, "declared_default"


MODEL_KINDS = ("jev", "openai-compatible")
MODEL_ENV = {"kind": "AAF_DECISION_MODEL", "base_url": "AAF_DECISION_BASE_URL", "model_id": "AAF_DECISION_MODEL_ID"}
MODEL_KEYS = {"kind": "decision_model", "base_url": "decision_base_url", "model_id": "decision_model_id"}


@dataclass(frozen=True)
class DecisionModel:
    """The model behind Rail A (S04.3): JEV, or an openai-compatible endpoint the user named."""

    kind: str
    base_url: str = ""
    model_id: str = ""
    source: str = "default"  # the layer that chose the kind
    note: str = ""
    model_id_source: str = "default"
    base_url_source: str = "default"

    @property
    def endpoint_host(self) -> str:
        from urllib.parse import urlsplit

        if self.kind == "jev":
            return "api.typesafe.ai"
        if base_url_problem(self.base_url):
            return "invalid"
        return urlsplit(self.base_url).hostname or "invalid"

    @property
    def label(self) -> str:
        return "jev" if self.kind == "jev" else f"your model {self.model_id}, not measured"

    def record(self) -> dict[str, str]:
        """What a receipt keeps: the kind, the model id and the endpoint host; never a key."""
        return {"kind": self.kind, "model_id": self.model_id or "jev", "endpoint_host": self.endpoint_host}


def resolve_decision_model(workspace: Path | None, environ: Mapping[str, str] | None = None, home: Path | None = None) -> DecisionModel:
    """env > workspace config > user config > default `jev`, the same order as the rail; each field is chosen by its own layer."""
    env = environ or {}
    layers: list[tuple[str, Mapping[str, object]]] = [("env", {MODEL_KEYS[k]: str(env.get(v) or "").strip() for k, v in MODEL_ENV.items()})]
    notes: list[str] = []
    for layer, path in _config_layers(workspace, home):
        data, problem = _read_config(path)
        if data is None:
            notes.append(f"the {layer} config {problem}")
            continue
        layers.append((layer, data))
    chosen: dict[str, str] = {}
    sources: dict[str, str] = {}
    for field_name, key in MODEL_KEYS.items():
        for layer, data in layers:
            value = str(data.get(key) or "").strip() if isinstance(data.get(key), (str, type(None))) else ""
            if value:
                chosen[field_name], sources[field_name] = value, layer
                break
    kind = chosen.get("kind", "jev")
    if kind not in MODEL_KINDS:
        notes.append(f"decision_model {kind!r} is not one of {', '.join(MODEL_KINDS)}; using jev")
        kind = "jev"
    if kind == "jev":
        return DecisionModel(kind, source=sources.get("kind", "default"), note="; ".join(notes))
    return DecisionModel(
        kind,
        base_url=chosen.get("base_url", ""),
        model_id=chosen.get("model_id", ""),
        source=sources.get("kind", "default"),
        note="; ".join(notes),
        model_id_source=sources.get("model_id", "default"),
        base_url_source=sources.get("base_url", "default"),
    )


def write_decision_model(kind: str, workspace: Path, *, base_url: str = "", model_id: str = "", here: bool, home: Path | None = None) -> Path:
    """Write the decision model to the workspace file (``here``) or the user file; `jev` clears the other two fields."""
    if kind not in MODEL_KINDS:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"decision-model must be one of {', '.join(MODEL_KINDS)}, not {kind!r}")
    if kind == "openai-compatible":
        if not base_url or not model_id:
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", "openai-compatible needs both --base-url and --model")
        problem = base_url_problem(base_url)
        if problem:
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", problem)
    elif base_url or model_id:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", "--base-url and --model only go with openai-compatible")
    path = workspace_config_path(workspace) if here else user_config_path(home)
    data, problem = _read_config(path)
    if data is None:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} {problem}; fix or remove it, it was not changed")
    for key in MODEL_KEYS.values():
        data.pop(key, None)
    data[MODEL_KEYS["kind"]] = kind
    if kind == "openai-compatible":
        data[MODEL_KEYS["base_url"]], data[MODEL_KEYS["model_id"]] = base_url, model_id
    ensure_aaf_dir(path.parent)
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def effective_rail(setting: RailSetting, *, key_present: bool) -> RailChoice:
    """The rail asked first. Mode ``a`` without a key is Rail B with the reason ``key_missing``."""
    if setting.mode == "b":
        return RailChoice("b", "configured")
    if setting.mode == "a":
        return RailChoice("a", "configured") if key_present else RailChoice("b", "key_missing")
    return RailChoice("a", "auto: the decision key was found") if key_present else RailChoice("b", "auto: no decision key found")


__all__ = [
    "DEFAULT_DECISION_TIMEOUT_S",
    "DecisionModel",
    "FALLBACK_REASONS",
    "MODEL_KINDS",
    "RAIL_MODES",
    "RailChoice",
    "RailSetting",
    "base_url_problem",
    "effective_rail",
    "resolve_decision_model",
    "resolve_decision_timeout",
    "resolve_rail_setting",
    "user_config_path",
    "workspace_config_path",
    "write_decision_model",
    "write_rail_setting",
]
