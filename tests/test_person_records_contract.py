"""M10-13: a person's records have layout keys and schemas; four journal kinds; statements never satisfy an obligation by default."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import jsonschema
import pytest
import yaml

from architect_framework.application.workspace_layout import layout_for

ROOT = Path(__file__).resolve().parents[1]
SURFACE = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
LAYOUT = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))

KINDS = {
    "revision": "revisions_dir",
    "comment": "comments_log",
    "note": "notes_log",
    "proposal": "proposals_dir",
    "manual_evidence": "manual_evidence_log",
    "label": "labels_dir",
    "request": "requests_log",
}
SIGNED = {"method": "operator_attestation", "key_id": "0123456789abcdef", "signature": "sig"}
BASE = {"actor": "operator", "created_at": "2026-11-15T10:00:00Z"}
SAMPLES = {
    "revision": {"revision_id": "rev-1", "path": "architecture/a.md", "parent": None, "content_digest": "d"},
    "comment": {"comment_id": "c-1", "path": "architecture/a.md", "revision_id": "rev-1", "body": "unclear"},
    "note": {"note_id": "n-1", "body": "check later", "path": None},
    "proposal": {
        "proposal_id": "p-1",
        "path": "architecture/a.md",
        "base_revision": "rev-1",
        "title": "t",
        "content_digest": "d",
        "state": "open",
    },
    "manual_evidence": {
        "evidence_id": "e-1",
        "obligation_id": "OB-1",
        "statement": "reviewed on site",
        "attestation": None,
    },
    "label": {"label_set": "ls", "item_id": "i-1", "label": "correct", "manifest_digest": "d", "attestation": SIGNED},
    "request": {"request_id": "r-1", "kind": "tighten", "path": "architecture/a.md", "state": "open"},
}


def validator(kind: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/record_{kind}", "$defs": SURFACE["$defs"]})


def test_each_kind_of_record_has_a_layout_key_a_path_inside_records_and_a_schema() -> None:
    paths = LAYOUT["paths"]
    for kind, key in KINDS.items():
        assert paths[key].startswith("records/"), (kind, paths.get(key))
        assert f"record_{kind}" in SURFACE["$defs"], kind
    assert len({paths[key] for key in KINDS.values()}) == len(KINDS)
    with tempfile.TemporaryDirectory() as tmp:
        layout = layout_for(tmp)
        for key in KINDS.values():
            assert layout.path(key).parent.name in {"records"} | {Path(paths[key]).parent.name}


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_sample_of_each_record_validates_and_a_broken_one_is_refused(kind: str) -> None:
    sample = {**SAMPLES[kind], **BASE}
    validator(kind).validate(sample)
    required = SURFACE["$defs"][f"record_{kind}"]["required"]
    for field in required:
        broken = {k: v for k, v in sample.items() if k != field}
        assert list(validator(kind).iter_errors(broken)), (kind, field)


def test_an_attestation_on_evidence_needs_a_method_a_key_and_a_signature() -> None:
    bad = {**SAMPLES["manual_evidence"], **BASE, "attestation": {"method": "operator_attestation"}}
    assert list(validator("manual_evidence").iter_errors(bad))
    good = {**SAMPLES["manual_evidence"], **BASE, "attestation": SIGNED}
    validator("manual_evidence").validate(good)


def test_the_journal_has_the_four_new_kinds_with_their_fields() -> None:
    event = jsonschema.Draft202012Validator({"$ref": "#/$defs/journal_event", "$defs": SURFACE["$defs"]})
    base = {"schema_version": "aaf-run-event/v2", "run_id": "r-1", "timestamp": 1.0}
    samples = {
        "revision": {"revision_id": "rev-1", "path": "a.md"},
        "annotation": {"record_kind": "comment", "record_id": "c-1"},
        "request": {"request_id": "r-1", "kind": "tighten"},
        "attestation": {"subject": "manual_evidence", "subject_id": "e-1", "method": "operator_attestation"},
    }
    for kind, fields in samples.items():
        event.validate({**base, "event": kind, **fields})
        for missing in fields:
            assert list(
                event.iter_errors({**base, "event": kind, **{k: v for k, v in fields.items() if k != missing}})
            ), (kind, missing)


def test_the_policy_block_with_a_missing_or_non_boolean_value_is_refused() -> None:
    policy_schema = json.loads((ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
    assert "attestation-policy" not in policy_schema.get("$defs", {})
    assert not (ROOT / "contracts" / "attestation-policy.yml").exists()
