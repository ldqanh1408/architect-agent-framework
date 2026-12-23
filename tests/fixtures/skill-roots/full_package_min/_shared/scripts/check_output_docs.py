#!/usr/bin/env python3
"""Validate the shared output contract for every .md under an output root.

E-3 (MASTER-PLAN §9.2): failures are repair receipts, not prose. Without a stable
rule code and a bounded subject, an agent handed a bullet list rewrites the whole
page. `--json` therefore emits one JSON object per finding with {rule_code,
subject, path, line, measured, supported_fixes[]}; the human lines are a rendering
of the same objects. Unknown keys in a skill-contract.yml are rejected rather than
ignored (archify's additionalProperties:false posture).

MOD-4/MOD-5 (PLAN-SKILL-OUTPUT-MODULARIZATION §3.2, §6) add the concern-module
axis: each concern module owns an ID prefix, so a page under `12-events/` citing
`API-007` is writing someone else's namespace, and a page carrying more than two
prefixes has several concerns in it. The first is a structure defect and blocks;
the second is a content defect and is *reported open* (PLAN-C4 §9.4 BP-4) unless
`--strict` promotes it.
"""
from pathlib import Path
import argparse, json, re, yaml
PLACEHOLDERS=re.compile(r"{{[^}]+}}|\b(?:TODO|TBD|FIXME)\b",re.I)
SECRET=re.compile(r"(?i)(?:api[_-]?key|secret|password)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{16,}")
REQUIRED=("## Summary","## Detailed Description","## Traceability","## Verification")
PROVENANCE=("provided","observed","derived","decided","assumed","unknown","source_hash","stable id")
# MOD-4: SEC/OBS/RES/DEP join the vocabulary because §3.2 hands those prefixes to
# the security / observability / resilience / clients concern modules. The group
# captures the prefix so one regex serves both "is there a stable ID" and "whose
# namespace is it".
# WO-08: SEAM joins the vocabulary — a blocked-seam page is rendered FROM a
# `seam-ledger.yml` entry and carries `SEAM-nnnn` as its stable ID (W-32). The
# ledger id is the page's stable id, so `check_output_docs.py --strict` must
# accept it as a legal page class rather than flag MISSING-STABLE-ID.
STABLE_ID=re.compile(r"\b(ADR|API|CAP|CRYPTO|DEP|ENTITY|EVAL|FIT|MEMORY|MSG|OBS|PROMPT|REQ|RES|SEAM|SEC|STAGE|STREAM|THREAT)-[A-Z0-9]+\b")
STABLE_ID_PREFIXES="ADR/API/CAP/CRYPTO/DEP/ENTITY/EVAL/FIT/MEMORY/MSG/OBS/PROMPT/REQ/RES/SEAM/SEC/STAGE/STREAM/THREAT"
# MOD-4: concern-module folder -> the ID prefix that module owns (§3.2). Rendered
# from the generator's ARCHETYPE_MODULES, never hand-maintained here.
CONCERN_MODULE_PREFIX={
    "11-aggregates":"ENTITY",
    "11-api":"API",
    "11-audience":"REQ",
    "11-authn":"API",
    "11-capabilities":"CAP",
    "11-glossary":"ENTITY",
    "11-host-contract":"API",
    "11-ingest":"MSG",
    "11-model-invocation":"DEP",
    "11-pipeline":"STAGE",
    "11-provider-contract":"DEP",
    "11-public-api":"API",
    "11-signals":"OBS",
    "11-storage-class":"ENTITY",
    "11-test-levels":"FIT",
    "11-topology":"DEP",
    "11-ui-surface":"API",
    "12-alternatives":"ADR",
    "12-authz":"REQ",
    "12-domain-events":"MSG",
    "12-environments":"ENTITY",
    "12-events":"MSG",
    "12-extension-points":"DEP",
    "12-information-architecture":"ENTITY",
    "12-lifecycle":"MSG",
    "12-performance":"OBS",
    "12-presigned-access":"API",
    "12-prompt-assets":"PROMPT",
    "12-provisioning":"ENTITY",
    "12-slo":"RES",
    "12-state":"ENTITY",
    "12-storage":"ENTITY",
    "12-translation":"ENTITY",
    "12-value-streams":"STREAM",
    "13-api-consumption":"DEP",
    "13-clients":"DEP",
    "13-failure-mapping":"RES",
    "13-invariants":"REQ",
    "13-networking":"API",
    "13-org-topology":"DEP",
    "13-packaging":"ENTITY",
    "13-quota":"OBS",
    "13-release-strategy":"ADR",
    "13-resilience-drills":"RES",
    "13-retrieval":"ENTITY",
    "13-serving":"API",
    "13-session":"ENTITY",
    "14-crypto":"CRYPTO",
    "14-data":"ENTITY",
    "14-lineage":"DEP",
    "14-memory":"MEMORY",
    "20-accessibility":"SEC",
    "20-alerting":"MSG",
    "20-credentials":"SEC",
    "20-deprecations":"RES",
    "20-freshness":"OBS",
    "20-guardrails":"SEC",
    "20-lifecycle":"RES",
    "20-policies":"ADR",
    "20-quality-gates":"REQ",
    "20-retention":"SEC",
    "20-rollback":"RES",
    "20-sandboxing":"SEC",
    "20-secrets":"SEC",
    "20-security":"SEC",
    "20-versioning":"ADR",
    "21-alternatives":"ADR",
    "21-audit":"OBS",
    "21-compatibility":"RES",
    "21-cost":"OBS",
    "21-distribution":"DEP",
    "21-evaluation":"EVAL",
    "21-idempotency":"MSG",
    "21-observability":"OBS",
    "21-performance":"OBS",
    "21-quality":"OBS",
    "21-retention":"SEC",
    "22-resilience":"RES",
    "22-threat-model":"THREAT",
    "22-token-budget":"FIT",
}
# MOD-6: concern-module folders that were renamed (PLAN-C4 §10.3). `11-communication`
# was split into 11-api/12-events/13-clients and the inbound surface kept the slot,
# so a page still at the old path is anchored on the module that inherited it rather
# than going unchecked. Append-only, and rendered from MODULE_FOLDER_ALIASES.
CONCERN_MODULE_ALIAS={
    "11-communication":"11-api",
}
# MOD-5: an overview longer than this has stopped being an overview (§6).
OVERVIEW_MAX_LINES=400
ORACLE=re.compile(r"(?:`[^`]+`|argv|exit(?:_code)?|oracle|command)",re.I)
# E-3: known skill-contract.yml keys (the 19-key contract PLUS the catalog's own
# routing/authoring keys that every shipped contract carries). Any key outside this
# set is rejected — a typo'd or invented key must not be silently ignored.
CONTRACT_KEYS={
    "schema_version","skill","kind","role","triggers","anti_triggers",
    "required_inputs","optional_inputs","forbidden_inputs","owns","read_only",
    "forbidden_writes","required_outputs","completion_evidence","blocking_conditions",
    "resume_policy","context_loading","engineering_discipline","validators",
    # catalog routing/authoring keys (verified present in shipped contracts)
    "cluster_id","compatible_task_families","concerns","fitness_prefix",
    "iso_aspects","phase","profile","viewpoints",
    # task-skill keys (verified present in exported_skills/tasks/** contracts)
    "compatible_domain_clusters","family_id","procedure",
    # V3-08: artifacts now land in shared topic folders, so each one has to say
    # which skill and which run wrote it. E-3 rejects unknown keys rather than
    # ignoring them, so the key has to be declared here in the same change that
    # starts emitting it.
    "provenance",
}

