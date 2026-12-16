"""Saved runs load into records, and the outcome rule gives the outcome each run recorded."""
import json
import unittest

from openfactory.adapters.outbound.run_folder import RunFolder, ready_json
from openfactory.domain.rules import decide
from openfactory.domain.summary import summary_row, summary_table
from tests.support import OLD_LABELS, RUNS, SAVED


class EverySavedRun(unittest.TestCase):
    def test_the_rule_gives_the_outcome_the_old_code_wrote(self):
        """Load each run into records, apply decide(), and compare with the run's own ready.json, key for key."""
        for run in SAVED:
            with self.subTest(run=f"{run.parent.name}/{run.name}"):
                store = RunFolder(run)
                env = json.loads((store.out / "env.json").read_text())["env"]
                outcome = decide(store.attempts(), store.ci(), ci_required=env.get("LAB_CI") == "1")
                saved = json.loads((store.out / "ready.json").read_text())
                saved["post"] = OLD_LABELS.get(saved["post"], saved["post"])
                self.assertEqual(ready_json(outcome), saved)

    def test_every_record_loads(self):
        for run in SAVED:
            with self.subTest(run=f"{run.parent.name}/{run.name}"):
                store = RunFolder(run)
                attempts = store.attempts()
                self.assertGreaterEqual(len(attempts), 1)
                self.assertEqual([a.change.revision for a in attempts], list(range(1, len(attempts) + 1)))
                self.assertTrue(all(a.change.files for a in attempts))
                self.assertIsNotNone(attempts[0].check)
                self.assertIsNotNone(attempts[0].verdict)
                self.assertGreaterEqual(len(store.plan().parts), 1)
                self.assertTrue(set(p.id for p in store.plan().parts) <= set(store.sessions()))
                self.assertEqual(store.outcome().passed, json.loads((store.out / "ready.json").read_text())["ready_for_merge"])




