"""M6-04: authority negatives at the MCP boundary: forged approval, forged receipt, stale revision, lease abuse, workspace isolation,
secrets and malformed input. Real server, real host driver, no product module patched.

Each test is named by the threat, asserts a refusal that names an error code, and asserts the workspace tree is byte-identical after.
"""

from __future__ import annotations

import copy
import json
import time
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.critic_support import finalized_project
from tests.e2e.host_driver import HostDriver, ToolError, answer_arguments, open_request
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj4_concurrent_and_forged import lease_for, send
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, IDLE, drive_to_wave, make_project
from tests.security_support import (
    TOOL_ASK_USER,
    TOOL_JOB_COMPLETE,
    TOOL_RUN_START,
    TOOL_RUN_STEP,
    DrivenProject,
    SecurityCase,
    call_error,
    snapshot,
)

OWNER = "human:test-approver"
AGENT = "system-architect-agent"
LEASES = (".aaf/leases.json",)  # the registry the test itself writes when it mints a lease
NO_APPROVAL = {k: v for k, v in ANSWERS.items() if k != "approve_tree"}


def drive_to_approval(project: Path) -> tuple[HostDriver, dict[str, Any]]:
    """Run to the approve_tree question without answering it; the plan preview is on disk."""
    driver = HostDriver(project, workers=WORKERS, answers=NO_APPROVAL)
    response = driver.call(TOOL_RUN_START, goal="document this project", profile="standard")
    for _ in range(30):
        action = response.get("action") or {}
        question = action.get("question") or {}
        if action.get("action") == "ASK_USER" and question.get("question_id") == "approve_tree":
            return driver, question
        if driver.respond(action) is None:
            break
        response = driver.call(TOOL_RUN_STEP)
    raise AssertionError(f"the run never asked for the plan approval; last state {response.get('state')}")


def approval_project(parent: Path) -> tuple[Path, HostDriver, dict[str, Any]]:
    """drive_to_approval on a fresh project, driven once per process and copied (Q-13: only the setup is shared, never an assertion)."""

    def build(tmp: Path) -> tuple[None, Any]:
        _, question = drive_to_approval(make_project(str(tmp)))
        return None, question

    template = DrivenProject.get("approval", build)
    project = template.copy_to(parent)
    driver = HostDriver(project, workers=WORKERS, answers=NO_APPROVAL)
    return project, driver, copy.deepcopy(template.payload)


def wave_project(parent: Path, name: str = "wave") -> tuple[Path, HostDriver, dict[str, Any]]:
    """drive_to_wave on a fresh project, driven once per process per ``name`` and copied; a new server runs on the copy."""

    def build(tmp: Path) -> tuple[None, Any]:
        _, action = drive_to_wave(make_project(str(tmp)))
        return None, action

    template = DrivenProject.get(f"wave-{name}", build, fresh_key=name != "wave")
    project = template.copy_to(parent)
    driver = HostDriver(project, workers=IDLE, answers=ANSWERS)
    return project, driver, copy.deepcopy(template.payload)


def preview(project: Path) -> dict[str, Any]:
    return json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def approval_request(driver: HostDriver) -> dict[str, Any]:
    return open_request(driver.project, "approve_tree")