def _finding(rule_code, subject, path, line, measured, fixes):
    """One repair-receipt finding (E-3): stable code, bounded subject, measured evidence."""
    return {"rule_code":rule_code,"subject":subject,"path":str(path),"line":line,
            "measured":measured,"supported_fixes":fixes}

def _expect_prefix_arg(value):
    """Parse one --expect-prefix DIR=PREFIX pair (MOD-4)."""
    folder,sep,prefix=value.partition("=")
    if not sep or not folder.strip() or not prefix.strip():
        raise argparse.ArgumentTypeError(f"expected DIR=PREFIX, got {value!r}")
    return folder.strip().strip("/"),prefix.strip().upper()

def _module_anchor(page,root,table,aliases=None):
    """The concern module a page lives in, and the prefix that module owns.

    Returns `(written_folder, live_folder, prefix)` or None.

    MOD-4 mirrors E-2's owner anchor one level down: E-2 asks "does this page use
    the *skill's* prefix", this asks "does this page use its *module's* prefix".
    The deepest module folder between the root and the page wins, so a page nested
    below `12-events/` is still anchored on events. The root's own name is the last
    candidate: pointing output_root straight at `12-events/` must not disable the
    check that folder exists to make.

    MOD-6 adds the renamed folders. A page still sitting under `11-communication/`
    resolves to the module that inherited that name, which is what "the old path
    still resolves" has to mean for a checker: the alternative is that renaming a
    folder silently switches its pages off. Live names are tried before aliases, so
    a `--expect-prefix` the caller typed always wins over a recorded rename -- an
    override is a statement about this run, an alias is a statement about history.
    """
    if aliases is None: aliases=CONCERN_MODULE_ALIAS
    try: parts=page.relative_to(root).parts[:-1]
    except ValueError: return None
    for part in list(reversed(parts))+[root.name]:
        if part in table: return part,part,table[part]
        live=aliases.get(part)
        if live in table: return part,live,table[live]
    return None

