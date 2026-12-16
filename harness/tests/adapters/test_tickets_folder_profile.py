"""What the tickets folder keeps beside a ticket for its profile."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.tickets_folder import TicketsFolder


class BesideATicket(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        manifest = {"_note": "x", "T-1": {"base": "b", "repo": "repo", "pr_head": "h", "holdout": [1, 2], "factory_run": "run-1"},
                    "T-2": {"base": "b", "repo": "repo", "pr_head": "h"},
                    "T-3": {"base": "b", "holdout": "tickets/T-3.holdouts.verifier-only.md (8 checks; verifier only, never in a packet)"}}
        (self.path / "manifest.json").write_text(json.dumps(manifest))
        for ticket in ("T-1", "T-2", "T-3"):
            (self.path / ticket / "plans").mkdir(parents=True)
        (self.path / "_shared").mkdir()
        (self.path / "T-1" / "plans" / "p1.json").write_text(json.dumps({"shards": [{"id": "a"}]}))
        (self.path / "T-1" / "factory-baseline.json").write_text(json.dumps({"outcome": "verified", "wall_s": 1660.5, "run_cost_total_usd": 4.93}))
        (self.path / "_shared" / "factory-baseline.json").write_text(json.dumps({"T-2": {"wall_min": 10.6, "builder_usd": 2.1, "verifier_usd": 0.86, "verdict": "pass (1st)"}}))
        (self.path / "_shared" / "critical-paths.json").write_text(json.dumps({"_note": "n", "repo": [{"pattern": ".github/*", "why": "w"}]}))
        self.tickets = TicketsFolder(self.path)

    def test_the_factorys_own_run_is_read_from_either_of_its_two_shapes(self):
        self.assertEqual(self.tickets.factory_run("T-1"), {"merged": True, "run": "run-1", "verdict": "verified", "minutes": 27.7, "usd": 4.93})
        self.assertEqual(self.tickets.factory_run("T-2"), {"merged": True, "run": None, "verdict": "pass (1st)", "minutes": 10.6, "usd": 2.96})
        self.assertEqual(self.tickets.factory_run("T-3"), {"merged": False, "run": None, "verdict": None, "minutes": None, "usd": None})

    def test_plans_holdouts_and_critical_paths(self):
        self.assertEqual((self.tickets.plans("T-1"), self.tickets.plans("T-2")), ({"p1": {"shards": [{"id": "a"}]}}, {}))
        self.assertEqual((self.tickets.holdouts("T-1"), self.tickets.holdouts("T-2")), (2, 0))
        self.assertEqual(self.tickets.holdouts("T-3"), 8, "a sentence naming the file is read for its count, not its length")
        self.assertEqual((self.tickets.critical("repo"), self.tickets.critical("another")), ((".github/*",), ()))

    def test_a_profile_is_kept_beside_the_ticket_and_read_back(self):
        self.assertIsNone(self.tickets.profile("T-1"))
        kept = self.tickets.save_profile("T-1", {"ticket": "T-1"})
        self.assertEqual((Path(kept), self.tickets.profile("T-1")), (self.path / "T-1" / "profile.json", {"ticket": "T-1"}))


if __name__ == "__main__":
    unittest.main()
