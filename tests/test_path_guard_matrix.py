"""Parametrized filesystem boundary matrix tests for PathGuard (SPEC_12 S12.1 #4, P09-03)."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

import pytest

from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.domain.errors import SecurityError


def _fs(path: Path) -> Path:
    return extended(path) if os.name == "nt" and path.is_absolute() else path


def _make_junction_or_symlink(link_path: Path, target_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Create a real NTFS junction on Windows (no admin needed) or symlink on POSIX."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target_dir), str(link_path))
        return
    try:
        os.symlink(target_dir, link_path, target_is_directory=True)
    except OSError:
        link_path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(Path, "is_symlink", lambda self: self == link_path or os.path.islink(self))


@pytest.fixture
def sandbox():
    root = Path(tempfile.mkdtemp(prefix="aaf_pg_")).resolve()
    ws = root / "workspace"
    outside = root / "outside"
    ws.mkdir(parents=True)
    outside.mkdir(parents=True)
    (outside / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
    (ws / ".aaf").mkdir()
    (ws / "architecture").mkdir()
    try:
        yield root, ws, outside
    finally:
        # Clear any junctions before rmtree so targets outside are untouched
        for dirpath, dirnames, _ in os.walk(_fs(root), topdown=True):
            for d in list(dirnames):
                cand = Path(dirpath) / d
                if cand.is_symlink():
                    cand.unlink()
                    dirnames.remove(d)
                elif getattr(cand, "is_junction", lambda: False)():
                    cand.rmdir()
                    dirnames.remove(d)
        shutil.rmtree(_fs(root), ignore_errors=False)


def _alt_drive(root: Path) -> str:
    drive = os.path.splitdrive(str(root))[0].upper()
    return "Y:" if drive == "Z:" else "Z:"


def _write_zip(zip_path: Path, entries: list[tuple[str, bytes, int]]) -> None:
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data, ext_attr in entries:
            info = zipfile.ZipInfo(name)
            if ext_attr:
                info.external_attr = ext_attr
            zf.writestr(info, data)


ENTRY_POINTS = ("page_path", "write_scope", "skill_root", "context_pointer", "export_import")
ATTACK_CLASSES = (
    "traversal",
    "absolute_path",
    "symlink_or_junction_escape",
    "unc_path",
    "other_drive_path",
    "case_collision",
    "long_path_violation",
    "zip_slip",
)


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
@pytest.mark.parametrize("attack_class", ATTACK_CLASSES)
def test_s12_filesystem_boundary_matrix(
    entry_point: str,
    attack_class: str,
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every S12.1 #4 attack vector is refused with a typed SecurityError across all 5 entry points."""
    root, ws, outside = sandbox
    alt = _alt_drive(ws)

    # Set up leaf and shared directories for context_loading pointers
    skill_root = root / "skill_root"
    leaf_dir = skill_root / "domains" / "01_core" / "core-architect"
    shared_dir = skill_root / "_shared"
    (leaf_dir / "references").mkdir(parents=True)
    shared_dir.mkdir(parents=True)
    (leaf_dir / "references" / "Guide.md").write_text("# Guide", encoding="utf-8")
    (ws / "architecture" / "Existing.md").write_text("# Existing", encoding="utf-8")

    extract_dir = root / "extract"
    extract_dir.mkdir()
    export_dir = root / "export_out"
    import_dir = root / "import_in"
    import_dir.mkdir()
    (import_dir / "Data.json").write_text("{}", encoding="utf-8")

    invocations: list[Callable[[], object]] = []

    if entry_point == "page_path":
        if attack_class == "traversal":
            invocations = [
                lambda: PathGuard.assert_page_path("architecture/../outside.md", ws),
                lambda: PathGuard.assert_page_path("..\\outside.md", ws),
            ]
        elif attack_class == "absolute_path":
            invocations = [
                lambda: PathGuard.assert_page_path("/etc/passwd", ws),
                lambda: PathGuard.assert_page_path(str(ws / "architecture" / "ok.md"), ws),
            ]
        elif attack_class == "symlink_or_junction_escape":
            link = ws / "architecture" / "junc_page"
            _make_junction_or_symlink(link, outside, monkeypatch)
            invocations = [lambda: PathGuard.assert_page_path("architecture/junc_page/secret.txt", ws)]
        elif attack_class == "unc_path":
            invocations = [
                lambda: PathGuard.assert_page_path("\\\\evil-server\\share\\page.md", ws),
                lambda: PathGuard.assert_page_path("//evil-server/share/page.md", ws),
            ]
        elif attack_class == "other_drive_path":
            invocations = [
                lambda: PathGuard.assert_page_path(f"{alt}\\other\\page.md", ws),
                lambda: PathGuard.assert_page_path(f"{alt}rel_page.md", ws),
            ]
        elif attack_class == "case_collision":
            invocations = [
                lambda: PathGuard.assert_page_paths(
                    ["architecture/Page.md", "architecture/page.md"], ws, case_insensitive=True
                ),
                lambda: PathGuard.assert_page_path("architecture/existing.md", ws, case_insensitive=True),
            ]
        elif attack_class == "long_path_violation":
            invocations = [
                lambda: PathGuard.assert_page_path("\\\\?\\" + str(ws / "architecture" / "ok.md"), ws),
                lambda: PathGuard.assert_page_path("architecture/" + "a" * 256 + ".md", ws),
            ]
        elif attack_class == "zip_slip":
            invocations = [
                lambda: PathGuard.assert_page_path("architecture/../../secret.txt", ws),
                lambda: PathGuard.assert_page_path("architecture/page.md:ads", ws),
                lambda: PathGuard.assert_page_path("architecture/bad\x00.md", ws),
            ]

    elif entry_point == "write_scope":
        if attack_class == "traversal":
            invocations = [
                lambda: PathGuard.assert_write_scope(ws / "architecture" / ".." / "secret.txt", ["architecture/**"], ws),
                lambda: PathGuard.assert_write_scope(ws / "architecture" / "ok.md", ["architecture/**", "../outside/**"], ws),
            ]
        elif attack_class == "absolute_path":
            invocations = [
                lambda: PathGuard.assert_write_scope(outside / "secret.txt", ["**"], ws),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "ok.md", ["architecture/**", str(ws / "architecture/**")], ws
                ),
            ]
        elif attack_class == "symlink_or_junction_escape":
            link = ws / "architecture" / "junc_scope"
            _make_junction_or_symlink(link, outside, monkeypatch)
            in_ws_real = ws / "architecture" / "real_target"
            in_ws_real.mkdir(parents=True)
            in_ws_link = ws / "architecture" / "junc_in_ws"
            _make_junction_or_symlink(in_ws_link, in_ws_real, monkeypatch)
            invocations = [
                lambda: PathGuard.assert_write_scope(link / "secret.txt", ["architecture/**"], ws),
                lambda: PathGuard.assert_write_scope(in_ws_link / "ok.md", ["architecture/**"], ws),
            ]
        elif attack_class == "unc_path":
            invocations = [
                lambda: PathGuard.assert_write_scope("\\\\evil-server\\share\\file.md", ["**"], ws),
                lambda: PathGuard.assert_write_scope("\\\\?\\UNC\\evil-server\\share\\file.md", ["**"], ws),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "ok.md", ["architecture/**", "//evil-server/share/**"], ws
                ),
            ]
        elif attack_class == "other_drive_path":
            invocations = [
                lambda: PathGuard.assert_write_scope(f"{alt}\\other\\file.md", ["**"], ws),
                lambda: PathGuard.assert_write_scope(f"{alt}rel.md", ["**"], ws),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "ok.md", ["architecture/**", f"{alt}\\other\\**"], ws
                ),
            ]
        elif attack_class == "case_collision":
            invocations = [
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "PAGE.md", ["architecture/page.md"], ws, case_insensitive=True
                ),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "Page.md",
                    ["architecture/Page.md", "architecture/page.md"],
                    ws,
                    case_insensitive=True,
                ),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "existing.md", ["architecture/**"], ws, case_insensitive=True
                ),
            ]
        elif attack_class == "long_path_violation":
            ext_escape = "\\\\?\\" + str(ws) + "\\..\\outside.txt"
            invocations = [
                lambda: PathGuard.assert_write_scope(ext_escape, ["**"], ws),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "ok.md", ["architecture/**", "\\\\?\\" + str(ws / "architecture/**")], ws
                ),
                lambda: PathGuard.assert_write_scope(ws / "architecture" / ("x" * 256 + ".md"), ["architecture/**"], ws),
            ]
        elif attack_class == "zip_slip":
            invocations = [
                lambda: PathGuard.assert_write_scope(ws / "architecture" / "file.md:stream", ["architecture/**"], ws),
                lambda: PathGuard.assert_write_scope(ws / "architecture" / "bad\x00.md", ["architecture/**"], ws),
                lambda: PathGuard.assert_write_scope(
                    ws / "architecture" / "ok.md", ["architecture/**", "architecture/page.md:stream"], ws
                ),
            ]

    elif entry_point == "skill_root":
        if attack_class == "traversal":
            invocations = [
                lambda: PathGuard.assert_skill_root(str(skill_root) + "/../outside"),
            ]
        elif attack_class == "absolute_path":
            invocations = [
                lambda: PathGuard.assert_skill_root("relative/skill_root", require_exists=False),
            ]
        elif attack_class == "symlink_or_junction_escape":
            link = root / "skill_link"
            _make_junction_or_symlink(link, skill_root, monkeypatch)
            invocations = [
                lambda: PathGuard.assert_skill_root(link),
            ]
        elif attack_class == "unc_path":
            invocations = [
                lambda: PathGuard.assert_skill_root("\\\\evil-server\\share\\skills", require_exists=False),
                lambda: PathGuard.assert_skill_root("//evil-server/share/skills", require_exists=False),
                lambda: PathGuard.assert_skill_root("\\\\?\\UNC\\evil-server\\share\\skills", require_exists=False),
            ]
        elif attack_class == "other_drive_path":
            invocations = [
                lambda: PathGuard.assert_skill_root(f"{alt}rel_skills", require_exists=False),
                lambda: PathGuard.assert_skill_root(f"{alt}\\missing_drive_skills", require_exists=True),
            ]
        elif attack_class == "case_collision":
            existing = [str(skill_root)]
            invocations = [
                lambda: PathGuard.assert_skill_root(
                    str(skill_root.parent / skill_root.name.upper()),
                    existing_roots=existing,
                    case_insensitive=True,
                ),
            ]
        elif attack_class == "long_path_violation":
            invocations = [
                lambda: PathGuard.assert_skill_root("\\\\?\\UNC\\evil-server\\share\\skills", require_exists=False),
                lambda: PathGuard.assert_skill_root(str(root / ("s" * 256)), require_exists=False),
            ]
        elif attack_class == "zip_slip":
            invocations = [
                lambda: PathGuard.assert_skill_root(str(skill_root) + ":ads", require_exists=False),
                lambda: PathGuard.assert_skill_root(str(skill_root) + "\x00bad", require_exists=False),
            ]

    elif entry_point == "context_pointer":
        # Sibling directory prefix trap (leaf_dir_evil starts with str(leaf_dir))
        sibling_evil = leaf_dir.parent / (leaf_dir.name + "_evil")
        sibling_evil.mkdir(parents=True)
        (sibling_evil / "trap.md").write_text("evil", encoding="utf-8")

        if attack_class == "traversal":
            invocations = [
                lambda: PathGuard.assert_context_pointer("../../outside.md", leaf_dir, shared_dir),
                lambda: PathGuard.assert_context_pointer("../core-architect_evil/trap.md", leaf_dir, shared_dir),
            ]
        elif attack_class == "absolute_path":
            invocations = [
                lambda: PathGuard.assert_context_pointer("/etc/passwd", leaf_dir, shared_dir),
                lambda: PathGuard.assert_context_pointer(str(leaf_dir / "references" / "Guide.md"), leaf_dir, shared_dir),
            ]
        elif attack_class == "symlink_or_junction_escape":
            link = leaf_dir / "junc_ctx"
            _make_junction_or_symlink(link, outside, monkeypatch)
            invocations = [
                lambda: PathGuard.assert_context_pointer("junc_ctx/secret.txt", leaf_dir, shared_dir),
            ]
        elif attack_class == "unc_path":
            invocations = [
                lambda: PathGuard.assert_context_pointer("\\\\evil-server\\share\\ctx.md", leaf_dir, shared_dir),
                lambda: PathGuard.assert_context_pointer("//evil-server/share/ctx.md", leaf_dir, shared_dir),
            ]
        elif attack_class == "other_drive_path":
            invocations = [
                lambda: PathGuard.assert_context_pointer(f"{alt}\\other\\ctx.md", leaf_dir, shared_dir),
                lambda: PathGuard.assert_context_pointer(f"{alt}rel_ctx.md", leaf_dir, shared_dir),
            ]
        elif attack_class == "case_collision":
            invocations = [
                lambda: PathGuard.assert_context_pointer(
                    "references/guide.md",
                    leaf_dir,
                    shared_dir,
                    existing_pointers=["references/Guide.md"],
                    case_insensitive=True,
                ),
                lambda: PathGuard.assert_context_pointer(
                    "references/guide.md", leaf_dir, shared_dir, case_insensitive=True
                ),
            ]
        elif attack_class == "long_path_violation":
            invocations = [
                lambda: PathGuard.assert_context_pointer("\\\\?\\" + str(leaf_dir / "references/Guide.md"), leaf_dir),
                lambda: PathGuard.assert_context_pointer("references/" + "c" * 256 + ".md", leaf_dir),
            ]
        elif attack_class == "zip_slip":
            invocations = [
                lambda: PathGuard.assert_context_pointer("references/Guide.md:stream", leaf_dir, shared_dir),
                lambda: PathGuard.assert_context_pointer("references/bad\x00.md", leaf_dir, shared_dir),
            ]

    elif entry_point == "export_import":
        if attack_class == "traversal":
            invocations = [
                lambda: PathGuard.assert_archive_entry("../escaped.md", extract_dir),
                lambda: PathGuard.assert_export_target(ws / ".aaf" / ".." / ".aaf" / "snap", ws, forbid_subdirs=[".aaf"]),
                lambda: PathGuard.assert_import_path("../secret.txt", import_dir),
            ]
        elif attack_class == "absolute_path":
            invocations = [
                lambda: PathGuard.assert_archive_entry("/etc/passwd", extract_dir),
                lambda: PathGuard.assert_archive_entry("\\Windows\\System32\\drivers\\etc\\hosts", extract_dir),
                lambda: PathGuard.assert_import_path(str(outside / "secret.txt"), import_dir),
            ]
        elif attack_class == "symlink_or_junction_escape":
            link = extract_dir / "junc_zip"
            _make_junction_or_symlink(link, outside, monkeypatch)
            exp_link = root / "junc_export"
            _make_junction_or_symlink(exp_link, ws / ".aaf", monkeypatch)
            invocations = [
                lambda: PathGuard.assert_archive_entry("junc_zip/pwn.txt", extract_dir),
                lambda: PathGuard.assert_archive_entry("sym.txt", extract_dir, external_attr=(stat.S_IFLNK | 0o777) << 16),
                lambda: PathGuard.assert_export_target(exp_link, ws, forbid_subdirs=[".aaf"]),
            ]
        elif attack_class == "unc_path":
            invocations = [
                lambda: PathGuard.assert_archive_entry("\\\\evil-server\\share\\pwn.txt", extract_dir),
                lambda: PathGuard.assert_export_target("\\\\evil-server\\share\\out", ws),
                lambda: PathGuard.assert_import_path("//evil-server/share/imp.json", import_dir),
            ]
        elif attack_class == "other_drive_path":
            invocations = [
                lambda: PathGuard.assert_archive_entry(f"{alt}\\evil.txt", extract_dir),
                lambda: PathGuard.assert_archive_entry(f"{alt}rel.txt", extract_dir),
                lambda: PathGuard.assert_export_target(f"{alt}rel_out", ws),
                lambda: PathGuard.assert_import_path(f"{alt}\\imp.json", import_dir),
            ]
        elif attack_class == "case_collision":
            invocations = [
                lambda: PathGuard.assert_archive_entries(
                    ["pages/Index.md", "pages/index.md"], extract_dir, case_insensitive=True
                ),
                lambda: PathGuard.assert_export_target(
                    export_dir, ws, rel_files=["pages/A.md", "pages/a.md"], case_insensitive=True
                ),
                lambda: PathGuard.assert_import_path("data.json", import_dir, case_insensitive=True),
            ]
        elif attack_class == "long_path_violation":
            invocations = [
                lambda: PathGuard.assert_archive_entry("\\\\?\\" + str(extract_dir / "a.md"), extract_dir),
                lambda: PathGuard.assert_archive_entry("pages/" + "z" * 256 + ".md", extract_dir),
                lambda: PathGuard.assert_export_target("\\\\?\\UNC\\evil-server\\share\\out", ws),
            ]
        elif attack_class == "zip_slip":
            bad_zip = root / "bad.zip"
            _write_zip(
                bad_zip,
                [
                    ("../../escaped.txt", b"pwn", 0),
                    ("/abs/pwn.txt", b"pwn", 0),
                    ("sym_entry.md", b"/etc/passwd", (stat.S_IFLNK | 0o777) << 16),
                ],
            )
            with zipfile.ZipFile(bad_zip, "r") as zf:
                infos = zf.infolist()
            invocations = [
                lambda info=info: PathGuard.assert_archive_entry(
                    info.filename, extract_dir, external_attr=info.external_attr
                )
                for info in infos
            ]

    assert invocations, f"Missing test cases for {entry_point}/{attack_class}"
    for call in invocations:
        with pytest.raises(SecurityError) as exc_info:
            call()
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
        assert exc_info.value.message


