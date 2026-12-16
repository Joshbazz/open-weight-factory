"""Tracing inside the core: a failure is recorded, and no tracer means no trace."""
import tempfile
import unittest
from pathlib import Path

from openfactory import bootstrap
from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.application.job import Job, Ports
from openfactory.application.judge import judge
from openfactory.domain.records import Change, CheckResult, Ticket, Verdict
from openfactory.settings import RoundSettings
from tests.support import P, a_job


class ATraceRecordsFailure(unittest.TestCase):
    def test_a_stage_that_raises_is_a_failed_span_and_so_is_everything_above_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            trail = SpanFile(Path(tmp) / "t.jsonl")

            class Broken:
                def judge(self, case):
                    raise RuntimeError("the judge fell over")

            job = Job(Ticket("T-1", "repo", "base", "text"), None, bootstrap.traced(Ports(None, None, Broken(), None, None, None, P), trail), RoundSettings(), "r")
            with self.assertRaisesRegex(RuntimeError, "fell over"), trail.span("round"):
                judge(job, Change(1, "diff"), CheckResult(10, ()), "report")
            rows = {r["name"]: r for r in read_spans(Path(tmp) / "t.jsonl")}
        self.assertEqual({name: r["status"] for name, r in rows.items()}, {"judge.judge": "error", "stage.judge": "error", "round": "error"})
        self.assertEqual(rows["judge.judge"]["status_message"], "RuntimeError: the judge fell over")
        self.assertEqual(trail.open, [])

    def test_with_no_tracer_given_nothing_is_written_and_nothing_breaks(self):
        verdict = judge(a_job(Ticket("T-1", "repo", "base", "text"), None, "r", judge=type("Yes", (), {"judge": lambda self, case: Verdict("pass", True, True)})()),
                        Change(1, "diff"), CheckResult(10, ()), "report")
        self.assertTrue(verdict.passed)
