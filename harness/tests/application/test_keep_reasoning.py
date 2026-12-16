"""LAB_KEEP_REASONING (S48): a stopped part's own reasoning goes into its restart, and the session limits ask the
pod to hand a nudged session its cut thinking back (force_write). Off, nothing changes: the same packet, the same prompt."""
import dataclasses
import unittest

from openfactory.application.build import REASONING_TAIL, build, restart_note
from openfactory.domain.records import Change, Plan, PlanPart, SessionResult, Ticket
from openfactory.settings import RoundSettings
from tests.support import P, a_job

STOPPED = SessionResult("r-b", 0, "stopped", 1200, "", "", stopped_reason="no edit by 1200 s",
                        reasoning="Plan: 1. add team_limits to seat_pool.py. 2. then the alert text.")


class TheRestartNote(unittest.TestCase):
    def test_off_the_note_is_the_same_bytes_as_before(self):
        self.assertEqual(restart_note(STOPPED, P), restart_note(STOPPED, P, keep_reasoning=False))
        self.assertNotIn("team_limits", restart_note(STOPPED, P))

    def test_on_the_note_carries_the_first_try_reasoning(self):
        note = restart_note(STOPPED, P, keep_reasoning=True)
        self.assertTrue(note.startswith(restart_note(STOPPED, P)))
        self.assertIn("<earlier-reasoning>\nPlan: 1. add team_limits to seat_pool.py.", note)

    def test_on_with_no_reasoning_saved_there_is_no_empty_section(self):
        bare = dataclasses.replace(STOPPED, reasoning="  ")
        self.assertEqual(restart_note(bare, P, keep_reasoning=True), restart_note(bare, P))

    def test_only_the_end_of_long_reasoning_is_kept(self):
        long = dataclasses.replace(STOPPED, reasoning="x" * REASONING_TAIL + "THE END")
        note = restart_note(long, P, keep_reasoning=True)
        self.assertIn("THE END", note)
        self.assertLess(note.count("x"), REASONING_TAIL)

    def test_braces_in_the_reasoning_are_kept_as_written(self):
        braces = dataclasses.replace(STOPPED, reasoning="board = {'closed': {}}")
        self.assertIn("board = {'closed': {}}", restart_note(braces, P, keep_reasoning=True))


class TheBuildWithTheSetting(unittest.TestCase):
    def built(self, keep: bool, **settings):
        plan = Plan((PlanPart("b", "two", ("b.py",)),))
        answers = {"r-b": STOPPED, "r-b2": SessionResult("r-b2", 0, "completed", 90, "diff --git a/b.py b/b.py\n")}

        class Pod:
            asked = []

            def run(self, requests):
                self.asked += requests
                return {r.id: answers[r.id] for r in requests}

        class Repo:
            def read_at_base(self, ticket, path):
                return None

            def join(self, ticket, diffs):
                return Change(1, "".join(diffs.values())), {p: "applied" for p in diffs}

        pod = Pod()
        job = a_job(Ticket("T-1", "repo", "base", "text"), plan, "r", pod, repo=Repo())
        build(dataclasses.replace(job, settings=RoundSettings(keep_reasoning=keep, **settings)))
        return pod.asked

    def test_on_every_session_is_forced_to_write_and_the_restart_gets_the_reasoning(self):
        asked = self.built(True)
        self.assertEqual([r.limits.force_write for r in asked], [True, True])
        self.assertIn("add team_limits", asked[1].instructions)

    def test_off_nothing_is_forced_and_the_restart_is_told_only_how_it_ended(self):
        asked = self.built(False)
        self.assertEqual([r.limits.force_write for r in asked], [False, False])
        self.assertNotIn("add team_limits", asked[1].instructions)

    def test_the_setting_is_read_from_the_version_and_is_off_by_default(self):
        self.assertEqual((RoundSettings.from_env({}).keep_reasoning,
                          RoundSettings.from_env({"LAB_KEEP_REASONING": "1"}).keep_reasoning), (False, True))


class TheBuildLimitsFromTheVersion(unittest.TestCase):
    built = TheBuildWithTheSetting.built

    def test_unset_the_build_keeps_its_own_limits(self):
        asked = self.built(False)
        self.assertEqual({(r.limits.nudge_s, r.limits.first_edit_s) for r in asked}, {(600, 1200)})

    def test_set_every_build_session_gets_them(self):
        asked = self.built(False, build_nudge_s=120, build_first_edit_s=480)
        self.assertEqual({(r.limits.nudge_s, r.limits.first_edit_s) for r in asked}, {(120, 480)})

    def test_they_are_read_from_the_version(self):
        s = RoundSettings.from_env({"LAB_BUILD_NUDGE_S": "120", "LAB_BUILD_FIRST_EDIT_S": "480"})
        self.assertEqual((s.build_nudge_s, s.build_first_edit_s), (120, 480))
        self.assertEqual((RoundSettings.from_env({}).build_nudge_s, RoundSettings.from_env({}).build_first_edit_s), (0, 0))
