## Summary

### What changed and why
Describe what changed, why it is needed, and the main file a reviewer should open first.

### Related Issues
Fixes #(issue number)

---

## Kind of change
- [ ] Bug fix
- [ ] Feature / enhancement
- [ ] Frame or skill descriptor change
- [ ] Docs / CI / tooling only

---

## Verification

### Tests run (tier)
List the exact commands run and their tier (T1 unit/integration, T2 hermetic E2E in `tests/e2e`, Node DSH tests):
- `python -m ruff check architect_framework tests scripts`:
- `python -m pytest -q ...`:
- `python scripts/dev_check.py` / `python scripts/check_import_contracts.py` (if run):

### Checks
- [ ] User-facing text checked (`tests/test_user_view.py`, `tests/test_command_prompts.py`): no internal state paths, FSM state ids, DP ids, job ids, or raw JSON leak to user text.
- [ ] Release notes / Compatibility notes updated if any public surface changed (see `docs/reference/COMPATIBILITY.md`).
- [ ] For a frame or skill root change: pasted `architect-runtime skills list` output before and after below.
- [ ] All tests pass with no repository secrets or API keys (`AAF_DECISION_API_KEY=""`).
- [ ] No `except Exception` that swallows errors; docstrings and type hints on new public functions.

### Frame change output (`architect-runtime skills list` before and after, if applicable)
```text
Not applicable (or paste before / after output here).
```
