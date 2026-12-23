"""Which folder a run belongs to, decided per process and never written in a config (SPEC_18 S18.8.1).

Order: an explicit `--workspace`, then the harness project-folder variables the descriptors declare (`project_dir_env_vars`), then the MCP client's
roots, then the process working directory. The plugin folder, the user's home folder and a filesystem root are never a project.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping, NamedTuple
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

import yaml

NOT_A_PROJECT = "ERR-WORKSPACE-NOT-A-PROJECT"
NEXT_ACTION = "Open your project folder in your assistant and run /architect-onboard again."


class Resolution(NamedTuple):
    path: Path
    source: str  # explicit | env:<NAME> | roots | cwd


class NotAProject(ValueError):
    def __init__(self, path: Path, why: str) -> None:
        super().__init__(f"{NOT_A_PROJECT}: {path} is {why}")
        self.path, self.why = path, why


def project_dir_vars(plugin_root: Path) -> list[str]:
    """Every project-folder variable a shipped descriptor declares, in descriptor-name order, each once."""
    names: list[str] = []
    for descriptor in sorted((plugin_root / "contracts" / "harnesses").glob("*.yml")):
        try:
            document = yaml.safe_load(descriptor.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        for name in document.get("project_dir_env_vars") or []:
            if isinstance(name, str) and name not in names:
                names.append(name)
    return names


def refusal(path: Path, plugin_root: Path) -> str | None:
    """Why `path` cannot be a project folder, or None."""
    resolved = path.resolve()
    if resolved == Path(resolved.anchor):
        return "a filesystem root"
    if resolved == Path.home().resolve():
        return "your home folder"
    if resolved == plugin_root.resolve():
        return "the plugin's own folder"
    return None


def roots_from_result(result: Any) -> list[Path]:
    """Folders named by a `roots/list` answer (`file://` URIs); other schemes are ignored."""
    paths: list[Path] = []
    for root in (result or {}).get("roots") or [] if isinstance(result, Mapping) else []:
        uri = root.get("uri") if isinstance(root, Mapping) else None
        parsed = urlparse(uri) if isinstance(uri, str) else None
        if parsed and parsed.scheme == "file":
            local = url2pathname(unquote(parsed.path))
            if parsed.netloc and parsed.netloc != "localhost":
                local = f"//{parsed.netloc}{local}"
            paths.append(Path(local))
    return paths


def from_environment(plugin_root: Path, environ: Mapping[str, str] | None = None) -> Resolution | None:
    env = os.environ if environ is None else environ
    for name in project_dir_vars(plugin_root):
        value = env.get(name, "")
        if value and Path(value).expanduser().is_dir():
            return Resolution(Path(value).expanduser().resolve(), f"env:{name}")
    return None


def resolve(plugin_root: Path, *, explicit: str | None = None, environ: Mapping[str, str] | None = None, roots: list[Path] | None = None, cwd: Path | None = None) -> Resolution:
    """The folder and where it came from; raises `NotAProject` for a folder that cannot hold a run."""
    found = Resolution(Path(explicit).expanduser().resolve(), "explicit") if explicit else None
    found = found or from_environment(plugin_root, environ)
    if found is None:
        first = next((root for root in roots or [] if root.is_dir()), None)
        found = Resolution(first.resolve(), "roots") if first else Resolution((cwd or Path.cwd()).resolve(), "cwd")
    why = refusal(found.path, plugin_root) if found.source != "explicit" else None
    if why:
        raise NotAProject(found.path, why)
    return found
