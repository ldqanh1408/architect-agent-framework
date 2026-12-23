"""Stage 0 Probe Service: source inventory and domain-skill classification.

Archetypes are discovered from the validated ``exported_skills/domains/*/*``
frame leaves through the existing FrameCatalog. Classification only uses
observed source/goal evidence and abstains when evidence is insufficient or
ambiguous. It never supplies a synthetic default archetype.

The source inventory remains metadata-only; bounded source text is retained
only in-memory for the duration of classification and is never persisted.
Socratic ambiguity is reported as not evaluated until an authoritative
question contract is available. A missing question policy is not a pass.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage0_clarification import CONTEXTS_QUESTION_ID, Stage0Clarification
from architect_framework.application.stages.stage0_contexts import derive_contexts
from architect_framework.application.stages.stage0_evidence import (
    build_decision_record,
    detect_load_bearing_unknowns,
    reconcile_clarified_unknowns,
)
from architect_framework.application.stages.stage0_facts import FactExtractor, facts_ref_for, facts_to_json
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner, SourceRecord
from architect_framework.application.stages.stage0_select import SelectionPolicy, rank, rule_choice
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import PipelineError


def write_project_passport(workspace_root: Path | str, passport: Mapping[str, Any]) -> Path:
    """Single writer for ``project_passport`` (S02.1)."""
    target = layout_for(workspace_root).path("project_passport")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(dict(passport), indent=2, ensure_ascii=False))
    return target


def append_source_fact(workspace_root: Path | str, fact: Mapping[str, Any]) -> None:
    """Single writer helper updating ``source_facts`` with an interaction fact (S02.1)."""
    facts_path = layout_for(workspace_root).path("source_facts")
    facts_data: dict[str, Any] = {"schema_version": "aaf-source-facts/v1", "facts": []}
    if facts_path.is_file():
        loaded = json.loads(facts_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            facts_data = loaded
    facts = [f for f in (facts_data.get("facts") or []) if f.get("id") != fact.get("id")]
    facts.append(dict(fact))
    facts_data["facts"] = facts
    facts_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(facts_path, json.dumps(facts_data, indent=2, ensure_ascii=False) + "\n")


def clean_slug(val: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_\-\.]+", "-", val.strip().lower())
    return re.sub(r"-+", "-", s).strip("-")


@dataclass(frozen=True)
class AmbiguityQuestion:
    """Structured Socratic clarification question."""

    id: str
    dimension: str
    taxonomy_category: str
    question: str
    options: list[dict[str, Any]]
    impact_if_unanswered: str
    reversal_trigger: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PASSPORT_SCHEMA_VERSION = "aaf-project-passport/v3"
PASSPORT_SCHEMA_REF = "schemas/policy.schema.json#/$defs/project-passport"


@dataclass(frozen=True)
class ProjectPassport:
    """Immutable Project Passport v3: a ranked set of skills with an optional primary (O-01)."""

    schema: str
    generated_at: str
    workspace: str
    project_slug: str
    project_title: str
    skills: list[dict[str, Any]]
    primary: str | None
    decision: dict[str, Any]
    catalog: dict[str, Any]
    candidates: list[dict[str, Any]]
    source_snapshot_sha256: str
    facts_ref: dict[str, Any] | None = None
    assumptions: list[dict[str, Any]] = field(default_factory=list)
    unknowns: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self, contracts_repo: app_ports.ContractRepoPort | None = None) -> dict[str, Any]:
        """The v3 payload, validated against its schema; a violation is raised, never written."""
        payload = asdict(self)
        if payload.get("facts_ref") is None:
            payload.pop("facts_ref", None)
        repo = contracts_repo or app_ports.get_contract_repo()
        problems = list(repo.violations_against(PASSPORT_SCHEMA_REF, payload))
        if problems:
            raise PipelineError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                "project passport does not match " + PASSPORT_SCHEMA_REF + ": " + "; ".join(problems),
            )
        return payload


class Stage0ProbeService:
    """Run source inventory and classify only against validated domain skill frames."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        jev_gateway: app_ports.JevGatewayPort | None = None,
        scanner: app_ports.ScannerPort | None = None,
        frame_catalog: app_ports.FrameCatalogPort | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.jev_gateway = jev_gateway or app_ports.get_jev_gateway()
        self.frame_catalog = frame_catalog or app_ports.get_frame_catalog()
        self.scanner = SourceInventoryScanner(self.workspace_root, self.contracts_repo, scanner=scanner)
        self.selection_policy = SelectionPolicy.from_contract(self.contracts_repo.load_file("dp/DP-01.yml"))

    def extract_candidate_bounded_contexts(self, files: list[dict[str, Any]]) -> list[str]:
        """Context names from module boundaries and document headings; never from bare file names (PRB-06)."""
        facts = FactExtractor(self.workspace_root, self.contracts_repo).extract(
            [str(f.get("rel_path") or "") for f in files if f.get("rel_path")]
        )
        return sorted(c.name for c in derive_contexts(facts, self.contracts_repo))

    def classify_project_passport(
        self,
        files: list[dict[str, Any]],
        goal: str = "",
        snapshot_hash: str = "",
        source_text: str = "",
    ) -> ProjectPassport:
        """Rank skill frames from typed facts; the rule decides only what the frames' conditions settle."""
        del source_text  # the facts replace the concatenated corpus text
        rel_paths = [str(f.get("rel_path") or "") for f in files if f.get("rel_path")]
        facts = FactExtractor(self.workspace_root, self.contracts_repo).extract(rel_paths, goal)
        layout = layout_for(self.workspace_root)
        facts_text = json.dumps(facts_to_json(facts), indent=2, ensure_ascii=False)
        facts_bytes = facts_text.encode("utf-8")
        atomic_write(layout.path("source_facts"), facts_bytes)
        facts_ref = facts_ref_for(
            facts,
            rel_path=layout.rel("source_facts"),
            source_snapshot_sha256=snapshot_hash,
            raw_bytes=facts_bytes,
        )
        catalog = self.frame_catalog.load_domain_archetypes()
        archetypes_by_id = {item["skill_id"]: item for item in catalog["archetypes"]}
        ranked = rank(facts, catalog["archetypes"])
        by_fact = {f.id: f for f in facts}
        signals = {c.skill_id: [self._describe(by_fact[i]) for i in c.fact_ids] for c in ranked}
        chosen = rule_choice(ranked, self.selection_policy)
        decision = {
            "choice": "abstain",
            "verified": False,
            "origin": "abstained",
            "confidence": 0.0,
            "rail": "abstained",
        }
        if chosen is not None:
            decision = self._decide(chosen, ranked, catalog, snapshot_hash)
            if decision["choice"] != "pass" or not decision["verified"]:
                chosen = None
        primary_id = chosen.skill_id if chosen else None
        skills = self._ranked_skills(ranked, archetypes_by_id, signals, primary_id)
        contexts = derive_contexts(facts, self.contracts_repo)
        unknowns = detect_load_bearing_unknowns(
            facts,
            primary=primary_id,
            ranked=ranked,
            contexts=contexts,
            searched_paths=rel_paths,
        )
        decisions = [
            build_decision_record(
                decision_point="DP-01",
                choice=primary_id or str(decision["choice"]),
                verified=bool(decision["verified"]),
                origin=str(decision["origin"]),
                confidence=float(decision["confidence"]),
                rail=str(decision["rail"]),
                fact_ids=list(chosen.fact_ids) if chosen else [],
                catalog_sha256=str(catalog["sha256"]),
                source_snapshot_sha256=snapshot_hash,
            )
        ]
        return ProjectPassport(
            schema=PASSPORT_SCHEMA_VERSION,
            generated_at=datetime.now(timezone.utc).isoformat(),
            workspace=str(self.workspace_root),
            project_slug=clean_slug(self.workspace_root.name) or "project-system",
            project_title=self.workspace_root.name.replace("-", " ").title(),
            skills=skills,
            primary=primary_id,
            decision=decision,
            catalog={
                "source": str(catalog["source"]),
                "count": int(catalog["count"]),
                "sha256": str(catalog["sha256"]),
            },
            candidates=[c.to_dict() for c in ranked[:5]],
            source_snapshot_sha256=snapshot_hash,
            facts_ref=facts_ref,
            assumptions=[],
            unknowns=unknowns,
            decisions=decisions,
        )

    @staticmethod
    def _ranked_skills(
        ranked: list[Any], archetypes_by_id: Mapping[str, Any], signals: Mapping[str, list[str]], primary_id: str | None
    ) -> list[dict[str, Any]]:
        return [
            {
                "skill_id": c.skill_id,
                "rank": position,
                "role": "primary" if c.skill_id == primary_id else "supporting",
                "cluster": str(archetypes_by_id[c.skill_id].get("cluster_id") or ""),
                "origin": "rule",
                "evidence": signals[c.skill_id],
            }
            for position, c in enumerate(ranked, start=1)
        ]

    def _decide(self, chosen: Any, ranked: list[Any], catalog: Mapping[str, Any], snapshot_hash: str) -> dict[str, Any]:
        """Ask the judge to confirm the rule's choice; the verdict becomes the passport decision."""
        runner_up = next((c.score for c in ranked if c is not chosen), 0)
        subject = {
            "archetype": chosen.skill_id,
            "score": chosen.score,
            "runner_up_score": runner_up,
            "evidence_kinds": sorted(chosen.kinds),
            "minimum_evidence_kinds": self.selection_policy.minimum_evidence_kinds,
            "minimum_margin": self.selection_policy.minimum_margin,
            "fact_ids": list(chosen.fact_ids),
            "catalog_sha256": catalog["sha256"],
            "source_snapshot_sha256": snapshot_hash,
        }
        dp01 = self.contracts_repo.load_file("dp/DP-01.yml")
        verdict = self.jev_gateway.evaluate_decision(
            dp_id="DP-01",
            subject=subject,
            deterministic_check=lambda candidate: self._verify_rule_choice(candidate, subject),
            min_confidence=float(dp01["min_confidence"]),
            allow_defaults=False,
        )
        verified = bool(getattr(verdict, "verified", False))
        fallback = str(getattr(verdict, "rail_fallback_reason", "") or "")
        return {
            "choice": str(getattr(verdict, "choice", "abstain")),
            "verified": verified,
            "origin": "rule" if verified else "abstained",
            "confidence": float(getattr(verdict, "confidence", 0.0)) if verified else 0.0,
            "rail": str(getattr(verdict, "rail", "abstained")),
            **({"rail_fallback_reason": fallback} if fallback else {}),  # only when Rail A was asked and did not settle it
        }

    @staticmethod
    def _describe(fact: Any) -> str:
        return f"{fact.kind}:{fact.value}@{fact.path}:{fact.line}" if fact.path else f"{fact.kind}:{fact.value}"

    def _verify_rule_choice(self, candidate: Any, subject: Mapping[str, Any]) -> bool | None:
        """Recheck every condition of the rule against its subject."""
        if not isinstance(candidate, Mapping) or dict(candidate) != dict(subject):
            return None
        enough_kinds = len(candidate["evidence_kinds"]) >= self.selection_policy.minimum_evidence_kinds
        margin = int(candidate["score"]) - int(candidate["runner_up_score"])
        return (
            True if enough_kinds and margin >= self.selection_policy.minimum_margin and candidate["fact_ids"] else None
        )

    @staticmethod
    def _has_primary(passport: ProjectPassport) -> bool:
        return bool(passport.primary) and passport.decision["choice"] == "pass" and bool(passport.decision["verified"])

    @staticmethod
    def _ambiguity_report(passport: ProjectPassport) -> dict[str, Any]:
        """Expose the Socratic gate as not evaluated until its rule contract exists."""
        return {
            "status": "NOT_EVALUATED_RULES_UNCONFIGURED",
            "rule_source": None,
            "questions": [],
            "assumptions": [],
            "missing_dimensions": ["socratic_question_contract"],
            "reason": (
                "No authoritative Socratic question contract is configured. Stage 0 does not "
                "infer that the six-dimension ambiguity gate passed."
            ),
            "archetype_classification": "PASS" if Stage0ProbeService._has_primary(passport) else "ABSTAINED",
        }

    def refresh_inventory(self, sources: list[str | Path] | None = None) -> dict[str, Any]:
        """Scan the sources again and persist the inventory and the signed snapshot (nothing else)."""
        inventory = self.scanner.scan(sources)
        layout = layout_for(self.workspace_root)
        ensure_aaf_dir(layout.aaf_dir)
        atomic_write(layout.path("source_inventory"), json.dumps(inventory, indent=2))
        snapshot_payload = {
            "schema_version": "aaf-source-snapshot/v2",
            "snapshot_sha256": inventory["source_snapshot_sha256"],
            "source_count": inventory["source_count"],
            "sources": inventory.get("files", []),
            "scanned_at": inventory["scanned_at"],
        }
        canonical_snapshot = json.dumps(snapshot_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        snapshot_payload["snapshot_signature"] = KeyProvider.get_run_key().sign(canonical_snapshot)
        atomic_write(layout.path("source_snapshot"), json.dumps(snapshot_payload, indent=2, ensure_ascii=False))
        return inventory

    @staticmethod
    def _clarification_question(passport: ProjectPassport) -> dict[str, Any]:
        scores = {c["skill_id"]: c["score"] for c in passport.candidates}
        return {
            "id": "DP-01-ARCHETYPE-CLARIFICATION",
            "dimension": "project_domain",
            "taxonomy_category": "domain_skill_frame",
            "question": (
                "The available source and goal evidence does not identify one domain skill "
                "with sufficient confidence. Describe the system's primary domain and the "
                "architectural responsibility it must address."
            ),
            "options": [
                {
                    "id": item["skill_id"],
                    "label": item["skill_id"],
                    "score": scores[item["skill_id"]],
                    "matched_signals": item["evidence"],
                }
                for item in passport.skills[:5]
            ],
            "impact_if_unanswered": "DP-01 remains abstained; Stage 0 cannot advance.",
            "reversal_trigger": "Provide domain evidence that yields one unique domain skill frame.",
        }

    def execute_probe(
        self,
        sources: list[str | Path] | None = None,
        goal: str = "",
        assume_defaults: bool = False,
    ) -> dict[str, Any]:
        """Scan source metadata, classify against the domain frame catalog, and persist provenance."""
        # assume_defaults is retained for API compatibility, but Stage 0 deliberately
        # does not turn it into permission to fabricate or assume an archetype.
        del assume_defaults
        inventory = self.refresh_inventory(sources)
        layout = layout_for(self.workspace_root)
        inv_file = layout.path("source_inventory")

        files = inventory.get("files", [])
        passport = self.classify_project_passport(
            files,
            goal,
            inventory["source_snapshot_sha256"],
            source_text=self.scanner._classification_corpus,
        )
        clarification = Stage0Clarification(self.workspace_root, self.contracts_repo)
        reconciled_unknowns, reconciled_assumptions = reconcile_clarified_unknowns(
            passport.unknowns,
            passport.assumptions,
            clarification,
            contexts_question_id=CONTEXTS_QUESTION_ID,
        )
        if reconciled_unknowns != passport.unknowns or reconciled_assumptions != passport.assumptions:
            passport = replace(passport, unknowns=reconciled_unknowns, assumptions=reconciled_assumptions)
        write_project_passport(self.workspace_root, passport.to_dict(self.contracts_repo))
        candidate_contexts = self.extract_candidate_bounded_contexts(files)
        ambiguity_report = self._ambiguity_report(passport)
        unresolved = [u for u in passport.unknowns if u.get("load_bearing", True) and not u.get("resolved")]
        needs_clarification = (not self._has_primary(passport)) or bool(unresolved)
        if not self._has_primary(passport):
            clarification_question = self._clarification_question(passport)
        elif unresolved:
            first_u = unresolved[0]
            clarification_question = {
                "id": str(first_u["id"]),
                "type": "CLARIFICATION",
                "prompt": str(first_u["question"]),
                "options": None,
                "why_asked": [str(first_u["reason"])],
            }
        else:
            clarification_question = None

        return {
            "status": "PROBED",
            "passport": passport.to_dict(self.contracts_repo),
            "candidate_bounded_contexts": candidate_contexts,
            "source_count": inventory["source_count"],
            "source_inventory_path": str(inv_file),
            "source_snapshot_sha256": inventory["source_snapshot_sha256"],
            "needs_clarification": needs_clarification,
            "clarification_question": clarification_question,
            "ambiguity_report": ambiguity_report,
            "job_dispatch": DispatchPlan(layout_for(self.workspace_root)).job_dispatch("probe"),
        }


__all__ = [
    "AmbiguityQuestion",
    "ProjectPassport",
    "SourceInventoryScanner",
    "SourceRecord",
    "Stage0ProbeService",
    "append_source_fact",
    "write_project_passport",
]
