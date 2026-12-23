"""The durable trust root of a workspace: an ed25519 key pair kept outside the workspace (decision D-25, task M12-07).

The private key lives in the user's own platform key store (P05-08, S01.4), never in the workspace; a signature names
the key that made it (``ed25519:<key id>:<base64>``); the public key is exported into the workspace so a later process,
or another machine, can verify without the private key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.domain.errors import SecurityError

PRIVATE_NAME = "ed25519.key"
ERR_KEY = "ERR-UNAUTHORIZED-WRITE"

KEY_ALGORITHM = "ed25519"
DEFAULT_ID_HEX_LENGTH = 16
DEFAULT_DIR_MODE = 0o700
DEFAULT_FILE_MODE = 0o600
DEFAULT_PUBLIC_EXPORT_DIR = "keys"
DEFAULT_STORE_OVERRIDE_ENV = "AAF_KEY_STORE"
DEFAULT_RUN_KEY_CONTEXT = "aaf-run-key/v1"
DEFAULT_KEY_STORE_TEMPLATES: Mapping[str, str] = {
    "windows": "%LOCALAPPDATA%/architect-agent-framework/keys/{workspace_id}",
    "darwin": "~/Library/Application Support/architect-agent-framework/keys/{workspace_id}",
    "linux": "$XDG_STATE_HOME/architect-agent-framework/keys/{workspace_id}",
}
_UNEXPANDED_VAR_RE = re.compile(r"%[^%]+%|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\{[^}]+\}")


def _validate_resolved_key_dir(raw: str, platform_name: str) -> Path:
    """Fail closed when a resolved key-store path is relative or still contains unexpanded tokens (S01.4)."""
    if not raw or _UNEXPANDED_VAR_RE.search(raw) or raw.startswith("~"):
        raise SecurityError(
            ERR_KEY,
            f"key store directory must be fully expanded without unresolved variables; got {raw!r}",
        )
    candidate = Path(raw)
    is_abs = (
        candidate.is_absolute()
        or (platform_name == "windows" and PureWindowsPath(raw).is_absolute())
        or (platform_name in {"linux", "darwin"} and PurePosixPath(raw).is_absolute())
    )
    if not is_abs:
        raise SecurityError(
            ERR_KEY,
            f"key store directory must be an absolute path outside cwd; got relative path {raw!r}",
        )
    return candidate


def loose_bits(actual: int, declared: int) -> int:
    """The permission bits ``actual`` grants that ``declared`` does not.

    A pure comparison, so it is provable on a platform that keeps no POSIX modes. Zero means the mode is the declared
    one or stricter, which is safe: fewer permissions never lets another local user in.
    """
    return actual & ~declared & 0o777


@dataclass(frozen=True)
class KeyPolicy:
    id_hex_length: int = DEFAULT_ID_HEX_LENGTH
    dir_mode: int = DEFAULT_DIR_MODE
    file_mode: int = DEFAULT_FILE_MODE
    public_export_dir: str = DEFAULT_PUBLIC_EXPORT_DIR
    store: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_KEY_STORE_TEMPLATES))
    store_override_env: str = DEFAULT_STORE_OVERRIDE_ENV
    run_key_context: str = DEFAULT_RUN_KEY_CONTEXT

    @classmethod
    def from_policy(cls, policy: Mapping[str, object] | None = None) -> KeyPolicy:
        """Build a ``KeyPolicy`` from an optional policy mapping, defaulting to module constants (P05-08)."""
        if not policy:
            return cls()
        approval = policy.get("human_approval")
        if not isinstance(approval, Mapping):
            return cls()
        key = approval.get("key")
        store = approval.get("key_store")
        if not isinstance(key, Mapping):
            key = {}
        if not isinstance(store, Mapping):
            store = DEFAULT_KEY_STORE_TEMPLATES
        algorithm = key.get("algorithm", KEY_ALGORITHM)
        if algorithm != KEY_ALGORITHM:
            raise SecurityError(ERR_KEY, f"unsupported key algorithm {algorithm!r}")
        return cls(
            id_hex_length=int(key.get("id_hex_length", DEFAULT_ID_HEX_LENGTH)),
            dir_mode=int(str(key.get("dir_mode", f"0{DEFAULT_DIR_MODE:o}")), 8),
            file_mode=int(str(key.get("file_mode", f"0{DEFAULT_FILE_MODE:o}")), 8),
            public_export_dir=str(key.get("public_export_dir", DEFAULT_PUBLIC_EXPORT_DIR)),
            store={str(k): str(v) for k, v in store.items()},
            store_override_env=str(key.get("store_override_env", DEFAULT_STORE_OVERRIDE_ENV)),
            run_key_context=str(key.get("run_key_context", DEFAULT_RUN_KEY_CONTEXT)),
        )

    def key_dir(self, workspace_id: str, platform: str | None = None, env: Mapping[str, str] | None = None) -> Path:
        """Where this machine keeps the keys of ``workspace_id``: platform constant with safe fallbacks (S01.4)."""
        name = {"win32": "windows", "darwin": "darwin"}.get(platform or sys.platform, "linux")
        environ = dict(os.environ if env is None else env)
        if self.store_override_env and environ.get(self.store_override_env):
            override_raw = environ[self.store_override_env]
            if override_raw.startswith("~"):
                override_raw = str(Path.home()) + override_raw[1:]
            return _validate_resolved_key_dir(override_raw, name) / workspace_id
        template = self.store[name].replace("{workspace_id}", workspace_id)
        if name == "windows" and "%LOCALAPPDATA%" in template and not environ.get("LOCALAPPDATA"):
            template = template.replace("%LOCALAPPDATA%", str(Path.home() / "AppData" / "Local"))
        if name == "linux" and "$XDG_STATE_HOME" in template and not environ.get("XDG_STATE_HOME"):
            template = template.replace("$XDG_STATE_HOME", str(Path.home() / ".local" / "state"))
        for variable, value in environ.items():
            if value:
                template = template.replace(f"%{variable}%", value).replace(f"${variable}", value)
        if template.startswith("~"):
            template = str(Path.home()) + template[1:]
        return _validate_resolved_key_dir(template, name)


def key_id_of(public_raw: bytes, length: int) -> str:
    return hashlib.sha256(public_raw).hexdigest()[:length]


def _public_raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


class TrustRoot:
    """Create or load the key pair in ``key_dir``; sign with it; export its public half."""

    def __init__(self, key_dir: Path, policy: KeyPolicy, workspace_root: Path | None = None) -> None:
        self.key_dir = key_dir.resolve()
        self.policy = policy
        if workspace_root is not None and self.key_dir.is_relative_to(workspace_root.resolve()):
            raise SecurityError(ERR_KEY, "the private key must live outside the workspace")
        self._private: Ed25519PrivateKey | None = None

    @property
    def private_path(self) -> Path:
        return self.key_dir / PRIVATE_NAME

    def exists(self) -> bool:
        return self.private_path.is_file()

    def ensure(self) -> str:
        """Create the key pair when there is none; return its key id."""
        if not self.exists():
            self.key_dir.mkdir(parents=True, exist_ok=True)
            self._restrict(self.key_dir, self.policy.dir_mode)
            pem = Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
            try:
                fd = os.open(self.private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, self.policy.file_mode)
            except FileExistsError:
                return self.key_id
            with os.fdopen(fd, "wb") as handle:
                handle.write(pem)
            self._restrict(self.private_path, self.policy.file_mode)
        return self.key_id

    @staticmethod
    def _restrict(path: Path, mode: int) -> None:
        if os.name != "nt":  # Windows keeps the user-profile ACL; POSIX modes do not apply there
            path.chmod(mode)

    def _check_modes(self) -> None:
        """Refuse to sign when the key or its directory is looser than the policy declares (threat ``T-06``).

        Creation applies ``dir_mode``/``file_mode`` once; nothing stops a later ``chmod`` from widening them. The modes
        are therefore re-read on every load, and any permission bit the declared mode does not grant - for ``0600``/
        ``0700`` that is every group and other bit - is a refusal, so a key another local user could read or replace does
        not sign. A *stricter* mode is accepted: fewer permissions never lets another user in. Windows keeps the
        user-profile ACL instead of POSIX modes, so there is no mode to compare and the check is skipped there rather
        than faked.
        """
        if os.name == "nt":
            return
        for path, declared, label in (
            (self.private_path, self.policy.file_mode, "file"),
            (self.key_dir, self.policy.dir_mode, "directory"),
        ):
            try:
                actual = stat.S_IMODE(path.stat().st_mode)
            except OSError as exc:
                raise SecurityError(ERR_KEY, f"the signing key {label} cannot be inspected; nothing can be signed") from exc
            extra = loose_bits(actual, declared)
            if extra:
                raise SecurityError(
                    ERR_KEY,
                    f"the signing key {label} {path.name} has mode {actual:04o}, which grants {extra:04o} that the "
                    f"declared {declared:04o} does not; another local user may read or replace the key, so nothing is "
                    f"signed. Recovery: chmod {declared:04o} '{path}' or rotate the key.",
                )

    def _key(self) -> Ed25519PrivateKey:
        if self._private is None:
            if not self.exists():
                raise SecurityError(ERR_KEY, "the workspace signing key is missing; nothing can be signed")
            self._check_modes()
            loaded = serialization.load_pem_private_key(self.private_path.read_bytes(), password=None)
            if not isinstance(loaded, Ed25519PrivateKey):
                raise SecurityError(ERR_KEY, "the workspace key is not an ed25519 key")
            self._private = loaded
        return self._private

    @property
    def public_raw(self) -> bytes:
        return _public_raw(self._key().public_key())

    @property
    def key_id(self) -> str:
        return key_id_of(self.public_raw, self.policy.id_hex_length)

    def derived_secret(self, context: str) -> bytes:
        """A 32-byte secret bound to this key and to ``context`` (HMAC of the context under the private key)."""
        raw = self._key().private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        return hmac.new(raw, context.encode("utf-8"), hashlib.sha256).digest()

    def export_public(self, directory: Path) -> Path:
        """Write ``<key id>.pub`` (base64 of the raw public key) into ``directory`` and return its path."""
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{self.key_id}.pub"
        body = base64.b64encode(self.public_raw).decode("ascii") + "\n"
        if target.is_file() and target.read_text(encoding="utf-8") == body:
            return target
        atomic_write(target, body)
        return target
