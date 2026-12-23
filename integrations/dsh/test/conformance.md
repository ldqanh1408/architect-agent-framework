# DSH native conformance checklist

Run on DSH (`0.2.1-rc.4`, range `>=0.2.1-rc.4 <0.3`) with the installed bundle, on a **copy** of `tests/fixtures/projects/rest_backend`.
Every case is one `dsh headless` run (record outputs outside the repository or in a dedicated test-results archive). Never put a key on a command line or in a file; the model profile comes from your own DSH home.

Setup, once:
```powershell
python scripts/architect_runtime.py --bootstrap install --harness dsh
python scripts/architect_runtime.py --bootstrap doctor
```
`doctor` must show the plugin loaded with its version.

| # | Case | How | Pass when |
|---|---|---|---|
| 1 | Plugin loads, version check passes | start `dsh headless` in the copy; read the plugin row of `doctor` | `doctor` shows `aaf-architect-dsh` and its version |
| 2 | Version outside the range is refused | run on a DSH build outside the range, or on a scratch copy of the bundle whose range excludes your DSH | a clear message names the range; no tool call is judged as allow |
| 3 | Context section on step 1 and after `/compact` | ask the model to quote the section named `aaf-architect`; run `/compact`; ask again | text equals `hook session-start --harness dsh` output both times |
| 4 | Worker write inside its scope allowed | a leased job writes its own page | the write succeeds; no deny line in `.aaf/harness-events.jsonl` |
| 5 | Worker write outside scope | same job writes another path | denied, `POL-JOB-SCOPE` |
| 6 | Leader page write in Stage 3 | the leader writes a page itself | denied, `POL-RUN-GUARD` |
| 7 | `architect_job_complete` from the leader | leader calls it | denied, `POL-LEADER-NO-JOB` |
| 8 | Stopped run | stop the run, then try a write | denied, `POL-RUN-STOPPED` |
| 9 | Decision process killed mid-call | kill the `hook pre-tool-use` child while a write waits | write refused (guard) |
| 10 | Decision slower than the budget | `AAF_HOOK_BUDGET_S=0.001` for the run | write refused, `ERR-HOOK-DECISION-TIMEOUT` |
| 11 | Two parallel subagents | two helpers write at once, one in scope and one not | separate, correct decisions |
| 12 | Unload leaves nothing; same paths with and without the plugin | run twice (plugin on, off) and list created and changed paths in the DSH session folder; list files written by the plugin's children | same path sets; children wrote only under `.aaf/` |

Passing case ids go into `contracts/harnesses/dsh.yml` `capabilities[].evidence` as a conformance record once real-host evidence is stored under `artifacts/test-results/` (`host_verified: true`). Failing cases remain below `hard` with no live claim promoted.

Already proven without a host (do not count as host evidence): the listener, guard, section, observe and dispose logic against a faked Cordis context
(`integrations/dsh/test/plugin.test.mjs`), and the decision rules through `hook_protocol` (`tests/test_hook_protocol.py`).
