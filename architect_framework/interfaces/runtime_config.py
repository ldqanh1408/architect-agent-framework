"""The runtime's effective configuration: what `architect-runtime config` and `doctor` print (P02-05, SPEC_07 S07.3).

Only settings the runtime itself reads are listed: the workspace, the harness, the decision rail (JEV) and its limits. Each row
names the value, the layer that won (`declared_default`, `contract`, `environment`, `argument`, `detected`) and the module that
reads it. A key is reported as SET or UNSET and never echoed. The Console's port, bind host and page size are not here: they
belong to the frozen Console and are resolved by it. P02-22 adds the rail mode, the decision model and the key files (SPEC_04 S04.3).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.decision_rail import resolve_decision_timeout
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.utils.credential_patterns import clean_env_secret
from architect_framework.interfaces.bootstrap import (
    build_decision_gateway,
    code_index_config,
    display_decision_url,
    harness_registry_for,
    jev_transport_defaults,
    key_store_for,
)

PRECEDENCE = ["declared_default", "contract", "user_file", "workspace_file", "environment"]
_RAIL_ORIGIN = {"env": "environment", "workspace": "workspace_file", "user": "user_file", "default": "declared_default"}
KEY_ENV_NAMES = ("AAF_DECISION_API_KEY",)
_TRANSPORT = "architect_framework/infrastructure/llm/jev_transport.py"


def _row(setting: str, kind: str, value: Any, origin: str, consumer: str, help_text: str) -> dict[str, Any]:
    return {"setting": setting, "kind": kind, "value": value, "origin": origin, "consumer": consumer, "help": help_text}


def _env(environ: Mapping[str, str], *names: str) -> str:
    for name in names:
        value = clean_env_secret(environ.get(name))
        if value:
            return value
    return ""


def runtime_configuration(
    workspace: Path | str,
    plugin_root: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
    harness: str | None = None,
) -> dict[str, Any]:
    """Resolve the runtime settings for ``workspace``; ``environ`` defaults to the process environment."""
    env = os.environ if environ is None else environ
    root = Path(plugin_root).resolve() if plugin_root else Path(__file__).resolve().parents[2]
    folder = Path(workspace).resolve()

    try:
        harness_id, harness_source = harness_registry_for(root, folder).detect_with_source(environ=env, workspace_root=folder, explicit=harness)
    except (OSError, ValueError, KeyError) as exc:  # an ambiguous or unreadable host is reported, never guessed
        harness_id, harness_source = None, f"unresolved: {type(exc).__name__}"

    endpoint = _env(env, "AAF_JEV_ENDPOINT")
    model = _env(env, "AAF_JEV_MODEL")
    store = key_store_for(folder, home)
    composition = build_decision_gateway(folder, env, home)
    dmodel = composition.model
    timeout, timeout_origin = resolve_decision_timeout(dmodel.kind, env)
    jev_timeout, jev_timeout_origin = resolve_decision_timeout("jev", env)
    decision_key = store.find("decision", env)
    registry = "architect_framework/infrastructure/harnesses/registry.py"
    rail, rail_choice = composition.setting, composition.choice
    rail_module = "architect_framework/application/decision_rail.py"
    default_endpoint, default_model, max_state_chars = jev_transport_defaults()
    if dmodel.kind == "jev":
        active_model, model_origin = model or default_model, "environment" if model else "declared_default"
        active_url, url_origin = "", "declared_default"
    else:
        active_model, model_origin = dmodel.model_id, _RAIL_ORIGIN[dmodel.model_id_source]
        active_url, url_origin = display_decision_url(dmodel.kind, dmodel.base_url), _RAIL_ORIGIN[dmodel.base_url_source]
    bin_env, config_key, codegraph_bin, codegraph_origin = code_index_config(folder, env, home)
    cfg_rel = f"{layout_for(folder).root_name}/config.json"

    settings = [
        _row("workspace.root", "str", str(folder), "argument", "architect_framework/interfaces/cli/main.py", "The folder the command runs on (--workspace, default the current folder)."),
        _row("harness.id", "str", harness_id, "detected", registry, "The host the runtime detected from its session signals and config folders."),
        _row("harness.detection_source", "str", harness_source, "detected", registry, "How the host was found: explicit, detected or fallback."),
        _row("rail.mode", "str", rail.mode, _RAIL_ORIGIN[rail.source], rail_module, f"auto, a or b: AAF_DECISION_RAIL, then the workspace {cfg_rel}, then ~/{cfg_rel}; set with `config set decision-rail`."),
        _row("rail.effective", "str", rail_choice.rail, "detected", rail_module, f"The rail asked first for decisions ({rail_choice.reason}); a failing Rail A falls to Rail B with a recorded reason."),
        _row("rail.decision_model", "str", dmodel.kind, _RAIL_ORIGIN[dmodel.source], rail_module, "jev or openai-compatible (AAF_DECISION_MODEL, then the workspace and user config); `config set decision-model`."),
        _row("rail.decision_model_id", "str", active_model, model_origin, rail_module, "The active decision model ID (AAF_DECISION_MODEL_ID for openai-compatible, AAF_JEV_MODEL for JEV)."),
        _row("rail.decision_base_url", "str", active_url, url_origin, rail_module, "The https base URL of an openai-compatible model (AAF_DECISION_BASE_URL); empty for jev."),
        _row("rail.decision_key", "secret", "SET" if decision_key.value else "UNSET", _RAIL_ORIGIN.get({"env": "env", "workspace": "workspace", "user": "user"}.get(decision_key.source, "default")), _TRANSPORT, f"From {', '.join(KEY_ENV_NAMES)}, then the workspace and user key files; reported as SET or UNSET and never echoed."),
        _row("rail.jev_endpoint", "str", display_decision_url("jev", endpoint) or default_endpoint, "environment" if endpoint else "declared_default", _TRANSPORT, "AAF_JEV_ENDPOINT overrides the default endpoint of the JEV judge."),
        _row("rail.jev_model", "str", model or default_model, "environment" if model else "declared_default", _TRANSPORT, "AAF_JEV_MODEL overrides the default JEV model."),
        _row("limits.decision_timeout_s", "float", timeout, timeout_origin, rail_module, "Seconds to wait for the active decision model (AAF_DECISION_TIMEOUT)."),
        _row("limits.jev_timeout_s", "float", jev_timeout, jev_timeout_origin, _TRANSPORT, "JEV uses AAF_DECISION_TIMEOUT, then AAF_JEV_TIMEOUT."),
        _row("limits.jev_max_state_chars", "int", max_state_chars, "declared_default", _TRANSPORT, "Characters of a decision's state sent to the judge; longer text is cut."),
        _row("limits.lease_ttl_s", "int", setting("lease_ttl_s"), "contract", "architect_framework/application/kernel/lease_store.py", "Seconds a worker lease lives."),
        _row("limits.context_token_budget", "int", setting("context_token_budget"), "contract", "architect_framework/application/kernel/context_broker.py", "Tokens per context pack."),
        _row("limits.max_sections_per_pack", "int", setting("max_sections_per_pack"), "contract", "architect_framework/application/kernel/context_broker.py", "Sections per context pack."),
        _row("limits.max_pages_per_batch", "int", setting("max_pages_per_batch"), "contract", "architect_framework/application/stages/stage3_wave.py", "Pages per wave batch."),
        _row("limits.coverage_pass_threshold", "float", setting("coverage_pass_threshold"), "contract", "architect_framework/application/stages/stage1_coverage.py", "Minimum fraction for coverage to pass."),
        _row("limits.codegraph_init_timeout_s", "int", setting("codegraph_init_timeout_s"), "contract", "architect_framework/infrastructure/code_index/codegraph_adapter.py", "Seconds allowed for CodeGraph indexing."),
        _row("limits.codegraph_version_timeout_s", "int", setting("codegraph_version_timeout_s"), "contract", "architect_framework/infrastructure/code_index/codegraph_adapter.py", "Seconds allowed to check CodeGraph version."),
        _row("limits.acl_timeout_s", "int", setting("acl_timeout_s"), "contract", "architect_framework/infrastructure/llm/key_store.py", "Seconds allowed for a Windows ACL operation."),
        _row("code_index.binary", "str", codegraph_bin, codegraph_origin, "architect_framework/infrastructure/code_index/codegraph_adapter.py", f"The CodeGraph 1.6.5 binary: {bin_env}, then \"{config_key}\" in the workspace and user config.json, then PATH; never downloaded."),
    ]
    return {"precedence": list(PRECEDENCE), "settings": settings}


__all__ = ["PRECEDENCE", "runtime_configuration"]
