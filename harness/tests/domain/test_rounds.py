"""The rounds table: one flat row per run, what it ran with beside what came of it."""
import unittest

from openfactory.domain.rounds import COLUMNS, round_row, rounds_table

ENV = {"harness_version": "m.v2", "lab_commit": "983ed188fefaf49329b0c5754098cad49562e95f",
       "plan": "/lab/tickets/T-1/plans/s29.json",
       "pod_env": {"LAB_SERVER": "an-engine", "LAB_HARNESS": "an-agent"},
       "settings": {"judges": 1, "reviewers_each": 1, "review_split": "per-part", "max_retries": 1}}
SCORE = {"verdict": "pass", "suite_ok": True, "verifier_usd": 0.85, "verifier_s": 166.5,
         "holdouts": {"count": 4, "passed": 4}}
SPANS = [{"name": "round", "started_at": "2026-11-27T19:43:02+00:00", "duration_ms": 2844800, "attributes": {}},
         {"name": "session", "attributes": {"session": "a"}},
         {"name": "agent.step", "attributes": {"input_tokens": 100, "output_tokens": 10}},
         {"name": "agent.step", "attributes": {"input_tokens": 300, "output_tokens": 30}}]


def row(**records):
    return round_row("T-1", records.pop("run", "D-5"), "/runs/T-1/D-5", records)


class ARoundOfThisHarness(unittest.TestCase):
    def setUp(self):
        self.row = row(env=ENV, version={"model": "an/open-model"}, plan={"shards": [1]}, scores=[SCORE],
                       ready={"ready_for_merge": True, "ci": {"green": True}}, spans=SPANS,
                       measures={"trace_id": "abc"})

    def test_every_column_is_there_and_no_other(self):
        self.assertEqual(list(self.row), list(COLUMNS))

    def test_what_it_ran_with(self):
        ran_with = ("version", "model", "engine", "agent_program", "planner", "plan", "judge", "judges")
        self.assertEqual([self.row[c] for c in ran_with],
                         ["m.v2", "an/open-model", "an-engine", "an-agent", "claude", "s29", "claude", 1])

    def test_what_came_of_it(self):
        came = ("kind", "result", "verdicts", "revisions", "holdouts_passed", "holdouts_total", "ci_green",
                "round_s", "judge_s", "judge_usd", "lab_commit", "trace_id")
        self.assertEqual([self.row[c] for c in came],
                         ["round", "PASS", "pass", 1, 4, 4, True, 2844.8, 166.5, 0.85, "983ed188fefa", "abc"])

    def test_the_builders_work_is_counted_from_its_steps(self):
        work = ("sessions", "builder_steps", "builder_tokens_in", "builder_tokens_out", "peak_context")
        self.assertEqual([self.row[c] for c in work], [1, 2, 400, 40, 300])


class WhoPlannedAndWhoJudged(unittest.TestCase):
    def test_a_plan_that_says_who_made_it_is_believed(self):
        made = row(plan={"shards": [1], "planned_by": {"planner": "open-weight", "model": "m"}})
        self.assertEqual((made["planner"], made["planner_model"]), ("open-weight", "m"))

    def test_a_run_with_no_plan_had_no_planner_and_one_nobody_judged_had_no_judge(self):
        bare = row(run="X-c03")
        self.assertEqual((bare["kind"], bare["planner"], bare["judge"], bare["revisions"]), ("reviewers only", None, None, 0))

    def test_a_judge_on_the_pod_is_named_by_its_verdict_and_a_panel_is_counted(self):
        judged = row(run="K-p", scores=[{"verdict": "fix", "judge": "open-weight", "judge_model": "m", "verifier_usd": 0,
                                         "panel": [{}, {}, {}], "panel_passes": 1}])
        self.assertEqual([judged[c] for c in ("kind", "judge", "judge_model", "judges", "panel_passes", "judge_usd")],
                         ["control", "open-weight", "m", 3, 1, 0])

    def test_a_retry_shows_both_verdicts_and_sums_both(self):
        twice = row(scores=[{"verdict": "fix", "verifier_usd": 1.0, "verifier_s": 100}, {**SCORE}], ready={"ready_for_merge": False})
        self.assertEqual([twice[c] for c in ("verdicts", "first_verdict", "last_verdict", "result", "judge_usd", "judge_s")],
                         ["fix→pass", "fix", "pass", "FAIL", 1.85, 266.5])


