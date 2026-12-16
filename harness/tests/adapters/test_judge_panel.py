"""Several judges behind the one Judge port."""
import tempfile
import unittest
from pathlib import Path

from openfactory import bootstrap
from openfactory.adapters.outbound.judge_claude import ClaudeJudge
from openfactory.adapters.outbound.judge_panel import JudgePanel
from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.domain.records import Change, CheckResult, JudgeCase, Ticket, Verdict

CASE = JudgeCase(Ticket("T-1", "repo", "base", "text"), Change(1, "diff"), CheckResult(10, ()), "report")


class Says:
    def __init__(self, answer):
        self.answer, self.cases = answer, []

    def judge(self, case):
        self.cases.append(case)
        return Verdict(self.answer, True, True, usd=1.0)


class APanel(unittest.TestCase):
    def test_every_judge_is_asked_once_about_the_same_case_and_most_decide(self):
        judges = [Says("pass"), Says("fix"), Says("pass")]
        verdict = JudgePanel(judges).judge(CASE)
        self.assertEqual((verdict.passed, verdict.usd, [seat["answer"] for seat in verdict.measures["panel"]]), (True, 3.0, ["pass", "fix", "pass"]))
        self.assertEqual([judge.cases for judge in judges], [[CASE]] * 3)

    def test_a_panel_of_none_is_refused(self):
        with self.assertRaises(ValueError):
            JudgePanel([])


class HowARoundsJudgesAreWired(unittest.TestCase):
    def wire(self, how_many):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        places = bootstrap.Places(runs=folder / "runs", repo=folder / "repo")
        store = bootstrap.RunFolder(folder / "run")
        checker = type("Checker", (), {"base_suite": None})()
        self.trail = SpanFile(folder / "trace.jsonl")
        return bootstrap.judges(places, store, checker, self.trail, how_many)

    def test_one_judge_is_the_verifier_itself_with_the_log_names_it_always_had(self):
        judge = self.wire(1)
        self.assertIsInstance(judge, ClaudeJudge)
        self.assertEqual(judge.seat, "")

    def test_three_judges_are_a_panel_and_each_seat_after_the_first_names_its_own_logs(self):
        panel = self.wire(3)
        self.assertIsInstance(panel, JudgePanel)
        self.assertEqual([seat.seat for seat in panel.judges], ["", "-j2", "-j3"])

    def test_each_seat_of_a_panel_is_its_own_span(self):
        panel = self.wire(2)
        for seat in panel.judges:
            seat._inner.judge = lambda case: Verdict("pass", True, True)
        self.assertTrue(panel.judge(CASE).passed)
        self.assertEqual([span["name"] for span in read_spans(self.trail.path)], ["judge.seat1.judge", "judge.seat2.judge"])

    def test_no_judges_is_refused(self):
        with self.assertRaisesRegex(ValueError, "at least one judge"):
            self.wire(0)


if __name__ == "__main__":
    unittest.main()
