"""Canonical v1 Decision Point registry and contract loader (SPEC_04 S04.2, SPEC_21 S21.4)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.decision_ladder import (
    DecisionLadder,
    DecisionPolicy,
    Outcome,
    resolve_rail_a,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

DP_CONTRACT_SCHEMA = "schemas/policy.schema.json#/$defs/dp-contract"
VERDICT_SCHEMA = "schemas/jev_verdict_contract.schema.json"
# Explicit per-DP contract loaders so static contract-read audits verify every kept DP contract has a live code reader.
_DP_CONTRACT_LOADERS: dict[str, Callable[[Any], Mapping[str, Any]]] = {
    "DP-01": lambda repo: repo.load_file("dp/DP-01.yml"),
    "DP-05": lambda repo: repo.load_file("dp/DP-05.yml"),
    "DP-TASK": lambda repo: repo.load_file("dp/DP-TASK.yml"),
    "DP-CLASS": lambda repo: repo.load_file("dp/DP-CLASS.yml"),
    "DP-FORM": lambda repo: repo.load_file("dp/DP-FORM.yml"),
    "DP-CLAUSE": lambda repo: repo.load_file("dp/DP-CLAUSE.yml"),
    "DP-CITE": lambda repo: repo.load_file("dp/DP-CITE.yml"),
    "DP-COHERE": lambda repo: repo.load_file("dp/DP-COHERE.yml"),
    "DP-IMPACT": lambda repo: repo.load_file("dp/DP-IMPACT.yml"),
    "DP-07": lambda repo: repo.load_file("dp/DP-07.yml"),
}


V1_DECISION_POINTS = tuple(_DP_CONTRACT_LOADERS)


def load_dp_contract(contracts_repo: Any, dp_id: str) -> Mapping[str, Any]:
    """Load and validate a registered v1 DP contract, failing closed on unknown or invalid contracts."""
    loader = _DP_CONTRACT_LOADERS.get(dp_id)
    if loader is None:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Unknown decision point {dp_id!r}; expected one of {', '.join(V1_DECISION_POINTS)}.",
        )
    data = loader(contracts_repo)
    if not isinstance(data, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"DP contract for {dp_id!r} must be a mapping.")
    violations_fn = getattr(contracts_repo, "violations_against", None)
    if callable(violations_fn):
        problems = list(violations_fn(DP_CONTRACT_SCHEMA, dict(data)))
        if problems:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"DP contract {dp_id!r} failed schema validation: {'; '.join(problems)}",
            )
    if data.get("decision_point_id") != dp_id:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"DP contract decision_point_id {data.get('decision_point_id')!r} != {dp_id!r}.",
        )
    abstain_opt = str(data.get("abstain_option") or "")
    opt_keys = [str(opt.get("key") or "") for opt in (data.get("options") or []) if isinstance(opt, Mapping)]
    if abstain_opt != "abstain" or abstain_opt not in opt_keys:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"DP contract {dp_id!r} must declare abstain_option='abstain' inside options.",
        )
    return data


def dp_option_keys(contracts_repo: Any, dp_id: str, *, include_abstain: bool = True) -> list[str]:
    """Return declared option keys for ``dp_id`` from its contract."""
    contract = load_dp_contract(contracts_repo, dp_id)
    keys = [str(opt["key"]) for opt in (contract.get("options") or []) if isinstance(opt, Mapping) and opt.get("key")]
    if include_abstain:
        return keys
    abstain = str(contract.get("abstain_option") or "abstain")
    return [k for k in keys if k != abstain]


def dp_policy(contracts_repo: Any, dp_id: str, *, author_agent: str = "system-architect-agent") -> DecisionPolicy:
    """Build a ``DecisionPolicy`` bound to the contract's ``contract_hash`` and ``min_confidence``."""
    contract = load_dp_contract(contracts_repo, dp_id)
    return DecisionPolicy(
        dp_id=dp_id,
        contract_hash=str(contract["contract_hash"]),
        min_confidence=float(contract["min_confidence"]),
        author_agent=author_agent,
    )


def dp01_fact_suffixes(contracts_repo: Any = None) -> dict[str, Any]:
    """Return DP-01 fact_vocabulary suffixes from the bound contract repository."""
    from architect_framework.application import ports as app_ports  # noqa: PLC0415

    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return dict(((load_dp_contract(repo, "DP-01") or {}).get("fact_vocabulary") or {}).get("suffixes") or {})


def evaluate_dp_abstain(
    workspace_root: Path | str,
    contracts_repo: Any,
    dp_id: str,
    subject_payload: Mapping[str, Any],
    *,
    candidates: Sequence[Mapping[str, Any]] = (),
    jev_gateway: Any = None,
    author_agent: str = "system-architect-agent",
    eval_dir: Path | None = None,
) -> Outcome:
    """Run ``dp_id`` through Rail A and the decision ladder, failing closed to abstain/NEEDS_HUMAN."""
    contract = load_dp_contract(contracts_repo, dp_id)
    cands = (
        [dict(c) for c in candidates]
        if candidates
        else [
            {
                "key": str(opt["key"]),
                "label": str(opt.get("description") or opt["key"]),
                "matched_signals": [],
            }
            for opt in (contract.get("options") or [])
            if isinstance(opt, Mapping) and opt.get("key") and opt.get("key") != contract.get("abstain_option")
        ]
    )
    root = Path(workspace_root).resolve()
    decisions_dir = layout_for(root).path("decisions_dir")
    subject_sha256 = hashlib.sha256(
        json.dumps(dict(subject_payload), sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    valid_choices = [str(c["key"]) for c in cands if c.get("key")]
    verified, fallback = resolve_rail_a(
        root,
        dp_id,
        subject_payload,
        min_confidence=float(contract["min_confidence"]),
        pass_choice="",
        valid_choices=valid_choices,
        jev_gateway=jev_gateway,
        has_ranked_candidate=bool(valid_choices),
        eval_dir=eval_dir,
    )
    policy = dp_policy(contracts_repo, dp_id, author_agent=author_agent)
    validate_fn = lambda payload: list(contracts_repo.violations_against(VERDICT_SCHEMA, payload))
    ladder = DecisionLadder(decisions_dir, policy, reviewer_rail=False, validate_verdict=validate_fn)
    return ladder.resolve(subject_sha256, cands, verified=verified, rail_fallback_reason=fallback)


__all__ = [
    "DP_CONTRACT_SCHEMA",
    "V1_DECISION_POINTS",
    "VERDICT_SCHEMA",
    "dp_option_keys",
    "dp_policy",
    "evaluate_dp_abstain",
    "load_dp_contract",
]