class ARoundOfTheOldHarness(unittest.TestCase):
    def test_what_it_wrote_is_read_and_what_it_did_not_is_none(self):
        old = row(env={"env": {"LAB_HARNESS": "an-agent", "LAB_MAX_RETRIES": "1"}, "settings": {"HARNESS": "x"},
                       "plan": "plans/T-1.s29.json"},
                  meta={"start": 1795534992.1, "build_s": 864, "wall_to_green_s": 1362, "sessions": {"a": {}, "b": {}}},
                  plan={"shards": [1]})
        self.assertEqual([old[c] for c in ("version", "model", "agent_program", "plan", "max_retries", "build_s",
                                           "wall_to_green_s", "sessions", "builder_tokens_out", "round_s")],
                         [None, None, "an-agent", "s29", 1, 864, 1362, 2, None, None])
        self.assertTrue(old["started_utc"].startswith("2026-11-2"))

    def test_sessions_that_are_not_the_judges_are_the_builders(self):
        counted = row(measures={"sessions": [
            {"model": "claude-opus-5-5", "num_turns": 9, "tokens": {"output_tokens": 999}, "peak_context_tokens": 9},
            {"model": "open", "num_turns": 5, "tokens": {"input_tokens": 50, "output_tokens": 7}, "peak_context_tokens": 44}]})
        self.assertEqual([counted[c] for c in ("sessions", "builder_steps", "builder_tokens_out", "peak_context")], [1, 5, 7, 44])


class TheServerAndThePrice(unittest.TestCase):
    def test_the_servers_measures_and_the_rounds_own_gpu_cash_are_columns(self):
        samples = [{"t": 0, "tokens_out": 0, "done": 0, "running": 2}, {"t": 100, "tokens_out": 6000, "done": 10, "running": 1}]
        priced = row(spans=SPANS, server_samples=samples, usd_per_hour=2.69)
        self.assertEqual([priced[c] for c in ("server_tokens_per_s", "server_requests", "peak_running", "usd_per_hour", "gpu_usd")],
                         [60.0, 10, 2, 2.69, 2.13])

    def test_a_round_nobody_sampled_or_priced_has_none_and_goodput_is_not_set_here(self):
        bare = row(spans=SPANS)
        self.assertEqual([bare[c] for c in ("server_tokens_per_s", "itl_ms", "usd_per_hour", "gpu_usd", "good", "missed_because")], [None] * 6)


