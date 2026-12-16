"""The evidence folder: a session's clock file."""
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.evidence_folder import EvidenceFolder


class TheClockFile(unittest.TestCase):
    def test_a_stamp_per_event_and_per_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = EvidenceFolder(Path(tmp))
            store.stamp("S99", "setup_start", harness_version="v")
            store.stamp("S99", "round_start", "T-1")
            store.stamp("S99", "round_end", "T-1")
            clock = store.clock("S99")
        self.assertEqual((sorted(clock), sorted(clock["rounds"]["T-1"])), (["harness_version", "rounds", "setup_start"], ["round_end", "round_start"]))
