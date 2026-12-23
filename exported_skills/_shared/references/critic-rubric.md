# Stage 4 Deterministic Verification Chain & Adversarial JEV `DP-07` Rubric

## 1. Deterministic Verification Specifications (`PageVerificationChain`)

1. `FrontmatterProvenanceSpec`: Valid YAML frontmatter, `owner`, `kind`, and zero scaffold stub markers.
2. `TenSectionSpineSpec`: All 10 required H2 headings (`## 1.` .. `## 10.`) and profile-specific Section 2 heading.
3. `BTemplateHeadingsAndNoMustacheSpec`: Required domain headings from `{shared_assets_root}/output-template-<page_class>.md` and zero `{{MUSTACHE}}` tokens.
4. `NormativeAndFitnessPrefixSpec`: Valid `id_prefix` and `fitness_prefix` tokens in normative and verification tables.
5. `OwnershipAndForbiddenWritesSpec`: Path matches `owns` and avoids `forbidden_writes`.
6. `VerbatimSourceAnchorSpec`: Character-for-character verbatim quote verification against upstream sources.
7. `CrossCorpusCloneSpec`: Structural MinHash/shingle clone verification across sibling pages.
8. `JevDp07SpecialistRubricBuilder`: Synthesizes `chk_*`, `mech_*`, `fail_*`, `orc_*`, `orcn_*` questions when `execution_mode == "skill_body_injected"`.