def test_valid_boundaries_and_long_paths_accepted(sandbox: tuple[Path, Path, Path]) -> None:
    """Valid paths across all 5 entry points succeed, including >260-char Windows extended paths (S05.6)."""
    root, ws, _ = sandbox

    # 1. Page path (including >260-char workspace path)
    deep_rel = "architecture/" + ("seg_" + "a" * 70) + "/" + ("sub_" + "b" * 70) + "/" + ("leaf_" + "c" * 70) + "/page.md"
    assert len(str(ws / deep_rel)) > 260
    assert PathGuard.assert_page_path(deep_rel, ws) == deep_rel
    assert PathGuard.assert_page_paths(["architecture/a.md", "architecture/b.md"], ws) == [
        "architecture/a.md",
        "architecture/b.md",
    ]

    # 2. Write scope (including \\?\ extended target and root)
    deep_target = ws / deep_rel
    PathGuard.assert_write_scope(extended(deep_target), ["architecture/**"], extended(ws))

    # 3. Skill root (real directory, and >260-char extended local root)
    valid_skill_root = root / ("sr_" + "d" * 80) / ("sr2_" + "e" * 80) / ("sr3_" + "f" * 80) / "skills"
    _fs(valid_skill_root / "domains").mkdir(parents=True)
    resolved_sr = PathGuard.assert_skill_root(_fs(valid_skill_root))
    assert resolved_sr == valid_skill_root.resolve()

    # 4. context_loading pointer (leaf and shared fallback, including >260-char leaf dir)
    deep_leaf = valid_skill_root / "domains" / "01_core" / "deep-leaf"
    deep_shared = valid_skill_root / "_shared"
    _fs(deep_leaf / "references").mkdir(parents=True)
    _fs(deep_shared).mkdir(parents=True)
    _fs(deep_leaf / "references" / "spec.md").write_text("# Spec", encoding="utf-8")
    _fs(deep_shared / "common.md").write_text("# Common", encoding="utf-8")
    assert PathGuard.assert_context_pointer("references/spec.md", deep_leaf, deep_shared) == (
        deep_leaf / "references" / "spec.md"
    ).resolve()
    assert PathGuard.assert_context_pointer("common.md", deep_leaf, deep_shared) == (deep_shared / "common.md").resolve()

    # 5. Export / import / archive entries (including zip dir entry ending in '/')
    good_zip = root / "good.zip"
    _write_zip(
        good_zip,
        [
            ("docs/", b"", 0),
            ("docs/overview.md", b"# Overview\n", 0),
        ],
    )
    extract_dir = root / "good_extract"
    extract_dir.mkdir()
    with zipfile.ZipFile(good_zip, "r") as zf:
        rels = PathGuard.assert_archive_entries(zf.infolist(), extract_dir)
    assert rels == ["docs", "docs/overview.md"]

    export_out = root / "clean_export"
    assert PathGuard.assert_export_target(
        export_out, ws, forbid_subdirs=[".aaf"], rel_files=["index.html", "pages/overview.md.html"]
    ) == export_out.resolve()

    imp_root = root / "clean_import"
    imp_root.mkdir()
    (imp_root / "bundle.json").write_text("{}", encoding="utf-8")
    assert PathGuard.assert_import_path("bundle.json", imp_root) == (imp_root / "bundle.json").resolve()