class WhatTheTicketIsUpAgainst(unittest.TestCase):
    REFERENCE = "diff --git a/apps/x/a.py b/apps/x/a.py\n@@ -1 +1,2 @@\n-a\n+b\n+c\ndiff --git a/apps/x/b.py b/apps/x/b.py\n@@ -1 +1 @@\n+d\n"
    MINE = "diff --git a/apps/x/a.py b/apps/x/a.py\n@@ -1 +1,3 @@\n+b\n+c\n+d\n+e\n+f\n+g\n"

    def setUp(self):
        from openfactory.domain.profile import change_profile
        profile = {"reference": change_profile(self.REFERENCE), "text": {"words": 90, "criteria": 5, "holdouts": 2},
                   "history": {"commits": 12, "authors": 2, "fixes": 3, "lines_at_base": 400, "usually_with_missing": ["z.py"]},
                   "plans": {"s29": {"parts": 2, "files": 3, "file_recall": 1.0, "file_precision": 0.667}}}
        self.row = row(env=ENV, ticket_profile=profile, last_diff=self.MINE)

    def test_the_tickets_own_columns_come_from_its_kept_profile(self):
        self.assertEqual([self.row[c] for c in ("ticket_files", "ticket_hunks", "ticket_lines_changed", "ticket_files_band",
                                                "ticket_criteria", "ticket_holdouts", "ticket_hist_commits", "ticket_hist_fixes",
                                                "ticket_usually_with_missing")],
                         [2, 2, 4, "2 files", 5, 2, 12, 3, 1])

    def test_the_plan_the_round_used_is_the_one_whose_foresight_is_shown(self):
        self.assertEqual([self.row[c] for c in ("plan", "plan_parts", "plan_files", "plan_file_recall", "plan_file_precision")],
                         ["s29", 2, 3, 1.0, 0.667])

    def test_the_runs_own_change_is_set_beside_the_reference_change(self):
        self.assertEqual([self.row[c] for c in ("change_files", "change_lines_changed", "change_files_band", "change_file_recall",
                                                "change_lines_ratio")], [1, 6, "1 file", 0.5, 1.5])

    def test_a_run_with_no_profile_and_no_change_has_none_of_it(self):
        bare = row()
        self.assertEqual({bare[c] for c in bare if c.startswith(("ticket_", "change_", "plan_"))}, {None})


class BesideTheClaudeOnlyFactory(unittest.TestCase):
    PROFILE = {"factory": {"merged": True, "verdict": "pass (1st)", "minutes": 10.0, "usd": 2.96}, "text": {"sha": "abc"}}

    def beside(self, ready, **more):
        env = {**ENV, "files": {"tickets/T-1/ticket.md": more.pop("given", "abc")}}
        return row(env=env, scores=[SCORE], ready=ready, spans=SPANS, ticket_profile=self.PROFILE, **more)

    def test_a_pass_where_the_factory_merged_is_the_same_verdict_and_a_fail_is_not(self):
        same, differs = self.beside({"ready_for_merge": True}), self.beside({"ready_for_merge": False})
        self.assertEqual((same["same_verdict"], differs["same_verdict"]), (True, False))
        self.assertEqual([same[c] for c in ("factory_merged", "factory_verdict", "factory_minutes", "factory_usd", "minutes_vs_factory")],
                         [True, "pass (1st)", 10.0, 2.96, 4.74])

    def test_a_round_with_no_outcome_or_a_ticket_with_no_factory_run_is_not_compared(self):
        self.assertIsNone(self.beside(None)["same_verdict"])
        self.assertIsNone(row(scores=[SCORE], ready={"ready_for_merge": True})["same_verdict"])
        self.assertIsNone(self.beside({"ready_for_merge": True}, run="K-x")["same_verdict"], "a control is not a round")

    def test_the_wording_a_round_was_given_is_recorded_and_checked_against_the_tickets_now(self):
        self.assertEqual([self.beside(None)[c] for c in ("spec_sha", "spec_is_current")], ["abc", True])
        self.assertEqual([self.beside(None, given="old")[c] for c in ("spec_sha", "spec_is_current")], ["old", False])
        self.assertEqual([row()[c] for c in ("spec_sha", "spec_is_current")], [None, None])

    def test_why_it_was_not_passed_is_a_column(self):
        failed = row(scores=[{"verdict": "fix", "suite_ok": False}], ready={"ready_for_merge": False})
        self.assertEqual((failed["fail_reasons"], row(scores=[SCORE], ready={"ready_for_merge": True})["fail_reasons"]), ("suite red", None))


class TheTable(unittest.TestCase):
    def test_a_value_that_is_not_recorded_is_a_dash(self):
        table = rounds_table([row(run="X-1")], ("ticket", "run", "version"))
        self.assertEqual(table.splitlines()[-1], "| T-1 | X-1 | — |")


if __name__ == "__main__":
    unittest.main()
