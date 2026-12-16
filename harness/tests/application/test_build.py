"""The build stage, with a made-up pod."""
import unittest

from openfactory.application.build import build, outline_for, outline_of, restart_note
from openfactory.domain.records import Change, Plan, PlanPart, SessionResult, Ticket
from tests.support import P, a_job


class APartStoppedEmptyIsStartedOnce(unittest.TestCase):
    """Decision 25, with a made-up pod: part b is stopped with nothing written, then builds on its second start."""

    def test_the_second_start_is_used_and_carries_the_restart_note(self):
        plan = Plan((PlanPart("a", "one", ("a.py",)), PlanPart("b", "two", ("b.py",))))
        diff = lambda name: f"diff --git a/{name} b/{name}\n"
        answers = {"r-a": SessionResult("r-a", 0, "completed", 60, diff("a.py"), "STATUS: done"),
                   "r-b": SessionResult("r-b", 0, "stopped", 1200, "", "", stopped_reason="no edit in 20 minutes"),
                   "r-b2": SessionResult("r-b2", 0, "completed", 90, diff("b.py"), "STATUS: done")}

        class Pod:
            asked = []

            def run(self, requests):
                self.asked += requests
                return {r.id: answers[r.id] for r in requests}

        class Repo:
            def read_at_base(self, ticket, path):
                return None

            def join(self, ticket, diffs):
                return Change(1, "".join(diffs[p] for p in sorted(diffs))), {p: "applied" for p in diffs}

        pod = Pod()
        built = build(a_job(Ticket("T-1", "repo", "base", "text"), plan, "r", pod, repo=Repo()))
        self.assertEqual([r.id for r in pod.asked], ["r-a", "r-b", "r-b2"])
        self.assertIn("read the code for 20 minutes (no edit in 20 minutes)", pod.asked[2].instructions)
        self.assertEqual(built.sessions["b"].id, "r-b2")
        self.assertEqual(built.first_tries["b"].id, "r-b")
        self.assertEqual(built.change.files, ("a.py", "b.py"))
        self.assertEqual(built.assembly.conflicts, 0)


class WhatABuilderIsGivenToFindItsWay(unittest.TestCase):
    """The outline of long files, and the note a restarted part is given."""

    class Repo:
        def __init__(self, files):
            self.files = files

        def read_at_base(self, ticket, path):
            return self.files.get(path)

    T = Ticket("T-1", "repo", "base", "text")
    LONG = "def run(order, *more, flag=False, **opts):\n    pass\n" + "\n" * 148

    def test_only_python_source_of_a_hundred_and_fifty_lines_or_more_is_mapped(self):
        files = {"app/long.py": self.LONG, "app/short.py": self.LONG[:-1], "app/tests/test_long.py": self.LONG, "app/notes.md": self.LONG, "app/blank.py": "\n" * 200}
        part = PlanPart("a", "one", ("app/long.py", "app/short.py", "app/gone.py"), read_files=("`app/tests/test_long.py` (the tests)", "app/notes.md", "app/blank.py"))
        outline = outline_for(self.T, part, self.Repo(files), P)
        self.assertIn("`app/long.py` (150 lines)\n  1-2 run(order, *more, flag, **opts)", outline)
        for name in ("short.py", "test_long.py", "notes.md", "blank.py", "gone.py"):
            self.assertNotIn(name, outline)
        self.assertEqual(outline_for(self.T, PlanPart("a", "one", ("app/short.py",)), self.Repo(files), P), "", "nothing to map: no outline section at all")

    def test_at_most_four_files_are_mapped(self):
        files = {f"app/f{n}.py": self.LONG for n in range(6)}
        outline = outline_for(self.T, PlanPart("a", "one", tuple(files)), self.Repo(files), P)
        self.assertEqual([f"f{n}.py" in outline for n in range(6)], [True] * 4 + [False] * 2)

    def test_a_map_lists_functions_classes_with_their_methods_and_constants_and_says_when_it_was_cut(self):
        source = "RATE = CAP = 1\nlower = 3\n\nclass Money:\n    x = 1\n\n    def total(self, xs):\n        pass\n\nasync def go():\n    pass\n"
        self.assertEqual(outline_of(source), ["  1 RATE, CAP = ...", "  4-8 class Money", "    7-8 total(self, xs)", "  10-11 go()"])
        seventy = "".join(f"def f{n}():\n    pass\n" for n in range(70))
        self.assertEqual((len(outline_of(seventy)), outline_of(seventy)[-1]), (70, "  139-140 f69()"))
        self.assertEqual(outline_of(seventy + "def one_more():\n    pass\n")[-1], "  ... and 1 more")
        self.assertEqual(outline_of("def broken(:\n"), [])

    def test_a_restarted_part_is_told_how_long_the_first_try_read_to_the_nearest_minute(self):
        first = SessionResult("r-b", 0, "stopped", 90, "", "", stopped_reason="no edit in 20 minutes")
        self.assertIn("read the code for 2 minutes (no edit in 20 minutes)", restart_note(first, P))
