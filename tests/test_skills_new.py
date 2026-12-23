"""Tests for `skills new` command (P04-18, SPEC_10 S10.12, SPEC_20 S20.9)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.skills import catalog_deriver, skill_roots
from architect_framework.infrastructure.skills.frame_scaffold import scaffold_leaf

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
FSM = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
DP_IDS = sorted(
    {
        match
        for text in (ROOT / "contracts").glob("*.yml")
        for match in re.findall(r"\bDP-[A-Z0-9]+\b", text.read_text(encoding="utf-8"))
    }
)


def forbidden(text: str) -> list[str]:
    """SPEC_18 S18.5 rule 1 check."""
    found = [name for name in [".aaf", *FSM["states"], *DP_IDS] if name in text]
    if "wave--" in text or re.search(r"\b[0-9a-f]{12,}\b", text) or re.search(r"[{\[]\s*\"", text):
        found.append("job id, hex string or raw JSON")
    return found


def run_cli(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env.update({"PYTHONIOENCODING": "utf-8", **(env_extra or {})})
    return subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        env=env,
    )


def test_new_leaf_derivation_and_skills_list(tmp_path: Path) -> None:
    """AC1: For each kind the new leaf passes derivation unedited and shows in `skills list` with its origin."""
    user_root = tmp_path / "custom_root"

    # 1. domain leaf
    res_domain = scaffold_leaf("domain", "12-payments/payments-core", user_root)
    assert res_domain["valid"] is True
    domain_contract_path = user_root / "domains" / "12-payments" / "payments-core" / "skill-contract.yml"
    assert domain_contract_path.is_file()
    domain_template_path = user_root / "domains" / "12-payments" / "payments-core" / "workspace-template.yml"
    assert domain_template_path.is_file()

    domain_contract = domain_contract_path.read_text(encoding="utf-8")
    for field in ("schema_version:", "contract_version:", "skill:", "kind:", "cluster_id:", "role:", "owns:", "required_outputs:"):
        assert field in domain_contract
    assert "#" in domain_contract

    workspace_template = domain_template_path.read_text(encoding="utf-8")
    for field in ("schema_version:", "skill:", "kind:", "cluster:", "owns_root:", "slots:"):
        assert field in workspace_template
    assert "#" in workspace_template

    # 2. archetype leaf in an existing domain
    res_arch = scaffold_leaf("archetype", "01-business/commercial-architect", user_root)
    assert res_arch["valid"] is True
    assert (user_root / "domains" / "01-business" / "commercial-architect" / "skill-contract.yml").is_file()
    assert (user_root / "domains" / "01-business" / "commercial-architect" / "workspace-template.yml").is_file()

    # 3. task leaf
    res_task = scaffold_leaf("task", "09-compliance/pci-scope-review", user_root)
    assert res_task["valid"] is True
    assert (user_root / "tasks" / "09-compliance" / "pci-scope-review" / "skill-contract.yml").is_file()
    assert not (user_root / "tasks" / "09-compliance" / "pci-scope-review" / "workspace-template.yml").exists()

    # Check that the new leaves pass derivation unedited
    roots = skill_roots.resolve(BUNDLED, environ={"AAF_SKILL_ROOTS": str(user_root)})
    derived = catalog_deriver.derive(roots, ROOT)
    manifest = json.loads(derived["files"]["manifest.json"].decode("utf-8"))
    rejected_paths = [r["path"] for r in manifest.get("rejected", [])]
    assert not rejected_paths, f"Leaves were rejected during derivation: {rejected_paths}"

    # Check skills list shows the leaves with their origin
    leaves = skill_roots.leaves(roots)
    by_id = {row["id"]: row for row in leaves}
    assert "12-payments/payments-core" in by_id
    assert by_id["12-payments/payments-core"]["origin_root"] == str(user_root)
    assert by_id["12-payments/payments-core"]["origin"] == "env"

    assert "01-business/commercial-architect" in by_id
    assert by_id["01-business/commercial-architect"]["origin_root"] == str(user_root)
    assert by_id["01-business/commercial-architect"]["origin"] == "env"

    assert "09-compliance/pci-scope-review" in by_id
    assert by_id["09-compliance/pci-scope-review"]["origin_root"] == str(user_root)
    assert by_id["09-compliance/pci-scope-review"]["origin"] == "env"


def test_existing_leaf_not_overwritten(tmp_path: Path) -> None:
    """AC2: an existing leaf is never overwritten."""
    user_root = tmp_path / "custom_root"
    res1 = scaffold_leaf("domain", "12-payments/payments-core", user_root)
    assert res1["valid"] is True

    contract_path = user_root / "domains" / "12-payments" / "payments-core" / "skill-contract.yml"
    original_content = contract_path.read_text(encoding="utf-8")

    # Tamper with the file to ensure an overwrite would change it
    contract_path.write_text(original_content + "\n# TAMPER_TEST\n", encoding="utf-8")

    # Attempt to scaffold over existing leaf via CLI
    proc = run_cli("skills", "new", "domain", "12-payments/payments-core", "--root", str(user_root))
    assert proc.returncode != 0
    assert "already exists" in proc.stderr or "already exists" in proc.stdout

    # Verify original content was not overwritten
    assert "# TAMPER_TEST" in contract_path.read_text(encoding="utf-8")


def test_archetype_requires_existing_domain_folder(tmp_path: Path) -> None:
    """AC3: an archetype needs an existing domain folder."""
    user_root = tmp_path / "custom_root"

    # Non-existent domain folder must fail
    proc = run_cli("skills", "new", "archetype", "99-nonexistent/my-archetype", "--root", str(user_root))
    assert proc.returncode != 0
    err_text = proc.stderr + proc.stdout
    assert "existing domain folder" in err_text or "does not exist" in err_text

    # Existing bundled domain folder must succeed
    proc_ok = run_cli("skills", "new", "archetype", "01-business/my-archetype", "--root", str(user_root))
    assert proc_ok.returncode == 0
    assert (user_root / "domains" / "01-business" / "my-archetype" / "skill-contract.yml").is_file()


def test_output_passes_s18_5_1(tmp_path: Path) -> None:
    """AC4: output passes S18.5-1."""
    user_root = tmp_path / "custom_root"
    home_dir = tmp_path / "home"
    home_dir.mkdir(parents=True)

    # 1. Output when root is not configured yet
    proc1 = run_cli(
        "skills",
        "new",
        "domain",
        "12-payments/payments-core",
        "--root",
        str(user_root),
        env_extra={"HOME": str(home_dir), "USERPROFILE": str(home_dir), "AAF_SKILL_ROOTS": ""},
    )
    assert proc1.returncode == 0
    combined_out1 = proc1.stdout + proc1.stderr
    assert "config add skill-root" in combined_out1
    violations1 = forbidden(combined_out1)
    assert not violations1, f"Output violated S18.5-1: {violations1}"

    # 2. Output when root IS configured
    proc_add = run_cli(
        "config",
        "add",
        "skill-root",
        str(user_root),
        env_extra={"HOME": str(home_dir), "USERPROFILE": str(home_dir), "AAF_SKILL_ROOTS": ""},
    )
    assert proc_add.returncode == 0

    proc2 = run_cli(
        "skills",
        "new",
        "domain",
        "13-orders/orders-core",
        "--root",
        str(user_root),
        env_extra={"HOME": str(home_dir), "USERPROFILE": str(home_dir), "AAF_SKILL_ROOTS": ""},
    )
    assert proc2.returncode == 0
    combined_out2 = proc2.stdout + proc2.stderr
    # When already configured, it should not tell the user to add it again
    assert "config add skill-root" not in combined_out2
    violations2 = forbidden(combined_out2)
    assert not violations2, f"Output violated S18.5-1: {violations2}"


def test_escaped_path_rejected_and_no_writes_outside(tmp_path: Path) -> None:
    """AC7: x/../../../escaped raises ERR-FRAME-INVALID and no file exists outside <root>/domains and <root>/tasks."""
    user_root = tmp_path / "custom_root"
    user_root.mkdir(parents=True)
    outside_marker = tmp_path / "escaped"
    assert not outside_marker.exists()

    with pytest.raises(SchemaError) as exc_info:
        scaffold_leaf("domain", "x/../../../escaped", user_root)
    assert exc_info.value.code == "ERR-FRAME-INVALID"
    assert "x/../../../escaped" in exc_info.value.message

    # Ensure no file exists outside <root>/domains and <root>/tasks
    for item in tmp_path.iterdir():
        if item != user_root:
            assert False, f"File or directory created outside user_root: {item}"
    for item in user_root.iterdir():
        assert item.name in ("domains", "tasks"), f"Unexpected file/folder in root: {item}"
        assert not any(item.iterdir()), f"Unexpected content inside {item}"


def test_invalid_identifier_rejected(tmp_path: Path) -> None:
    """AC8: Bad Name and 01_a/UPPER_leaf raise ERR-FRAME-INVALID and leave no folder under <root>."""
    user_root = tmp_path / "custom_root"
    user_root.mkdir(parents=True)

    # 1. Bad Name (has space, uppercase)
    with pytest.raises(SchemaError) as exc_info1:
        scaffold_leaf("task", "Bad Name", user_root)
    assert exc_info1.value.code == "ERR-FRAME-INVALID"
    assert "Bad Name" in exc_info1.value.message
    assert not any(user_root.iterdir()), f"Folder left behind under root: {list(user_root.iterdir())}"

    # 2. 01_a/UPPER_leaf (uppercase, underscore in leaf)
    with pytest.raises(SchemaError) as exc_info2:
        scaffold_leaf("domain", "01_a/UPPER_leaf", user_root)
    assert exc_info2.value.code == "ERR-FRAME-INVALID"
    assert "01_a/UPPER_leaf" in exc_info2.value.message
    assert not any(user_root.iterdir()), f"Folder left behind under root: {list(user_root.iterdir())}"


def test_derivation_failure_cleans_up_and_second_call_succeeds(tmp_path: Path) -> None:
    """AC9: a leaf that fails derivation leaves the root as it was, and the same call succeeds after cause removed."""
    import shutil
    user_root = tmp_path / "custom_root"
    # Pre-populate two existing leaves in the root with conflicting waves to cause a wave conflict in domain 12-payments
    for leaf_name, wave_name in (("wave-one-leaf", "w1"), ("wave-two-leaf", "w2")):
        folder = user_root / "domains" / "12-payments" / leaf_name
        folder.mkdir(parents=True)
        (folder / "skill-contract.yml").write_text(
            f"schema_version: '2026.11'\ncontract_version: '2.2'\nextends: _shared/contracts/base-skill-contract.yml\n"
            f"skill: {leaf_name}\nkind: domain\ncluster_id: 12-payments\nprofile_pack: core\nrole: Role\n"
            f"standards_refs: ['ISO/IEC/IEEE 42010:2022']\nconcerns: [Architecture]\n"
            f"fast_exit_criteria: [verified]\nnegative_triggers: [out of scope]\n"
            f"ssot_authority: {{canonical_topics: [{leaf_name}-seams], delta_only_topics: []}}\n"
            f"inputs: [{{name: workspace, type: md, required: true, source: workspace}}]\n"
            f"owns: ['architecture/02-domains/12-payments/{{submodule}}/{leaf_name}/']\n"
            f"required_outputs:\n  - path: '00-overview.md'\n    page_class: overview\n    diataxis_quadrant: explanation\n"
            f"typed_handoffs: {{consumes: [], produces: []}}\n"
            f"skill_blocking_conditions: [{{code: MISSING-AUTHORITY, when: Context missing}}]\n"
            f"triggers: [wave]\n",
            encoding="utf-8",
        )
        (folder / "workspace-template.yml").write_text(
            f"schema_version: '2026.11'\nskill: {leaf_name}\nkind: domain\ncluster: 12-payments\n"
            f"profile_pack: core\ndomain_role: specialist\nwave: {wave_name}\n"
            f"owns_root: architecture/02-domains/12-payments/{{submodule}}/{leaf_name}/\n"
            f"slots:\n  - slot_id: overview\n    path: 00-overview.md\n    page_class: overview\n"
            f"    diataxis_quadrant: explanation\n    template: _shared/assets/output-template-overview.md\n"
            f"    id_prefix: OVERVIEW\n    obligation: required\n    when: always\n"
            f"output_module_resolution:\n  archetype: {leaf_name}\n  basis: named-archetype\n  basis_note: test fixture\n"
            f"output_modules:\n  - module_id: overview\n    path: 00-overview.md\n    page_class: overview\n"
            f"    diataxis_quadrant: explanation\n    template: _shared/assets/output-template-overview.md\n"
            f"    id_prefix: OVERVIEW\n    obligation: required\n    when: always\n"
            f"  - module_id: detail\n    path: 01-detail.md\n    page_class: component_specification\n"
            f"    diataxis_quadrant: reference\n    template: _shared/assets/output-template-overview.md\n"
            f"    id_prefix: DETAIL\n    obligation: conditional\n    when: always\n"
            f"forbidden_slots: []\n"
            f"checklist_gates:\n  - gate: structure\n    check: Required overview present\n",
            encoding="utf-8",
        )
    c2 = user_root / "domains" / "12-payments" / "wave-two-leaf"
    initial_tree = sorted(str(p.relative_to(user_root)) for p in user_root.rglob("*"))

    # Attempt to scaffold payments-core - should fail derivation due to wave conflict w1 vs w2 in domain
    with pytest.raises(SchemaError) as exc_info:
        scaffold_leaf("domain", "12-payments/payments-core", user_root)
    assert exc_info.value.code == "ERR-FRAME-INVALID"
    assert "wave conflict" in exc_info.value.message

    # Root must be left exactly as it was
    after_fail_tree = sorted(str(p.relative_to(user_root)) for p in user_root.rglob("*"))
    assert after_fail_tree == initial_tree
    assert not (user_root / "domains" / "12-payments" / "payments-core").exists()

    # Remove the conflicting leaf (cause of failure)
    shutil.rmtree(c2)

    # Second call with the same name now succeeds
    res = scaffold_leaf("domain", "12-payments/payments-core", user_root)
    assert res["valid"] is True
    assert (user_root / "domains" / "12-payments" / "payments-core" / "skill-contract.yml").is_file()


def test_task_output_folder_in_document_tree(tmp_path: Path) -> None:
    """AC10: the output folder of a new task leaf is a folder that document-tree.yml declares."""
    user_root = tmp_path / "custom_root"
    res = scaffold_leaf("task", "09-compliance/pci-scope-review", user_root)
    assert res["valid"] is True

    contract_path = user_root / "tasks" / "09-compliance" / "pci-scope-review" / "skill-contract.yml"
    assert contract_path.is_file()
    data = yaml.safe_load(contract_path.read_text(encoding="utf-8"))

    from architect_framework.infrastructure.contracts.repository import ContractRepository

    tree = ContractRepository(ROOT).load("document-tree")
    declared_folders = set()
    for b in tree.get("bands", []):
        b_path = b.get("path", "")
        for s in b.get("slots", []):
            full = (b_path + s.get("path", "")).rstrip("/")
            parts = full.split("/")
            if len(parts) > 1:
                declared_folders.add("/".join(parts[:-1]))
            else:
                declared_folders.add(b_path.rstrip("/"))

    for out in data.get("required_outputs", []):
        out_path = out.get("path", "")
        clean_path = out_path.removeprefix("architecture/").lstrip("/")
        parent_folder = "/".join(clean_path.split("/")[:-1])
        assert parent_folder in declared_folders, f"Task output folder {parent_folder!r} not declared in document-tree.yml: {declared_folders}"


def test_skills_new_task_non_numbered_group(tmp_path: Path) -> None:
    """AC4: skills new task core/some-leaf succeeds with a non-numbered group."""
    user_root = tmp_path / "custom_root"
    res = scaffold_leaf("task", "core/some-leaf", user_root)
    assert res["valid"] is True
    assert res["group"] == "core"
    assert res["leaf"] == "some-leaf"
    contract_file = user_root / "tasks" / "core" / "some-leaf" / "skill-contract.yml"
    assert contract_file.is_file()
    data = yaml.safe_load(contract_file.read_text(encoding="utf-8"))
    assert data["family_id"] == "core"
    assert data["skill"] == "some-leaf"

    # Also verify via CLI run_cli
    user_root2 = tmp_path / "custom_root_cli"
    proc = run_cli("skills", "new", "task", "core/some-leaf", "--root", str(user_root2))
    assert proc.returncode == 0
    assert "Created task leaf 'core/some-leaf'" in proc.stdout
    assert (user_root2 / "tasks" / "core" / "some-leaf" / "skill-contract.yml").is_file()


def test_cluster_and_family_id_schema_patterns() -> None:
    """AC1/AC4: Contract 2.2 cluster_id and family_id enforce kebab_slug."""
    import jsonschema
    from architect_framework.infrastructure.skills.frame_catalog_io import _deep_merge_dicts

    schema_path = ROOT / "contracts" / "schemas" / "skill-contract-frame.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    base = yaml.safe_load((ROOT / "exported_skills" / "_shared" / "contracts" / "base-skill-contract.yml").read_text(encoding="utf-8"))

    # Valid kebab-case ids
    for valid_id in ("business-architecture", "core", "test", "01-business"):
        contract = _deep_merge_dicts(base, {
            "schema_version": "2026.11",
            "contract_version": "2.2",
            "extends": "_shared/contracts/base-skill-contract.yml",
            "skill": "test-leaf",
            "kind": "domain",
            "cluster_id": valid_id,
            "family_id": valid_id,
            "profile_pack": "core",
            "role": "Role for test-leaf",
            "standards_refs": ["ISO/IEC/IEEE 42010:2022"],
            "concerns": ["Architecture"],
            "fast_exit_criteria": ["verified"],
            "negative_triggers": ["out of scope"],
            "ssot_authority": {"canonical_topics": ["test-leaf-seams"], "delta_only_topics": []},
            "inputs": [{"name": "workspace", "type": "md", "required": True, "source": "workspace"}],
            "owns": [f"architecture/02-domains/{valid_id}/{{submodule}}/test-leaf/"],
            "required_outputs": [{"path": "00-overview.md", "page_class": "overview", "diataxis_quadrant": "explanation"}],
            "typed_handoffs": {"consumes": [], "produces": []},
            "skill_blocking_conditions": [{"code": "MISSING-AUTHORITY", "when": "Context missing"}],
            "triggers": ["test"],
        })
        jsonschema.validate(instance=contract, schema=schema)

    # Invalid ids: space, uppercase, or underscores
    for bad_id in ("Bad Name", "UPPER", "01_business_architecture"):
        contract = _deep_merge_dicts(base, {
            "schema_version": "2026.11",
            "contract_version": "2.2",
            "extends": "_shared/contracts/base-skill-contract.yml",
            "skill": "test-leaf",
            "kind": "domain",
            "cluster_id": bad_id,
            "profile_pack": "core",
            "role": "Role for test-leaf",
            "standards_refs": ["ISO/IEC/IEEE 42010:2022"],
            "concerns": ["Architecture"],
            "fast_exit_criteria": ["verified"],
            "negative_triggers": ["out of scope"],
            "ssot_authority": {"canonical_topics": ["test-leaf-seams"], "delta_only_topics": []},
            "inputs": [{"name": "workspace", "type": "md", "required": True, "source": "workspace"}],
            "owns": ["architecture/02-domains/test/{submodule}/test-leaf/"],
            "required_outputs": [{"path": "00-overview.md", "page_class": "overview", "diataxis_quadrant": "explanation"}],
            "typed_handoffs": {"consumes": [], "produces": []},
            "skill_blocking_conditions": [{"code": "MISSING-AUTHORITY", "when": "Context missing"}],
            "triggers": ["test"],
        })
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(instance=contract, schema=schema)