class ForgedApprovalTests(SecurityCase):
    """Nothing but the person's `approve` option approves the plan, and only for the digest it was asked about (P02-12).

    The old attestation forgeries (signatures, claims, trust roots) have no counterpart: there is nothing to sign. What a forger can
    still try is text, a flag, a made-up option, an edited plan or an edited preview file; each is refused with its code and leaves the
    plan unapproved.
    """

    def setUp(self) -> None:
        self.project, self.driver, self.question = approval_project(self.tmp())
        self.before = snapshot(self.project)

    def refused(self, **arguments: Any) -> str:
        request = approval_request(self.driver)
        message = call_error(self.driver, TOOL_ASK_USER, request_id=request["request_id"], **arguments)
        self.assertIn("ERR-INTERACTION-", message, "a refusal names its error code")
        self.assert_unchanged(self.project, self.before, "a forged approval")
        self.assertFalse(preview(self.project).get("approved"), "the plan stayed unapproved")
        return message

    def test_free_text_is_not_an_approval(self) -> None:
        for text in ("yes", "ok", "approve", "approved", "đồng ý"):
            with self.subTest(text=text):
                self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", self.refused(text=text))

    def test_text_cannot_ride_along_with_the_approve_option(self) -> None:
        self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", self.refused(option_id="approve", text="looks fine to me"))

    def test_an_option_the_request_does_not_list_is_not_an_approval(self) -> None:
        for option in ("approve_all", "approved", "yes", "APPROVE"):
            with self.subTest(option=option):
                self.assertIn("ERR-INTERACTION-OPTION-UNKNOWN", self.refused(option_id=option))

    def test_two_options_are_not_an_approval(self) -> None:
        self.assertIn("ERR-INTERACTION-OPTION-UNKNOWN", self.refused(option_ids=["approve", "reject"]))

    def test_flags_alone_are_not_an_approval(self) -> None:
        """`approved`, `human_attested` and `approval_attestation` are not parameters of the tool: they are dropped, and nothing is chosen."""
        request = approval_request(self.driver)
        message = call_error(
            self.driver,
            TOOL_ASK_USER,
            request_id=request["request_id"],
            approved=True,
            human_attested=True,
            approval_attestation={"claims": {"actor": OWNER}, "host_signature": "x"},
        )
        self.assertIn("ERR-INTERACTION-OPTION-UNKNOWN", message)
        self.assert_unchanged(self.project, self.before, "flags without a choice")

    def test_an_answer_for_a_request_that_was_never_raised_is_refused(self) -> None:
        message = call_error(self.driver, TOOL_ASK_USER, request_id="req-forged-1", option_id="approve")
        self.assertIn("ERR-INTERACTION-UNKNOWN", message)
        self.assert_unchanged(self.project, self.before, "an unknown request")

    def test_defer_and_reject_do_not_approve(self) -> None:
        request = approval_request(self.driver)
        deferred = self.driver.call(TOOL_ASK_USER, request_id=request["request_id"], option_id="defer")
        self.assertEqual((deferred["status"], deferred["state"]), ("DEFERRED", "STAGE2_AWAITING_TREE_APPROVAL"))
        self.assert_unchanged(self.project, self.before, "a deferred approval")
        rejected = self.driver.call(TOOL_ASK_USER, request_id=request["request_id"], option_id="reject", text="not yet")
        self.assertEqual((rejected["status"], rejected["state"]), ("PLAN_REJECTED", "STAGE2_TREE_PROPOSED"))
        self.assertFalse(preview(self.project).get("approved"))

    def test_a_preview_edited_by_hand_to_approved_does_not_move_the_run(self) -> None:
        forged = preview(self.project)
        forged.update(
            approved=True,
            approval_method="interaction_answer",
            approval_request_id=approval_request(self.driver)["request_id"],
            approval_answer={"request_id": "x", "option_ids": ["approve"], "assurance": "model_relayed", "harness": "h"},
        )
        (self.project / ".aaf" / "tree-preview.json").write_text(json.dumps(forged), encoding="utf-8")
        stepped = self.driver.call(TOOL_RUN_STEP)
        self.assertEqual(stepped["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(stepped["action"]["action"], "ASK_USER")

    def test_a_plan_edited_after_the_request_was_raised_cannot_be_approved(self) -> None:
        edited = preview(self.project)
        edited["nodes"].append({**edited["nodes"][0], "path": "architecture/injected.md"})
        (self.project / ".aaf" / "tree-preview.json").write_text(json.dumps(edited), encoding="utf-8")
        before = snapshot(self.project)
        message = call_error(self.driver, TOOL_ASK_USER, request_id=approval_request(self.driver)["request_id"], option_id="approve")
        self.assertIn("ERR-TREE-", message)
        self.assert_unchanged(self.project, before, "an approval of an edited plan")
        self.assertFalse((self.project / "architecture" / "injected.md").exists())

    def test_positive_control_the_approve_option_is_accepted(self) -> None:
        result = self.driver.call(TOOL_ASK_USER, **answer_arguments(approval_request(self.driver), "approve"))
        self.assertTrue(result["approval_verified"])
        self.assertEqual(result["answer"]["assurance"], "model_relayed")
        self.assertTrue(preview(self.project)["approved"])


class ForgedReceiptAndStaleRevisionTests(SecurityCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.driver, cls.project = finalized_project()
        cls.other_driver, cls.other = finalized_project()

    def service(self, project: Path | None = None) -> Stage4VerificationService:
        return Stage4VerificationService(
            project or self.project,
            key_provider=self.driver.server.key_provider,
        )

    def receipt(self, project: Path) -> Path:
        return project / ".aaf" / "completion-receipt.json"

    def test_positive_control_the_untouched_run_verifies(self) -> None:
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")

    def test_receipt_of_another_run_swapped_in_is_refused(self) -> None:
        original = self.receipt(self.project).read_bytes()
        try:
            self.receipt(self.project).write_bytes(self.receipt(self.other).read_bytes())
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")
        finally:
            self.receipt(self.project).write_bytes(original)
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")

    def test_every_field_of_the_receipt_is_covered_by_the_signature(self) -> None:
        path = self.receipt(self.project)
        original = json.loads(path.read_text(encoding="utf-8"))
        try:
            for field, value in original.items():
                if field in {"hmac_signature"}:
                    continue
                forged = copy.deepcopy(original)
                forged[field] = (
                    "x-forged" if not isinstance(value, (int, float)) or isinstance(value, bool) else value + 1
                )
                path.write_text(json.dumps(forged), encoding="utf-8")
                with self.subTest(field):
                    self.assertNotEqual(
                        self.service().verify_completion_receipt()["status"],
                        "VERIFIED",
                        f"an edited {field!r} still verifies",
                    )
        finally:
            path.write_text(json.dumps(original), encoding="utf-8")

    def test_deleted_receipt_is_not_a_verified_run(self) -> None:
        path = self.receipt(self.project)
        original = path.read_bytes()
        try:
            path.unlink()
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")
        finally:
            path.write_bytes(original)

    def test_page_edited_added_or_removed_after_finalize_makes_the_receipt_stale(self) -> None:
        pages = sorted((self.project / "architecture").rglob("*.md"))
        first = pages[0]
        original = first.read_bytes()
        extra = self.project / "architecture" / "added-after-finalize.md"
        try:
            first.write_bytes(original + b"\nedited later\n")
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED", "edited page")
            first.write_bytes(original)
            extra.write_text("# added\n", encoding="utf-8")
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED", "added page")
            extra.unlink()
            first.unlink()
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED", "removed page")
        finally:
            extra.unlink(missing_ok=True)
            first.write_bytes(original)
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")

    def test_verification_of_a_tampered_run_changes_nothing_on_disk(self) -> None:
        first = sorted((self.project / "architecture").rglob("*.md"))[0]
        original = first.read_bytes()
        try:
            first.write_bytes(original + b"x")
            before = snapshot(self.project)
            self.service().verify_completion_receipt()
            self.assert_unchanged(self.project, before, "a verification")
        finally:
            first.write_bytes(original)


class LeaseAbuseTests(SecurityCase):
    def setUp(self) -> None:
        self.project, self.driver, self.action = wave_project(self.tmp())
        self.job = self.action["job_id"]
        self.page = self.action["details"]["input"]["pages"][0]
        self.before = snapshot(self.project)

    def refuse(self, expected: str, lease: dict[str, Any], pages: dict[str, str], **kw: Any) -> None:
        with self.assertRaises(ToolError) as ctx:
            send(self.driver, self.job, lease, pages, **kw)
        self.assertIn(expected, ctx.exception.message)
        self.assert_unchanged(self.project, self.before, "a refused completion", ignore=LEASES)

    def test_expired_lease_is_refused(self) -> None:
        self.refuse(
            "ERR-LEASE-EXPIRED",
            lease_for(self.driver, self.job, "architecture/**", AGENT, duration_seconds=-5),
            {self.page: "# late\n"},
        )

    def test_revoked_lease_is_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", AGENT)
        self.driver.server.lease_manager.revoke(self.job)
        self.refuse("ERR-LEASE-", lease, {self.page: "# revoked\n"})

    def test_superseded_lease_is_refused_once_a_newer_lease_was_minted_for_the_job(self) -> None:
        old = lease_for(self.driver, self.job, "architecture/**", AGENT)
        time.sleep(0.1)  # two leases minted inside one clock tick are the same ticket
        lease_for(self.driver, self.job, "architecture/**", AGENT)
        self.before = snapshot(self.project)
        self.refuse("ERR-LEASE-", old, {self.page: "# superseded\n"})

    def test_lease_with_a_widened_scope_a_forged_signature_or_another_agent_is_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/00-plan/**", AGENT)
        widened = {**lease, "write_scopes": ["**"]}
        self.refuse("ERR-", widened, {"src/backdoor.py": "evil"})
        self.refuse("ERR-", {**lease, "signature": "0" * len(lease["signature"])}, {self.page: "# forged\n"})
        self.refuse("ERR-", lease, {self.page: "# other agent\n"}, agent_id="intruder")

    def test_unsafe_job_ids_are_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", AGENT)
        for job in ("../../escape", "wave:a\x00b", "..", "a/../../b"):
            with self.subTest(job=job), self.assertRaises(ToolError):
                send(self.driver, job, lease, {self.page: "# x\n"})
        self.assert_unchanged(self.project, self.before, "an unsafe job id", ignore=LEASES)


class WorkspaceIsolationTests(SecurityCase):
    def setUp(self) -> None:
        base = self.tmp()
        self.a, self.driver_a, self.action_a = wave_project(base / "a")
        self.b, self.driver_b, self.action_b = wave_project(
            base / "b", "b"
        )  # a second server process has its own run key
        self.job = self.action_a["job_id"]
        self.page = self.action_a["details"]["input"]["pages"][0]
        (self.b / "architecture").mkdir(exist_ok=True)
        (self.b / "architecture" / "b-private.md").write_text("# B private\n", encoding="utf-8")
        self.before_a, self.before_b = snapshot(self.a), snapshot(self.b)

    def assert_both_unchanged(self, what: str) -> None:
        self.assert_unchanged(self.a, self.before_a, what, ignore=LEASES)
        self.assert_unchanged(self.b, self.before_b, what, ignore=LEASES)

    def test_pages_cannot_reach_the_other_workspace_by_relative_or_absolute_path(self) -> None:
        lease = lease_for(self.driver_a, self.job, "architecture/**", AGENT)
        targets = (
            f"../b/architecture/{self.page.split('/')[-1]}",
            str(self.b / "architecture" / "pwned.md"),
            "architecture/../../b/architecture/pwned.md",
        )
        for target in targets:
            with self.subTest(target), self.assertRaises(ToolError) as ctx:
                send(self.driver_a, self.job, lease, {target: "# pwned\n"})
            self.assertIn("ERR-", ctx.exception.message)
        self.assert_both_unchanged("a path escape")

    def test_a_junction_or_symlink_inside_the_workspace_cannot_carry_a_write_into_the_other_workspace(self) -> None:
        self.make_link(self.a / "architecture" / "linked-b", self.b / "architecture")
        before_a, before_b = snapshot(self.a), snapshot(self.b)
        lease = lease_for(self.driver_a, self.job, "architecture/**", AGENT)
        with self.assertRaises(ToolError):
            send(self.driver_a, self.job, lease, {"architecture/linked-b/pwned.md": "# pwned\n"})
        self.assert_unchanged(self.b, before_b, "a write through a link", ignore=LEASES)
        self.assert_unchanged(self.a, before_a, "a write through a link", ignore=LEASES)

    def test_lease_minted_by_another_workspace_server_is_refused(self) -> None:
        foreign = lease_for(self.driver_b, self.action_b["job_id"], "architecture/**", AGENT)
        with self.assertRaises(ToolError) as ctx:
            send(self.driver_a, self.action_b["job_id"], foreign, {self.page: "# foreign lease\n"})
        self.assertIn("ERR-", ctx.exception.message)
        self.assert_both_unchanged("a foreign lease")

    def test_lease_of_another_workspace_is_refused_even_when_both_servers_share_a_process_key(self) -> None:
        """Both servers live in one process (a console plus an MCP server, or a test host): the lease must still be bound to its workspace."""
        driver_c = HostDriver(
            self.b, workers=WORKERS, answers=ANSWERS, server=ArchitectMcpServer(self.b)
        )
        shared = lease_for(self.driver_a, self.action_b["job_id"], "architecture/**", AGENT)
        self.before_b = snapshot(self.b)
        try:
            result = send(
                driver_c,
                self.action_b["job_id"],
                shared,
                {"architecture/b-private.md": "# overwritten from workspace A\n"},
            )
        except ToolError:
            result = None
        self.assertIsNone(result, "a lease minted for workspace A was accepted by the server of workspace B")
        self.assert_unchanged(self.b, self.before_b, "a lease of another workspace", ignore=LEASES)

    def test_job_id_of_the_other_workspace_cannot_be_completed_with_this_workspace_lease(self) -> None:
        lease = lease_for(self.driver_a, self.job, "architecture/**", AGENT)
        with self.assertRaises(ToolError):
            send(self.driver_a, self.action_b["job_id"] + "-other", lease, {self.page: "# x\n"})
        self.assert_both_unchanged("another workspace's job id")


class SecretsAndMalformedInputTests(SecurityCase):
    def setUp(self) -> None:
        self.project, self.driver, self.action = wave_project(self.tmp())
        self.job = self.action["job_id"]
        self.page = self.action["details"]["input"]["pages"][0]
        self.before = snapshot(self.project)

    def test_secret_scanner_blocks_a_credential_written_into_a_page(self) -> None:
        for label, text in (
            ("api key assignment", 'api_key = "' + "A1b2C3d4" * 5 + '"'),
            ("private key", "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEow\n-----END RSA " + "PRIVATE KEY-----"),
            ("judge key", "JEV_API_KEY=" + "x" * 30),
        ):
            with self.subTest(label):
                lease = lease_for(self.driver, self.job, "architecture/**", AGENT)
                try:
                    send(self.driver, self.job, lease, {self.page: "# page\n\n" + text + "\n"})
                except ToolError as refused:
                    self.assertIn("ERR-", refused.message)
                else:
                    self.fail(f"a page containing a {label} was committed: {self.page}")
                self.assert_unchanged(self.project, self.before, "a page with a credential", ignore=LEASES)

    def test_malformed_tool_arguments_are_refused_and_change_nothing(self) -> None:
        server = self.driver.server
        bad_calls: list[Any] = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": TOOL_JOB_COMPLETE, "arguments": "not-a-dict"},
            },
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": TOOL_JOB_COMPLETE, "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": TOOL_JOB_COMPLETE, "arguments": {"job_id": 5, "pages": [1, 2], "lease_token": "x"}},
            },
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "nope"},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": None},
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": TOOL_JOB_COMPLETE,
                    "arguments": {
                        "job_id": self.job,
                        "agent_id": AGENT,
                        "pages": {self.page: "x"},
                        "lease_token": {"run_id": 1, "signature": None},
                    },
                },
            },
        ]
        for message in bad_calls:
            with self.subTest(message=str(message)[:90]):
                response = server.handle_message(message)
                text = json.dumps(response, default=str)
                result = (response or {}).get("result", {})
                self.assertTrue(
                    response is None
                    or "error" in response
                    or result.get("isError")
                    or "ERROR" in text
                    or "ERR-" in text,
                    text[:200],
                )
        self.assert_unchanged(self.project, self.before, "a malformed call", ignore=LEASES)

    def test_oversized_page_is_refused_and_not_written(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", AGENT)
        huge = "# big\n" + ("lorem ipsum " * 400_000)  # about 4.8 MB, far above http_limits.max_request_body_bytes
        try:
            send(self.driver, self.job, lease, {self.page: huge})
        except ToolError as refused:
            self.assertIn("ERR-", refused.message)
        else:
            self.fail("a 4.8 MB page was committed; no request-size limit applies at the job_complete boundary")
        self.assert_unchanged(self.project, self.before, "an oversized page", ignore=LEASES)


if __name__ == "__main__":
    unittest.main()
