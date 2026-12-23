"""Where the decision keys live (SPEC_04 S04.3, SPEC_12 S12.1 #2 and #21): the only module that opens ``secrets.json``.

A key is found, first wins, in the environment, in the workspace ``.aaf/secrets.json`` and in the user's ``~/.aaf/secrets.json``. The
file is written atomically with owner-only permissions (mode 0600 on POSIX, an owner-only ACL on Windows), a workspace file always
sits in a folder whose ``.gitignore`` is ``*``, and a file anyone else can read is ignored and reported, never used. A key value is
returned to the transport that needs it and nowhere else: every report here carries a *source*, never the value.
"""

from __future__ import annotations

import getpass
import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from architect_framework.domain.errors import PipelineError
from architect_framework.domain.utils.aaf_dir import ensure_aaf_dir
from architect_framework.domain.utils.credential_patterns import clean_env_secret

SECRETS_NAME = "secrets.json"
DECISION_KEY_ENV = "AAF_DECISION_API_KEY"
KEYS: dict[str, dict[str, object]] = {
    "decision": {"env": (DECISION_KEY_ENV,), "field": "decision_api_key"},
}
SOURCES = ("env", "workspace", "user")


@dataclass(frozen=True)
class FoundKey:
    value: str  # never put this in a report; reports use `label`
    source: str  # env | workspace | user | "" when there is none

    @property
    def label(self) -> str:
        return {"env": "set (env)", "workspace": "set (workspace file)", "user": "set (user file)"}.get(self.source, "missing")


def _name(name: str) -> dict[str, object]:
    if name not in KEYS:
        raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"key name must be one of {', '.join(KEYS)}, not {name!r}")
    return KEYS[name]


def _windows_problem(path: Path) -> str:
    """Anything on the ACL besides this user, SYSTEM and the Administrators makes the file readable by others."""
    from architect_framework.application.runtime_defaults import setting  # noqa: PLC0415

    try:
        done = subprocess.run(["icacls", str(path)], capture_output=True, text=True, timeout=setting("acl_timeout_s"), check=False)
    except (OSError, subprocess.SubprocessError):
        return "its permissions could not be checked (icacls unavailable)"
    if done.returncode != 0:
        return "its permissions could not be checked (icacls failed)"
    me = getpass.getuser().lower()
    allowed_exact = {"nt authority\\system", "builtin\\administrators", "system", "administrators"}
    extra = []
    for line in done.stdout.splitlines():
        head = line.replace(str(path), "", 1).strip()
        if ":(" not in head:
            continue
        principal = head.split(":(", 1)[0].strip().lower()
        if principal.endswith("\\" + me) or principal == me or principal in allowed_exact:
            continue
        extra.append(principal)
    return f"it is readable by others ({', '.join(sorted(set(extra)))})" if extra else ""


def permission_problem(path: Path) -> str:
    """Why ``path`` is not owner-only, or an empty string."""
    if not path.exists():
        return ""
    if os.name == "nt":
        return _windows_problem(path)
    mode = path.stat().st_mode & 0o777
    return f"it is readable by others (mode {mode:o}, expected 600)" if mode & 0o077 else ""


def _owner_only(path: Path) -> None:
    if os.name == "nt":
        from architect_framework.application.runtime_defaults import setting  # noqa: PLC0415

        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{getpass.getuser()}:F"], capture_output=True, text=True, timeout=setting("acl_timeout_s"), check=False)
    else:
        path.chmod(0o600)


class KeyStore:
    def __init__(self, workspace: Path | str, home: Path | str | None = None) -> None:
        from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

        self.paths = {
            "workspace": layout_for(workspace).path("secrets"),
            "user": (Path(home) if home is not None else Path.home()) / ".aaf" / SECRETS_NAME,
        }

    # -- reading ----------------------------------------------------------------------------
    def _read(self, source: str) -> dict[str, str]:
        path = self.paths[source]
        if not path.is_file() or path.is_symlink() or permission_problem(path):
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}

    @staticmethod
    def from_env(name: str, env: Mapping[str, str]) -> FoundKey:
        """Look up only the selected provider's environment keys."""
        spec = _name(name)
        for variable in spec["env"]:  # type: ignore[union-attr]
            value = clean_env_secret(env.get(variable))
            if value:
                return FoundKey(value, "env")
        return FoundKey("", "")

    def find(self, name: str, environ: Mapping[str, str] | None = None) -> FoundKey:
        """The key and where it came from: env, then the workspace file, then the user file."""
        found = self.from_env(name, os.environ if environ is None else environ)
        if found.value:
            return found
        spec = _name(name)
        for source in ("workspace", "user"):
            value = self._read(source).get(str(spec["field"]), "").strip()
            if value:
                return FoundKey(value, source)
        return FoundKey("", "")

    def problems(self) -> list[dict[str, str]]:
        """Every secrets file that exists and is readable by others: doctor reports these as errors."""
        found = []
        for source, path in self.paths.items():
            reason = permission_problem(path)
            if reason:
                found.append({"file": source, "problem": reason})
        return found

    # -- writing ----------------------------------------------------------------------------
    def _write(self, source: str, data: dict[str, str]) -> Path:
        path = self.paths[source]
        ensure_aaf_dir(path.parent)
        handle, temp_name = tempfile.mkstemp(prefix=".secrets-", suffix=".tmp", dir=path.parent)
        temp = Path(temp_name)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
            _owner_only(temp)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def _current(self, source: str) -> dict[str, str]:
        path = self.paths[source]
        if not path.is_file():
            return {}
        problem = permission_problem(path)
        if problem:
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} {problem}; fix its permissions or remove it, it was not changed")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} is not readable JSON ({type(exc).__name__}); it was not changed") from exc
        if not isinstance(data, dict):
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"{path} is not a JSON object; it was not changed")
        return {k: v for k, v in data.items() if isinstance(v, str)}

    def set(self, name: str, value: str, *, here: bool) -> Path:
        value = (value or "").strip()
        if not value or any(ch in value for ch in "\r\n"):
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", "the key is empty or spans several lines; nothing was written")
        source = "workspace" if here else "user"
        data = self._current(source)
        data[str(_name(name)["field"])] = value
        return self._write(source, data)

    def remove(self, name: str, *, here: bool) -> bool:
        """Remove the key from the workspace (``here``) or user file; True when there was one."""
        source = "workspace" if here else "user"
        data = self._current(source)
        field = str(_name(name)["field"])
        if field not in data:
            return False
        del data[field]
        self._write(source, data)
        return True


__all__ = ["DECISION_KEY_ENV", "KEYS", "SECRETS_NAME", "SOURCES", "FoundKey", "KeyStore", "permission_problem"]
