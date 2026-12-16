"""Why a change was not passed, read off its verdict and outcome."""
import unittest

from openfactory.domain import failures
from openfactory.domain.failures import why_not_passed

PASS = {"verdict": "pass", "suite_ok": True, "gates_hard": [], "criteria": [["met", "AC1"], ["met", "AC2"]],
        "holdouts": {"count": 2, "passed": 2, "failed": 0},
        "verifier_raw": {"findings": [{"severity": "note", "where": "a.py:3", "detail": "tidy"}]}}
FIX = {"verdict": "fix", "suite_ok": True, "gates_hard": [], "criteria": [["met", "AC1"], ["not_met", "AC2"], ["unproven", "AC3"]],
       "holdouts": {"count": 2, "passed": 1, "failed": 1},
       "verifier_raw": {"findings": [{"severity": "blocker", "where": "apps/x/run.py run() (the loop)", "detail": "d"},
                                     {"severity": "should_fix", "where": "apps/x/run.py:40", "detail": "d"},
                                     {"severity": "should_fix", "where": "apps/x/other.py", "detail": "d"}]}}


class WhyNot(unittest.TestCase):
    def test_a_pass_with_green_ci_has_no_reason_and_its_counts_are_still_kept(self):
        told = why_not_passed([PASS], {"ready_for_merge": True, "ci": {"green": True, "jobs": {"pytest": "success"}}})
        self.assertEqual((told["fail_reasons"], told["criteria_met"], told["findings_note"], told["ci_failed_jobs"]), (None, 2, 1, None))

    def test_every_category_the_records_show_is_named(self):
        told = why_not_passed([FIX], {"ready_for_merge": False, "ci": None})
        self.assertEqual(told["fail_reasons"], "holdout failed, criteria not met, criteria unproven, blocker finding, should-fix finding")
        self.assertEqual([told[k] for k in ("criteria_met", "criteria_not_met", "criteria_unproven", "findings_blocker",
                                            "findings_should_fix", "findings_note", "holdouts_failed")], [1, 1, 1, 1, 2, 0, 1])
        self.assertEqual(told["finding_files"], "apps/x/other.py, apps/x/run.py")

    def test_a_pass_that_ci_refused_is_ci_red_with_the_jobs_that_failed(self):
        told = why_not_passed([PASS], {"ready_for_merge": False, "ci": {"green": False, "jobs": {"pytest": "failure", "lint": "success", "pg": "failure"}}})
        self.assertEqual((told["fail_reasons"], told["ci_failed_jobs"]), ("CI red", "pg, pytest"))

    def test_a_retry_that_ended_not_passed_says_so_and_one_that_ended_passed_does_not(self):
        self.assertIn("retry did not fix", why_not_passed([FIX, FIX], {"ready_for_merge": False})["fail_reasons"])
        self.assertIsNone(why_not_passed([FIX, PASS], {"ready_for_merge": True, "ci": {"green": True}})["fail_reasons"])

    def test_the_suite_a_hard_gate_and_an_incomplete_answer_are_each_their_own_reason(self):
        red = {**PASS, "verdict": "incomplete", "suite_ok": False, "gates_hard": ["secret in the diff"]}
        self.assertEqual(why_not_passed([red], {"ready_for_merge": False})["fail_reasons"], "suite red, hard gate, incomplete")

    def test_a_round_nobody_judged_and_a_run_that_is_not_a_round(self):
        self.assertEqual(why_not_passed([], {"ready_for_merge": False})["fail_reasons"], "no verdict")
        self.assertEqual(set(why_not_passed([], None).values()), {None})

    def test_a_verdict_that_is_not_pass_with_nothing_else_wrong_is_said_to_have_no_recorded_cause(self):
        bare = {"verdict": "fix", "suite_ok": True, "criteria": [["met", "AC1"]]}
        self.assertEqual(why_not_passed([bare], None)["fail_reasons"], "not passed, no cause recorded")

    def test_a_control_that_was_sent_back_has_its_reasons_too(self):
        self.assertIn("blocker finding", why_not_passed([FIX], None)["fail_reasons"])


if __name__ == "__main__":
    unittest.main()


class EveryFindingTheJudgeWrote(unittest.TestCase):
    """judge_findings(): the miner's rows, from a run's verdict records."""

    def score(self, verdict, *findings, holdouts_failed=0):
        return {"verdict": verdict, "holdouts": {"failed": holdouts_failed},
                "verifier_raw": {"findings": [{"severity": s, "where": w, "detail": d} for s, w, d in findings]}}

    def test_one_row_per_finding_with_its_revision(self):
        rows = failures.judge_findings("T-1", "D-2", "round", [
            self.score("fix", ("blocker", "a.conf:3", "unescaped %"), ("note", "b.py", "fine")),
            self.score("fix", ("should_fix", "c.py:9", "reads at stop"))])
        self.assertEqual([(r["revision"], r["severity"], r["where"]) for r in rows],
                         [(1, "blocker", "a.conf:3"), (1, "note", "b.py"), (2, "should_fix", "c.py:9")])
        self.assertEqual({(r["ticket"], r["run"], r["kind"]) for r in rows}, {("T-1", "D-2", "round")})

    def test_a_verdict_that_failed_a_holdout_marks_its_findings(self):
        rows = failures.judge_findings("T-1", "D-1", "round", [
            self.score("fix", ("blocker", "x", "y"), holdouts_failed=1), self.score("pass")])
        self.assertEqual([r["from_holdout"] for r in rows], [True])

    def test_a_run_with_no_verdict_has_no_rows(self):
        self.assertEqual(failures.judge_findings("T-1", "D-1", "round", []), [])
