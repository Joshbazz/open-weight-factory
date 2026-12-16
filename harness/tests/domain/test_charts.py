"""What the charts page draws, worked out from the rounds table and a round's trace."""
import unittest

from openfactory.domain.goodput import Objectives, marked
from openfactory.domain.charts import NO_OUTCOME, chart_data, round_in_time, same_change_judged


def row(ticket="T-1", run="D-1", kind="round", result=None, **more):
    base = {"ticket": ticket, "run": run, "kind": kind, "result": result, "folder": f"/runs/{ticket}/{run}",
            "started_utc": None, "round_s": None, "verdicts": None, "version": None, "judge": "claude",
            "seat_verdicts": None, "changes": None, "revisions": 1, "judge_usd": 0, "gpu_usd": None}
    return marked({**base, **more}, Objectives())


class RoundsByTicket(unittest.TestCase):
    def test_a_round_with_no_outcome_is_shown_as_that_and_counted_as_neither(self):
        rows = [row(result="PASS"), row(run="D-2", result="FAIL"), row(run="D-3"), row("T-2", result="PASS"),
                row(run="K-x", kind="control")]
        drawn = chart_data(rows, {})
        self.assertEqual(drawn["outcomes_by_ticket"], [{"ticket": "T-1", "PASS": 1, "FAIL": 1, NO_OUTCOME: 1},
                                                       {"ticket": "T-2", "PASS": 1, "FAIL": 0, NO_OUTCOME: 0}])
        counted = drawn["counts"]
        self.assertEqual((counted["runs"], counted["rounds"], counted["rounds_with_an_outcome"], counted["rounds_passed"],
                          counted["controls"]), (5, 4, 3, 2, 1))

    def test_goodput_leads_and_the_servers_steps_ride_with_the_round_they_belong_to(self):
        rows = [row(result="PASS", round_s=1800), row(run="D-2", result="FAIL", round_s=600), row(run="D-3")]
        spans = OneRoundAlongItsClock.SPANS
        drawn = chart_data(rows, {"/runs/T-1/D-1": spans}, serving={"/runs/T-1/D-1": [{"at": 30.0, "tokens_per_s": 50.0}], "/runs/x": [1]})
        self.assertEqual((drawn["goodput"]["good"], drawn["goodput"]["rounds"], drawn["goodput"]["goodput"]), (1, 2, 0.5))
        self.assertEqual([(line["ticket"], line["goodput"]) for line in drawn["goodput_by_ticket"]], [("T-1", 0.5)])
        self.assertEqual(drawn["round_in_time"]["/runs/T-1/D-1"]["serving"], [{"at": 30.0, "tokens_per_s": 50.0}])

    def test_goodput_is_cut_by_what_the_ticket_is_up_against_and_each_ticket_has_a_line(self):
        small = {"ticket_files": 1, "ticket_files_band": "1 file", "ticket_lines_band": "up to 10 lines", "ticket_composite": 3.0}
        big = {"ticket_files": 8, "ticket_files_band": "7 files or more", "ticket_lines_band": "over 100 lines", "ticket_composite": 90.0}
        rows = [row(result="PASS", round_s=600, **small), row(run="D-2", result="PASS", round_s=600, **small),
                row("T-2", result="FAIL", round_s=600, **big), row("T-2", run="D-2", result="PASS", round_s=600, **big),
                row("T-3", result="PASS", round_s=600)]                        # no profile: in no band and no line
        drawn = chart_data(rows, {})
        self.assertEqual([(line["ticket_files_band"], line["good"], line["rounds"]) for line in drawn["goodput_by_files_band"]],
                         [("1 file", 2, 2), ("7 files or more", 1, 2), (None, 1, 1)])
        self.assertEqual([(line["ticket"], line["ticket_composite"], line["goodput"]) for line in drawn["tickets"]],
                         [("T-2", 90.0, 0.5), ("T-1", 3.0, 1.0)])

    def test_only_rounds_that_say_when_and_how_long_are_points_in_time(self):
        rows = [row(started_utc="2026-11-27T10:00:00+00:00", round_s=1800, result="PASS"),
                row(run="D-0", started_utc="2026-11-20T10:00:00+00:00", round_s=600), row(run="D-9")]
        points = chart_data(rows, {})["rounds_in_time"]
        self.assertEqual([(p["run"], p["minutes"], p["result"]) for p in points], [("D-0", 10.0, NO_OUTCOME), ("D-1", 30.0, "PASS")])


class TheSameChangeJudgedAgain(unittest.TestCase):
    def test_every_seat_of_every_run_on_one_change_is_counted_by_judge(self):
        rows = [row(changes="aaa→bbb", seat_verdicts="fix→pass"),
                row(run="K-p", kind="control", changes="aaa", seat_verdicts="fix|fix|pass"),
                row(run="K-o", kind="control", changes="aaa", seat_verdicts="pass", judge="open-weight")]
        (entry,) = same_change_judged(rows)                    # bbb was judged once: it is not a line
        self.assertEqual((entry["change"], entry["runs"], entry["verdicts"], entry["all_agree"]),
                         ("aaa", ["D-1", "K-p", "K-o"], 5, False))
        self.assertEqual(entry["by_judge"], {"claude": {"fix": 3, "pass": 1}, "open-weight": {"pass": 1}})

    def test_an_empty_change_is_no_change_to_compare(self):
        rows = [row(changes="empty", seat_verdicts="fix"), row(run="D-2", changes="empty", seat_verdicts="fix")]
        self.assertEqual(same_change_judged(rows), [])


class OneRoundAlongItsClock(unittest.TestCase):
    SPANS = [{"name": "round", "started_at": "2026-11-27T10:00:00+00:00", "ended_at": "2026-11-27T10:10:00+00:00", "duration_ms": 600000},
             {"name": "stage.build", "started_at": "2026-11-27T10:00:00+00:00", "ended_at": "2026-11-27T10:05:00+00:00"},
             {"name": "stage.fix", "started_at": "2026-11-27T10:05:00+00:00", "ended_at": "2026-11-27T10:10:00+00:00"},
             {"name": "stage.make_green", "started_at": "2026-11-27T10:07:00+00:00", "ended_at": "2026-11-27T10:10:00+00:00"},
             {"name": "stage.check_only", "started_at": "2026-11-27T10:07:00+00:00", "ended_at": "2026-11-27T10:10:00+00:00"},
             {"name": "agent.step", "ended_at": "2026-11-27T10:02:00+00:00", "attributes": {"output_tokens": 30}},
             {"name": "agent.step", "ended_at": "2026-11-27T10:01:00+00:00", "attributes": {"output_tokens": 10}}]

    def test_stages_are_seconds_from_the_start_and_one_inside_another_is_a_lane_below(self):
        drawn = round_in_time(self.SPANS)
        self.assertEqual([(s["name"], s["from"], s["to"], s["lane"]) for s in drawn["stages"]],
                         [("build", 0.0, 300.0, 0), ("fix", 300.0, 600.0, 0), ("make_green", 420.0, 600.0, 1),
                          ("check_only", 420.0, 600.0, 2)])

    def test_the_builders_tokens_add_up_in_the_order_the_steps_ended(self):
        self.assertEqual(round_in_time(self.SPANS)["steps"], [{"at": 60.0, "tokens": 10}, {"at": 120.0, "tokens": 40}])

    def test_a_run_with_no_round_span_or_no_steps_is_not_drawn(self):
        self.assertEqual(round_in_time([])["steps"], [])
        self.assertEqual(chart_data([], {"/runs/x": self.SPANS[:2]})["round_in_time"], {})


if __name__ == "__main__":
    unittest.main()
