"""What the judge keeps sending back, told to the planner and the builders, and the judge told to list every defect
(12-01). Each is a version's setting; without it, every prompt is the same bytes as before (the replay tests
compare those with the saved runs)."""
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.judge_claude import ClaudeJudge
from openfactory.adapters.outbound.planner_claude import ClaudePlanner
from openfactory.adapters.outbound.prompt_files import FILES, load_prompts
from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.application.build import part_instructions
from openfactory.bootstrap import judge_notes
from tests.support import HARNESS, P, SAVED, TICKETS, repo_path

PROMPTS = HARNESS / "prompts"


class BuildersAreToldThePitfalls(unittest.TestCase):

    def test_no_pitfalls_file_no_section(self):
        self.assertEqual(load_prompts().pitfalls, "")


    def test_an_empty_file_is_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("pitfalls.section.md", "empty.md", *FILES.values()):
                source = PROMPTS / name
                (Path(tmp) / name).write_text(source.read_text() if source.exists() else "  \n")
            self.assertEqual(load_prompts(Path(tmp), pitfalls="empty.md").pitfalls, "")




class TheJudgeIsToldToListEveryDefect(unittest.TestCase):

    def judge(self, notes=()):
        return ClaudeJudge(repo_path(), Path("/tmp/g"), Path("/tmp/l"), lambda t: {}, TICKETS.path, notes=notes)


    def test_the_setting_is_a_comma_separated_list(self):
        self.assertEqual(judge_notes({}), ())
        self.assertEqual(judge_notes({"LAB_JUDGE_NOTES": "a.md, b.md,"}), ("a.md", "b.md"))


class ThePlannerPutsPitfallsOnTheParts(unittest.TestCase):

    def planner(self, prompt, pitfalls=""):
        return ClaudePlanner(Path("/nowhere"), Path("/tmp/out"), prompt_file=prompt, pitfalls_file=pitfalls)

    def test_p5_is_p3_with_a_place_for_the_pitfalls(self):
        p3, p5 = (PROMPTS / "planner.p3.md").read_text(), (PROMPTS / "planner.p5.md").read_text()
        self.assertNotIn("{pitfalls}", p3)
        self.assertIn("{pitfalls}", p5)
        self.assertTrue(p5.endswith("Your final answer is the structured plan.\n"))


    def test_a_prompt_and_a_pitfalls_file_must_go_together(self):
        with self.assertRaises(ValueError):
            self.planner("planner.p5.md").pitfalls()
        with self.assertRaises(ValueError):
            self.planner("planner.p3.md", "pitfalls.p1.md").pitfalls()
        self.assertEqual(self.planner("planner.p3.md").pitfalls(), "")