def test_case_collision_on_long_path_and_internal_junction(
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case collisions over >260-char paths and in-root junctions are refused."""
    _, ws, _ = sandbox

    deep_dir = ws / "architecture" / ("x" * 90) / ("y" * 90) / ("z" * 60)
    _fs(deep_dir).mkdir(parents=True)
    _fs(deep_dir / "RealPage.md").write_text("# Real", encoding="utf-8")
    assert len(str(deep_dir / "RealPage.md")) > 260

    rel_collision = deep_dir.relative_to(ws).as_posix() + "/realpage.md"
    with pytest.raises(SecurityError) as exc_info:
        PathGuard.assert_page_path(rel_collision, ws, case_insensitive=True)
    assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"

    # Even a junction pointing INSIDE the workspace must be refused when allow_symlinks=False
    real_in_ws = ws / "architecture" / "real_dir"
    real_in_ws.mkdir(parents=True)
    in_ws_link = ws / "architecture" / "link_in_ws"
    _make_junction_or_symlink(in_ws_link, real_in_ws, monkeypatch)
    with pytest.raises(SecurityError) as link_exc:
        PathGuard.assert_within_root(in_ws_link / "child.md", ws, allow_symlinks=False)
    assert link_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # allow_symlinks=True allows in-root links but still refuses escapes outside root
    allowed = PathGuard.assert_within_root(in_ws_link / "child.md", ws, allow_symlinks=True)
    assert allowed == (real_in_ws / "child.md").resolve()


def test_all_rejections_raise_typed_security_error(sandbox: tuple[Path, Path, Path]) -> None:
    """NUL bytes, reserved NTFS names, trailing dot/space, and invalid inputs always raise SecurityError."""
    _, ws, _ = sandbox
    bad_slugs = ["", "CON", "nul.txt", "COM1", "a:b", "a/../../b", "bad\x00slug"]
    for slug in bad_slugs:
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.sanitize_slug(slug)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"

    for bad_rel in ["", "   ", "architecture/CON.md", "architecture/file.md.", "architecture/file.md "]:
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_page_path(bad_rel, ws)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"


def test_f1_unconditional_dotdot_junction_and_case_under_root(
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F1: traversal '..' re-entry, outer+inner junctions, and prefix-miss disk case collisions are refused."""
    root, _, _ = sandbox
    ws_case = root / "WsCase"
    (ws_case / "architecture").mkdir(parents=True)
    (ws_case / "architecture" / "Existing.md").write_text("# Existing", encoding="utf-8")
    sibling = root / "sibling"
    sibling.mkdir()

    # 1 & 2. Sibling '..' re-entry and case collision must be refused even though clean_target != root prefix
    for bad in (
        sibling / ".." / "WsCase" / "architecture" / "New.md",
        sibling / ".." / "WsCase" / "architecture" / "existing.md",
    ):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_within_root(bad, ws_case, case_insensitive=True)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"

    # 3. Outer + inner junctions must be refused when allow_symlinks=False (including via assert_write_scope)
    junc_to_ws = root / "junc_to_ws"
    _make_junction_or_symlink(junc_to_ws, ws_case, monkeypatch)
    real_in_ws = ws_case / "architecture" / "real_in_ws"
    real_in_ws.mkdir(parents=True)
    junc_in_ws = ws_case / "architecture" / "junc_in_ws"
    _make_junction_or_symlink(junc_in_ws, real_in_ws, monkeypatch)

    for linked in (
        junc_to_ws / "architecture" / "page.md",
        junc_to_ws / "architecture" / "junc_in_ws" / "page.md",
    ):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_within_root(linked, ws_case, allow_symlinks=False)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
        with pytest.raises(SecurityError) as scope_exc:
            PathGuard.assert_write_scope(linked, ["architecture/**"], ws_case)
        assert scope_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # 4. Prefix-miss path with allow_symlinks=True must still enforce disk case collisions under resolved_root
    junc_to_sub = root / "junc_to_sub"
    _make_junction_or_symlink(junc_to_sub, ws_case / "architecture", monkeypatch)
    for bad_case in (
        junc_to_ws / "architecture" / "existing.md",
        junc_to_sub / "existing.md",
    ):
        with pytest.raises(SecurityError) as case_exc:
            PathGuard.assert_within_root(bad_case, ws_case, allow_symlinks=True, case_insensitive=True)
        assert case_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    ok = PathGuard.assert_within_root(
        junc_to_ws / "architecture" / "Existing.md", ws_case, allow_symlinks=True, case_insensitive=True
    )
    assert ok == (ws_case / "architecture" / "Existing.md").resolve()


def test_f2_write_scope_root_anchored_glob_matching(sandbox: tuple[Path, Path, Path]) -> None:
    """F2: assert_write_scope uses root-anchored full-path globbing, rejecting suffix and cross-dir bypasses."""
    _, ws, _ = sandbox

    for target, scopes in (
        (ws / "evil" / "architecture" / "page.md", ["architecture/page.md"]),
        (ws / "architecture" / "page.md" / "nested.md", ["architecture/page.md"]),
        (ws / "architecture" / "sub" / "page.md", ["architecture/*.md"]),
        (ws / "evil" / "architecture" / "page.md", ["architecture/**/page.md"]),
        (ws / "architecture" / "sub" / "page.txt", ["**/*.md"]),
    ):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_write_scope(target, scopes, ws)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"

    PathGuard.assert_write_scope(ws / "architecture" / "page.md", ["architecture/page.md"], ws)
    PathGuard.assert_write_scope(ws / "architecture" / "sub" / "page.md", ["architecture/**"], ws)
    PathGuard.assert_write_scope(ws / "page.md", ["**/*.md"], ws)
    PathGuard.assert_write_scope(ws / "architecture" / "sub" / "page.md", ["**/*.md"], ws)
    PathGuard.assert_write_scope(ws / "architecture" / "page.md", ["architecture/**/page.md"], ws)
    PathGuard.assert_write_scope(ws / "architecture" / "sub" / "page.md", ["architecture/**/page.md"], ws)


def test_f3_skill_root_drive_case_and_ancestor_collision(sandbox: tuple[Path, Path, Path]) -> None:
    """F3: assert_skill_root tolerates drive-letter case, checks existing_roots collisions, and walks ancestors."""
    root, _, _ = sandbox
    skill_parent = root / "SkillParent"
    my_skills = skill_parent / "MySkills"
    my_skills.mkdir(parents=True)
    other_skills = root / "OtherSkills"
    other_skills.mkdir()

    # 1. Windows drive-letter case difference for identical skill root must not false-reject
    if os.name == "nt":
        s_str = str(my_skills)
        upper_drive = s_str[0].upper() + s_str[1:]
        lower_drive = s_str[0].lower() + s_str[1:]
        assert PathGuard.assert_skill_root(
            lower_drive, existing_roots=[upper_drive], case_insensitive=True
        ) == my_skills.resolve()

    # 2. Colliding entries inside existing_roots must not overwrite silently
    with pytest.raises(SecurityError) as dup_exc:
        PathGuard.assert_skill_root(
            other_skills,
            existing_roots=[str(my_skills), str(skill_parent / "myskills")],
            case_insensitive=True,
        )
    assert dup_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # 3. Wrong-case ancestor directory on disk must be refused when case_insensitive=True
    with pytest.raises(SecurityError) as anc_exc:
        PathGuard.assert_skill_root(root / "skillparent" / "MySkills", case_insensitive=True)
    assert anc_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    assert PathGuard.assert_skill_root(my_skills, case_insensitive=True) == my_skills.resolve()


def test_f5_f6_relative_long_root_ci_prefix_and_relative_export_link(
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F5/F6: relative >260-char case checks, case_insensitive _match_root_prefix, and relative export CWD links."""
    from architect_framework.application.kernel.path_guard import _check_disk_case_collision, _match_root_prefix

    root, ws, outside = sandbox

    # F5: relative parent where parent/ws/architecture exceeds 260 chars while parent itself is <240 chars for chdir
    pad_len = max(20, (220 - len(str(root))) // 2)
    deep_parent = root / ("p1_" + "a" * pad_len) / ("p2_" + "b" * pad_len)
    deep_ws_name = "ws_" + "w" * 50
    deep_ws = deep_parent / deep_ws_name
    _fs(deep_ws / "architecture").mkdir(parents=True)
    _fs(deep_ws / "architecture" / "Existing.md").write_text("# E", encoding="utf-8")
    assert len(str(deep_ws / "architecture" / "Existing.md")) > 260

    monkeypatch.chdir(_fs(deep_parent))
    with pytest.raises(SecurityError) as f5_exc:
        _check_disk_case_collision(Path(deep_ws_name) / "architecture", "existing.md", case_insensitive=True)
    assert f5_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    with pytest.raises(SecurityError) as f7_page_exc:
        PathGuard.assert_page_path("architecture/existing.md", Path(deep_ws_name), case_insensitive=True)
    assert f7_page_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_page_path("architecture/Existing.md", Path(deep_ws_name), case_insensitive=True) == (
        "architecture/Existing.md"
    )

    # F6a: _match_root_prefix respects explicit case_insensitive flag regardless of host OS
    swapped_ws = Path(str(ws).swapcase())
    assert _match_root_prefix(ws / "architecture" / "a.md", swapped_ws, swapped_ws, case_insensitive=True) is not None
    assert _match_root_prefix(ws / "architecture" / "a.md", swapped_ws, swapped_ws, case_insensitive=False) is None

    # F6b: relative export target inside a symlink/junction CWD must be refused
    link_cwd = root / "junc_cwd"
    _make_junction_or_symlink(link_cwd, outside, monkeypatch)
    if os.name == "nt":
        monkeypatch.chdir(link_cwd)
        rel_export_target = Path("rel_export")
    else:
        monkeypatch.chdir(root)
        rel_export_target = Path("junc_cwd") / "rel_export"
    with pytest.raises(SecurityError) as exp_exc:
        PathGuard.assert_export_target(rel_export_target, ws)
    assert exp_exc.value.code == "ERR-UNAUTHORIZED-WRITE"


def test_f7_relative_root_all_entry_points(
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F7: Relative roots must never double-prepend (ws/ws/rel) across PathGuard entry points."""
    root, ws_abs, outside = sandbox
    (ws_abs / "architecture" / "Existing.md").write_text("# Existing", encoding="utf-8")
    _make_junction_or_symlink(ws_abs / "architecture" / "junc", outside, monkeypatch)

    leaf_abs = root / "leaf_rel"
    (leaf_abs / "references").mkdir(parents=True)
    (leaf_abs / "references" / "Guide.md").write_text("# Guide", encoding="utf-8")
    _make_junction_or_symlink(leaf_abs / "junc", outside, monkeypatch)

    empty_leaf_abs = root / "empty_leaf_rel"
    empty_leaf_abs.mkdir()

    shared_abs = root / "shared_rel"
    (shared_abs / "references").mkdir(parents=True)
    (shared_abs / "references" / "Common.md").write_text("# Common", encoding="utf-8")
    _make_junction_or_symlink(shared_abs / "junc", outside, monkeypatch)

    extract_abs = root / "extract_rel"
    (extract_abs / "docs").mkdir(parents=True)
    (extract_abs / "docs" / "Index.md").write_text("# Index", encoding="utf-8")
    _make_junction_or_symlink(extract_abs / "junc", outside, monkeypatch)

    import_abs = root / "import_rel"
    (import_abs / "arch").mkdir(parents=True)
    (import_abs / "arch" / "Existing.md").write_text("# Import", encoding="utf-8")
    _make_junction_or_symlink(import_abs / "junc", outside, monkeypatch)

    export_abs = root / "export_rel"
    (export_abs / "pages").mkdir(parents=True)
    (export_abs / "pages" / "Out.md").write_text("# Out", encoding="utf-8")
    _make_junction_or_symlink(export_abs / "junc", outside, monkeypatch)

    monkeypatch.chdir(root)
    ws_rel = Path(ws_abs.name)
    leaf_rel = Path("leaf_rel")
    empty_leaf_rel = Path("empty_leaf_rel")
    shared_rel = Path("shared_rel")
    extract_rel = Path("extract_rel")
    import_rel = Path("import_rel")
    export_rel = Path("export_rel")

    # 1. assert_within_root
    for bad in ("architecture/junc/secret.txt", "architecture/existing.md"):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_within_root(bad, ws_rel, case_insensitive=True)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_within_root("architecture/Existing.md", ws_rel, case_insensitive=True) == (
        ws_abs / "architecture" / "Existing.md"
    ).resolve()

    # 2. assert_write_scope
    for bad in ("architecture/junc/secret.txt", "architecture/existing.md", "other/page.md"):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_write_scope(bad, ["architecture/**"], ws_rel, case_insensitive=True)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
    PathGuard.assert_write_scope("architecture/Existing.md", ["architecture/**"], ws_rel, case_insensitive=True)

    # 3. assert_page_path & assert_page_paths
    for bad in ("architecture/junc/secret.txt", "architecture/existing.md"):
        with pytest.raises(SecurityError) as exc_info:
            PathGuard.assert_page_path(bad, ws_rel, case_insensitive=True)
        assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
        with pytest.raises(SecurityError) as batch_exc:
            PathGuard.assert_page_paths(["architecture/Existing.md", bad], ws_rel, case_insensitive=True)
        assert batch_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_page_path("architecture/Existing.md", ws_rel, case_insensitive=True) == (
        "architecture/Existing.md"
    )
    assert PathGuard.assert_page_paths(["architecture/Existing.md"], ws_rel, case_insensitive=True) == [
        "architecture/Existing.md"
    ]

    # 4. assert_skill_root (relative roots remain refused)
    with pytest.raises(SecurityError) as sr_exc:
        PathGuard.assert_skill_root(ws_rel, require_exists=False)
    assert sr_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # 5. assert_context_pointer (leaf hit + shared fallback; rejects junctions & case collisions without ws/ws)
    for bad_ptr, l_dir in (
        ("junc/secret.txt", leaf_rel),
        ("references/guide.md", leaf_rel),
        ("junc/secret.txt", empty_leaf_rel),
        ("references/common.md", empty_leaf_rel),
    ):
        with pytest.raises(SecurityError) as ctx_exc:
            PathGuard.assert_context_pointer(bad_ptr, l_dir, shared_rel, case_insensitive=True)
        assert ctx_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_context_pointer("references/Guide.md", leaf_rel, shared_rel, case_insensitive=True) == (
        leaf_abs / "references" / "Guide.md"
    ).resolve()
    assert PathGuard.assert_context_pointer("references/Common.md", leaf_rel, shared_rel, case_insensitive=True) == (
        shared_abs / "references" / "Common.md"
    ).resolve()

    # 6. assert_archive_entry & assert_archive_entries
    for bad_entry in ("junc/secret.txt", "docs/index.md"):
        with pytest.raises(SecurityError) as arc_exc:
            PathGuard.assert_archive_entry(bad_entry, extract_rel, case_insensitive=True)
        assert arc_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
        with pytest.raises(SecurityError) as arcs_exc:
            PathGuard.assert_archive_entries(["docs/Index.md", bad_entry], extract_rel, case_insensitive=True)
        assert arcs_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_archive_entry("docs/Index.md", extract_rel, case_insensitive=True) == "docs/Index.md"
    assert PathGuard.assert_archive_entries(["docs/Index.md"], extract_rel, case_insensitive=True) == ["docs/Index.md"]

    # 7. assert_import_path (rejects junction/case collision and returns import_abs/... not import_rel/import_rel/...)
    for bad_imp in ("junc/secret.txt", "arch/existing.md"):
        with pytest.raises(SecurityError) as imp_exc:
            PathGuard.assert_import_path(bad_imp, import_rel, case_insensitive=True)
        assert imp_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_import_path("arch/Existing.md", import_rel, case_insensitive=True) == (
        import_abs / "arch" / "Existing.md"
    ).resolve()

    # 8. assert_export_target
    with pytest.raises(SecurityError) as exp_forb_exc:
        PathGuard.assert_export_target(ws_rel / ".aaf" / "snap", ws_rel, forbid_subdirs=[".aaf"])
    assert exp_forb_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    for bad_rel_file in ("junc/secret.txt", "pages/out.md"):
        with pytest.raises(SecurityError) as exp_file_exc:
            PathGuard.assert_export_target(export_rel, ws_rel, rel_files=[bad_rel_file], case_insensitive=True)
        assert exp_file_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_export_target(
        export_rel, ws_rel, forbid_subdirs=[".aaf"], rel_files=["pages/Out.md"], case_insensitive=True
    ) == export_abs.resolve()


def test_f8_over260_relative_root_escaping_junction(
    sandbox: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F8: Relative >260-char paths use extended() before .resolve()/link checks, blocking escaping junctions."""
    root, ws_short, outside = sandbox
    pad_len = max(20, (215 - len(str(root))) // 2)
    deep_parent = root / ("d1_" + "a" * pad_len) / ("d2_" + "b" * pad_len)
    deep_parent.mkdir(parents=True)
    assert len(str(deep_parent)) < 240

    rel_ws = Path("ws_" + "w" * 80) / ("nest_" + "n" * 60)
    deep_ws = deep_parent / rel_ws
    _fs(deep_ws / "arch").mkdir(parents=True)

    outside_aaf = root / "outside_aaf"
    outside_aaf.mkdir()

    # Create escaping junction and >260-char .aaf junction
    _make_junction_or_symlink(_fs(deep_ws / "arch" / "junc"), outside, monkeypatch)
    _make_junction_or_symlink(_fs(deep_ws / ".aaf"), outside_aaf, monkeypatch)

    monkeypatch.chdir(deep_parent)
    assert len(os.path.abspath(rel_ws)) > 260

    # Escaping junction under >260-char relative root must be refused even when allow_symlinks=True
    for allow in (False, True):
        with pytest.raises(SecurityError) as esc_exc:
            PathGuard.assert_within_root("arch/junc/secret.txt", rel_ws, allow_symlinks=allow)
        assert esc_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # Write scope and export forbid_subdirs over >260-char relative root must also refuse junctions
    with pytest.raises(SecurityError) as scope_exc:
        PathGuard.assert_write_scope("arch/junc/secret.txt", ["arch/**"], rel_ws)
    assert scope_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    with pytest.raises(SecurityError) as exp_exc:
        PathGuard.assert_export_target(outside_aaf / "snap", rel_ws, forbid_subdirs=[".aaf"])
    assert exp_exc.value.code == "ERR-UNAUTHORIZED-WRITE"

    # Deep >260-char in-root junction under relative root: refused when allow_symlinks=False, resolved when True
    real_in_ws = ws_short / "real_in_ws"
    real_in_ws.mkdir(parents=True)
    (real_in_ws / "Real.md").write_text("# Real", encoding="utf-8")
    deep_sub_rel = ("s1_" + "x" * 90) + "/" + ("s2_" + "y" * 90) + "/" + ("s3_" + "z" * 50)
    deep_in_sub = ws_short / deep_sub_rel
    _fs(deep_in_sub).mkdir(parents=True)
    _make_junction_or_symlink(_fs(deep_in_sub / "in_junc"), real_in_ws, monkeypatch)

    monkeypatch.chdir(root)
    rel_ws_short = Path(ws_short.name)
    deep_junc_rel = f"{deep_sub_rel}/in_junc"
    assert len(os.path.abspath(rel_ws_short / deep_junc_rel)) > 260
    with pytest.raises(SecurityError) as strict_exc:
        PathGuard.assert_within_root(f"{deep_junc_rel}/Real.md", rel_ws_short, allow_symlinks=False)
    assert strict_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    with pytest.raises(SecurityError) as ci_exc:
        PathGuard.assert_within_root(f"{deep_junc_rel}/real.md", rel_ws_short, allow_symlinks=True, case_insensitive=True)
    assert ci_exc.value.code == "ERR-UNAUTHORIZED-WRITE"
    assert PathGuard.assert_within_root(f"{deep_junc_rel}/Real.md", rel_ws_short, allow_symlinks=True, case_insensitive=True) == (
        real_in_ws / "Real.md"
    ).resolve()


def test_archive_entry_that_only_looks_like_zipinfo_is_refused() -> None:
    """P05-24: only a real zipfile.ZipInfo is read for filename/external_attr; a look-alike object is refused."""

    class _LookAlike:
        filename = "docs/a.md"
        external_attr = 0

    with pytest.raises(SecurityError) as exc_info:
        PathGuard.assert_archive_entries([_LookAlike()])
    assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
    info = zipfile.ZipInfo("docs/a.md")
    assert PathGuard.assert_archive_entries([info]) == ["docs/a.md"]
