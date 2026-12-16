"""Recording a step, collecting a round and reading a session's status, on a folder made for the test."""
import hashlib
import tarfile
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.evidence_folder import EvidenceFolder
from openfactory.application.evidence import collect_session, record_step, session_status
from tests.support import ROOT, FakePod, HARNESS


class TheEvidence(unittest.TestCase):

    def test_collecting_a_round_keeps_an_archive_and_a_readable_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "runs" / "T-1" / "D-1"
            for name, text in (("out/ready.json", "{}"), ("out/change.diff", "d"), ("out/verifier.jsonl", "v"), ("out/spans.jsonl", "s"), ("out/x.log", "l"),
                               ("parts/a/out/done.json", "{}"), ("parts/a/out/dsh-events.jsonl", "e"), ("parts/a/out/agent.log", "g"),
                               ("parts/a/packet/prompt.md", "p"), ("parts/a/packet/meta.json", "{}"), ("work/repo/big.py", "w")):
                (run / name).parent.mkdir(parents=True, exist_ok=True)
                (run / name).write_text(text)
            store = EvidenceFolder(Path(tmp) / "sf")
            got = collect_session(store, "S99", "T-1", str(run), FakePod(answers=[("pod-info", "no such file")]))
            self.assertEqual(got.pod_bundle, False, "a pod that made no bundle is said so, not papered over")
            self.assertEqual(got.kept, ["T-1-D-1/change.diff", "T-1-D-1/parts/a/done.json", "T-1-D-1/parts/a/dsh-events.jsonl.gz", "T-1-D-1/parts/a/packet-meta.json",
                                        "T-1-D-1/parts/a/prompt.md", "T-1-D-1/ready.json", "T-1-D-1/verifier.jsonl.gz", "run-T-1-D-1.tgz"])
            with tarfile.open(store.records / "S99" / "run-T-1-D-1.tgz") as archive:
                names = archive.getnames()
            self.assertIn("./parts/a/out/agent.log", names)
            self.assertNotIn("./work/repo/big.py", names, "work trees are not archived")
            (run / "out" / "note.md").write_text("HOLDOUT CHECKS (verifier only)")
            self.assertEqual(collect_session(store, "S99", "T-1", str(run), None).holdout_text_in, ["T-1-D-1/note.md"])

    def test_a_status_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = EvidenceFolder(Path(tmp))
            store.stamp("S99", "round_start", "T-1")
            timeline = [{"stage": "round", "phase": "start"}, {"stage": "build", "phase": "end"}, {"stage": "gate", "phase": "end"}]
            read = session_status(store, "S99", "T-1", "t-1-d1", timeline, None)
        self.assertEqual((read["last_stage_finished"], read["stages_finished"], read["sessions"], read["with_setup_min"]), ("gate", ["build", "gate"], None, None))
        self.assertGreaterEqual(read["without_setup_min"], 0)
