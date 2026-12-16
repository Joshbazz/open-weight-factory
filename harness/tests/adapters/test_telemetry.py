"""What a round leaves for later study: the snapshot of what it ran with."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.telemetry import join_trace, seat_and_revision, snapshot_env
from openfactory.settings import RoundSettings
from tests.support import HARNESS, TICKETS, repo_path




class TheVerifiersSpansJoinTheRoundsTrace(unittest.TestCase):
    def test_a_log_is_named_for_its_judge_and_its_revision(self):
        for step, seat, revision in (("verify#verifier", 1, 1), ("verify#verifier-2", 1, 2), ("verify#verifier-j2", 2, 1),
                                     ("verify#verifier-j3-2", 3, 2), ("", 1, 1)):
            self.assertEqual(seat_and_revision(step), (seat, revision), step)

    def test_each_judge_of_a_panel_has_its_session_under_its_own_span(self):
        """A panel's second log is verifier-j2.jsonl. Joining the trace read "j2" as a revision and failed (found
        on the first three-judge run, 2026-11-27, after the verdicts were in)."""
        span = lambda name, span_id, parent, **attributes: {"name": name, "span_id": span_id, "parent_span_id": parent, "trace_id": "old",
                                                           "started_at": span_id, "attributes": attributes}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            mine = [span("examine", "a", None), span("judge.judge", "b", "a", revision=1),
                    span("judge.seat1.judge", "c", "b", revision=1), span("judge.seat2.judge", "d", "b", revision=1)]
            theirs = [span("factory.run", "r", None), span("verify", "v1", "r", **{"lab.step": "verify#verifier"}),
                      span("verify", "v2", "r", **{"lab.step": "verify#verifier-j2"}), span("verify", "v3", "r", **{"lab.step": "verify#verifier-j3"})]
            (out / "trace.jsonl").write_text("".join(json.dumps({**row, "trace_id": "T"}) + "\n" for row in mine))
            (out / "spans.jsonl").write_text("".join(json.dumps(row) + "\n" for row in theirs))
            self.assertEqual(join_trace(out, "T"), 8)
            rows = {row["span_id"]: row for row in map(json.loads, (out / "spans.jsonl").read_text().splitlines())}
        self.assertEqual({row["trace_id"] for row in rows.values()}, {"T"})
        self.assertEqual((rows["v1"]["parent_span_id"], rows["v2"]["parent_span_id"], rows["r"]["parent_span_id"]), ("c", "d", "a"))
        self.assertEqual(rows["v3"]["parent_span_id"], "b", "a seat with no span of its own goes under the judge")


if __name__ == "__main__":
    unittest.main()