def _is_overview(page):
    """MOD-5: a page that is the module's overview, by name or by folder."""
    return page.stem.lower().endswith("overview") or page.parent.name.lower().endswith("-overview")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("output_root",type=Path)
    ap.add_argument("--contract",type=Path)
    ap.add_argument("--json",action="store_true",help="emit one repair-receipt object per finding (E-3)")
    ap.add_argument("--strict",action="store_true",
                    help="T4: treat advisory content findings (shallow, provenance) as blocking")
    ap.add_argument("--expect-prefix",type=_expect_prefix_arg,action="append",default=[],metavar="DIR=PREFIX",
                    help="MOD-4: anchor a concern-module folder on an ID prefix, or override a declared one")
    args=ap.parse_args()
    root=args.output_root.resolve()
    module_prefix=dict(CONCERN_MODULE_PREFIX); module_prefix.update(dict(args.expect_prefix))
    findings=[]  # each is a dict (E-3)
    # BP-4 (PLAN-C4 §9.4): structure fails the build, content is reported open.
    # MOD-5's findings are content, so they land here and never set the exit code
    # unless --strict says otherwise.
    advisories=[]
    pages=sorted(root.rglob("*.md")) if root.is_dir() else []
    if not pages:
        findings.append(_finding("NO-OUTPUTS","output_root",root,1,
                                 "no Markdown outputs found",["point output_root at a workspace architecture/ tree"]))
    if args.contract:
        contract=yaml.safe_load(args.contract.read_text(encoding="utf-8")) if args.contract else None
        if isinstance(contract,dict):
            # E-3: reject unknown keys instead of ignoring them.
            unknown=sorted(set(contract)-CONTRACT_KEYS)
            if unknown:
                findings.append(_finding("UNKNOWN-CONTRACT-KEY","skill-contract.yml",args.contract,1,
                                         f"keys outside the contract schema: {', '.join(unknown)}",
                                         [f"remove or rename {k}" for k in unknown]))
            # E-2 (MASTER-PLAN §9.2): the stable-ID rule cannot see the owner when
            # the regex matches any FIT-* on a word boundary. Anchor the owner check
            # on the selected skill's own fitness_prefix read from its contract, so a
            # page citing a colliding sibling's prefix (e.g. BE-FIT when the owner is
            # backend-service-architect → BSA-FIT) is a finding, not a pass.
            owner_prefix=(contract.get("fitness_prefix") or "").strip()
            # V3-19: a required output is `{path, page_class}` for the 293 skills
            # that write pages. The orchestrator hands back route decisions rather
            # than files, so its four entries stay plain strings — read both.
            for expected in contract.get("required_outputs",[]):
                declared=expected.get("page_class") if isinstance(expected,dict) else None
                expected=expected.get("path","") if isinstance(expected,dict) else expected
                tail=Path(expected).name
                if tail and "{" not in tail and not any(p.name==tail for p in pages):
                    shape=f" (page class {declared})" if declared else ""
                    findings.append(_finding("MISSING-REQUIRED-OUTPUT",expected,args.contract,1,
                                             f"no page named {tail}{shape}",["author the required output page"]))
            if owner_prefix:
                owner_id=re.compile(rf"\b{re.escape(owner_prefix)}-[A-Z0-9]+\b")
                for page in pages:
                    text=page.read_text(encoding="utf-8")
                    if owner_id.search(text):
                        continue
                    # The page may still carry a generic stable ID (REQ/ADR/API/...).
                    if STABLE_ID.search(text):
                        findings.append(_finding("FIT-PREFIX-MISMATCH",page.name,page,1,
                                                 f"stable ID present but none uses owner prefix '{owner_prefix}'",
                                                 [f"cite the owning skill's FIT ID ({owner_prefix}-NNN), not a sibling's prefix"]))
    for page in pages:
        text=page.read_text(encoding="utf-8")
        if PLACEHOLDERS.search(text):
            findings.append(_finding("UNRESOLVED-PLACEHOLDER",page.name,page,1,
                                     "unresolved {{...}}/TODO/TBD/FIXME",["replace every placeholder with sourced content or an explicit unknown"]))
        if SECRET.search(text):
            findings.append(_finding("POSSIBLE-SECRET",page.name,page,1,
                                     "secret-shaped literal",["remove the literal; reference a vault entry"]))
        words=len(text.split())
        if words < 80:
            findings.append(_finding("SHALLOW-CONTENT",page.name,page,1,
                                     f"{words} words < 80",["expand to at least 80 words of specification"]))
        # MOD-5: overview length is measured on every page, README included -- a
        # 900-line README *is* the overview it is being read as.
        if _is_overview(page):
            lines=len(text.splitlines())
            if lines>OVERVIEW_MAX_LINES:
                advisories.append(_finding("MODULE-CONFLATION",page.name,page,1,
                                           f"overview is {lines} lines > {OVERVIEW_MAX_LINES}",
                                           ["move each concern's detail into its own concern module page and keep the overview as the whitebox summary"]))
        if page.name.lower() not in {"readme.md","index.md"}:
            for heading in REQUIRED:
                if heading not in text:
                    findings.append(_finding("MISSING-HEADING",page.name,page,1,
                                             f"missing {heading}",
                                             [f"add '{heading}' (executable spine, MASTER-PLAN §6.2)"]))
            seen_prefixes=sorted({m.group(1) for m in STABLE_ID.finditer(text)})
            if not seen_prefixes:
                findings.append(_finding("MISSING-STABLE-ID",page.name,page,1,
                                         f"missing stable ID (no {STABLE_ID_PREFIXES})",
                                         ["add a stable ID from the owning skill's fitness_prefix (O4)"]))
            # WO-08 (W-32): a blocked-seam page is rendered FROM a seam-ledger
            # entry and carries `SEAM-nnnn` as its stable id. `SEAM` is not a
            # concern-module namespace — it is a gap id — so it must not count as a
            # namespace the page is conflating or writing from someone else's.
            namespace_prefixes=[p for p in seen_prefixes if p!="SEAM"]
            # MOD-4: the page sits in a concern module whose namespace is declared,
            # and writes IDs from someone else's namespace. Silent about a page
            # with no ID at all -- MISSING-STABLE-ID already owns that case.
            anchor=_module_anchor(page,root,module_prefix)
            if anchor and namespace_prefixes:
                folder,live,expected=anchor
                where=f"'{folder}/'" if folder==live else f"'{folder}/' (renamed to '{live}/')"
                if expected not in namespace_prefixes:
                    fixes=[f"renumber the page's IDs to {expected}-NNN",
                           f"move the page under the concern module that owns {namespace_prefixes[0]}-"]
                    if folder!=live:
                        # MOD-6: the alias kept the page checkable; say which name is current.
                        fixes.append(f"'{folder}/' was renamed to '{live}/' - author under the current name")
                    findings.append(_finding("MODULE-PREFIX-MISMATCH",page.name,page,1,
                                             f"page under {where} cites {', '.join(p+'-' for p in namespace_prefixes)} IDs "
                                             f"but that concern module's declared prefix is '{expected}'",
                                             fixes))
            # MOD-5: more than two namespaces on one page is the conflation §6
            # exists to catch. README/index pages are exempt: an index that links
            # every ID in the tree is doing its job. A page that only cites `SEAM-`
            # ids is a blocked-seam placeholder, not a conflation.
            if len(namespace_prefixes)>2:
                advisories.append(_finding("MODULE-CONFLATION",page.name,page,1,
                                           f"page carries {len(namespace_prefixes)} distinct ID prefixes ({', '.join(namespace_prefixes)}) > 2",
                                           ["split the page so each concern module owns its own page (PLAN-SKILL-OUTPUT-MODULARIZATION 3)"]))
            lower=text.lower()
            if not any(marker in lower for marker in PROVENANCE):
                findings.append(_finding("MISSING-PROVENANCE",page.name,page,1,
                                         "no claim provenance classification or source hash",
                                         ["classify each claim as provided/observed/derived/decided/assumed/unknown or cite a source_hash"]))
            verification=text.split("## Verification",1)[-1]
            if not ORACLE.search(verification):
                findings.append(_finding("NO-VERIFICATION-ORACLE",page.name,page,1,
                                         "verification lacks executable oracle/command evidence (## Verification needs a backticked command, argv, exit code, oracle, or command)",
                                         ["add a backticked command, argv, exit code, oracle, or command inside ## Verification"]))
        for target in re.findall(r"\[[^]]*\]\(([^)]+\.md)(?:#[^)]+)?\)",text):
            if target.startswith(("http://","https://")): continue
            dest=(page.parent/target).resolve()
            try: dest.relative_to(root)
            except ValueError:
                findings.append(_finding("LINK-ESCAPES-ROOT",page.name,page,1,
                                         f"link escapes output root: {target}",
                                         ["make the link resolve inside the output root, or point at the workspace root"]))
                continue
            if not dest.exists():
                findings.append(_finding("BROKEN-LINK",page.name,page,1,
                                         f"broken link: {target}",["create the target or fix the path"]))
    # T4 (MASTER-PLAN §6.4): --strict adds structural checks the loose mode skips —
    # exactly one H1 and no duplicated headings. A page with two H1s or a repeated
    # heading is a shape defect a reader trips over, but one the base spine check
    # (which only asserts presence) cannot see.
    if args.strict:
        for page in pages:
            if page.name.lower() in {"readme.md","index.md"}:
                continue
            text=page.read_text(encoding="utf-8")
            h1=re.findall(r"^#\s+.+$",text,re.M)
            if len(h1)!=1:
                findings.append(_finding("STRICT-H1-COUNT",page.name,page,1,
                                         f"expected exactly one H1, found {len(h1)}",
                                         ["keep exactly one H1 title; demote extra headings to H2+"]))
            headings=re.findall(r"^##\s+([^\n]+)$",text,re.M)
            dup={h.lower() for h in headings if sum(1 for x in headings if x.lower()==h.lower())>1}
            if dup:
                findings.append(_finding("STRICT-DUPLICATE-HEADING",page.name,page,1,
                                         f"duplicate headings: {', '.join(sorted(dup))}",
                                         ["rename or merge duplicated ## headings"]))
        # --strict is what its help text has always said it is: the advisory
        # content findings become blocking. Nothing new is measured, the same
        # receipts change side.
        findings.extend(advisories); advisories=[]
    def render_advisories():
        if not advisories: return
        print(f"REPORTED ({len(advisories)} content finding(s), non-blocking - PLAN-C4 9.4 BP-4)")
        for f in advisories:
            print(f"- [{f['rule_code']}] {f['path']}:{f['line']} - {f['measured']}")
    if args.json:
        print(json.dumps({"passed":not findings,"count":len(findings),"findings":findings,
                          "advisories":advisories},indent=2,ensure_ascii=False))
        return 1 if findings else 0
    print(f"scanned: {len(pages)} pages")
    if findings:
        # Human output keeps the legacy message wording (which existing tests and
        # agents match on) prefixed with the stable rule code — E-3 adds the code,
        # it does not remove the prose that callers already parse.
        print("FAILED")
        for f in findings:
            msg = f["measured"]
            if f["rule_code"] == "UNRESOLVED-PLACEHOLDER" and "placeholder" not in msg.lower():
                msg = f"unresolved placeholder: {msg}"
            elif f["rule_code"] == "MISSING-STABLE-ID" and "stable ID" not in msg.lower():
                msg = f"missing stable ID: {msg}"
            print(f"- [{f['rule_code']}] {f['path']}:{f['line']} - {msg}")
        render_advisories()
        return 1
    render_advisories()
    print(f"PASSED: {len(pages)} pages")
    return 0
if __name__=="__main__": raise SystemExit(main())
