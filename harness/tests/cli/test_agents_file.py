"""AGENTS.md is what an agent pointed at this repo reads first. What it names must exist: a command that was
renamed or a record that moved would send the agent, and the person behind it, somewhere that is not there."""
import re
import unittest
from pathlib import Path

from openfactory.adapters.inbound import cli

ROOT = Path(__file__).resolve().parents[3]
# In the published tree the file is at the root; where the tree is built from, it waits in public/.
HOME = ROOT if (ROOT / "AGENTS.md").exists() else ROOT / "public"
TEXT = (HOME / "AGENTS.md").read_text()
COMMANDS = set(cli.capabilities(None)[1]["commands"])


class WhatAnAgentIsTold(unittest.TestCase):
    def test_every_command_it_names_is_a_command(self):
        run = set(re.findall(r"python3 -m openfactory ([a-z-]+)", TEXT))
        in_the_cost_table = set(re.findall(r"`([a-z]+(?:-[a-z]+)*)`", TEXT.split("## What costs money")[1]
                                           .split("## Rules")[0])) - {"claude", "runpodctl"}
        self.assertGreaterEqual(len(run | in_the_cost_table), 12)
        self.assertEqual((run | in_the_cost_table) - COMMANDS - {"check.py"}, set())

    def test_every_file_it_points_at_is_there(self):
        named = set(re.findall(r"`((?:tickets|runs|docs|harness|openfactory|tests)/[^`<>* ]+)`", TEXT))
        named |= {name for name in ("README.md", "RUNBOOK.md") if f"`{name}`" in TEXT}
        self.assertGreaterEqual(len(named), 10)
        places = (ROOT, HOME, ROOT / "harness")
        missing = sorted(path for path in named if not any((place / path).exists() for place in places))
        self.assertEqual(missing, [])

    def test_the_record_files_it_names_are_in_both_recorded_rounds(self):
        for folder in ("runs/records/DEMO/DEMO-001-D-1", "runs/records/DEMO2/DEMO-001-D-2"):
            for name in ("score.json", "score-2.json", "verification.md", "verification-2.md", "part-review.json",
                         "change.diff", "change-2.diff", "report.md", "timeline.jsonl"):
                with self.subTest(file=f"{folder}/{name}"):
                    self.assertIn(f"`{name}`", TEXT.replace(f"{folder}/", ""))
                    self.assertTrue((ROOT / folder / name).exists())
            self.assertTrue(list((ROOT / folder / "parts").glob("*/prompt.md")))

    def test_renting_is_never_the_agents_own_call(self):
        rules = TEXT.split("## Rules for spending the person's money")[1]
        self.assertIn("Never run `rent-machine` on your own", rules)
        self.assertIn("--approved-usd-per-hour", rules)
        self.assertIn('"billing": 0', rules)

    def test_claude_code_is_sent_to_the_same_file(self):
        self.assertEqual((HOME / "CLAUDE.md").read_text().strip(), "@AGENTS.md")


if __name__ == "__main__":
    unittest.main()
