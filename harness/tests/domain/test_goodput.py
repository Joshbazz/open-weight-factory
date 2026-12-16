"""Goodput: of the rounds that ran, the share that ended PASS within what a round is allowed to take."""
import unittest

from openfactory.domain.goodput import Objectives, goodput, goodput_by, marked, percentile


def a_round(result="PASS", minutes=30, **more):
    return {"kind": "round", "ticket": "T-1", "result": result, "round_s": minutes * 60 if minutes else None,
            "revisions": 1, "judge_usd": 0.8, "gpu_usd": None, **more}


class WhichRoundsAreGood(unittest.TestCase):
    def good(self, row, **wanted):
        told = marked(row, Objectives(**wanted))
        return told["good"], told["missed_because"]

    def test_a_pass_inside_the_time_limit_is_good(self):
        self.assertEqual(self.good(a_round()), (True, None))

    def test_a_fail_is_not_good_however_fast(self):
        self.assertEqual(self.good(a_round("FAIL", 5)), (False, "did not pass"))

    def test_a_pass_that_took_too_long_is_not_good(self):
        self.assertEqual(self.good(a_round(minutes=61)), (False, "over the time limit"))
        self.assertEqual(self.good(a_round(minutes=61), max_minutes=90), (True, None))

    def test_a_pass_whose_time_was_never_recorded_cannot_be_called_good(self):
        self.assertEqual(self.good(a_round(minutes=None)), (False, "time not recorded"))

    def test_a_retry_is_allowed_unless_the_objective_says_first_verdict_only(self):
        twice = a_round(revisions=2)
        self.assertEqual(self.good(twice), (True, None))
        self.assertEqual(self.good(twice, retries_count=False), (False, "needed a retry"))

    def test_a_cost_limit_is_on_the_judges_imputed_cost(self):
        self.assertEqual(self.good(a_round(judge_usd=2.5), max_judge_usd=2), (False, "over the cost limit"))

    def test_every_reason_a_round_missed_is_said(self):
        self.assertEqual(self.good(a_round("FAIL", 75)), (False, "did not pass, over the time limit"))

    def test_a_round_with_no_outcome_and_a_run_that_is_not_a_round_are_not_counted(self):
        self.assertEqual(self.good(a_round(result=None)), (None, None))
        self.assertEqual(self.good(a_round(kind="control")), (None, None))


class TheShare(unittest.TestCase):
    def setUp(self):
        wanted = Objectives()
        rows = [a_round(minutes=30, gpu_usd=1.0), a_round(minutes=30), a_round("FAIL", 60), a_round(result=None),
                a_round(ticket="T-2", minutes=90)]
        self.rows = [marked(row, wanted) for row in rows]
        self.told = goodput(self.rows, wanted)

    def test_goodput_is_good_rounds_over_rounds_with_an_outcome(self):
        self.assertEqual((self.told["rounds"], self.told["good"], self.told["goodput"], self.told["passed"]), (4, 2, 0.5, 3))
        self.assertEqual(self.told["missed"], {"did not pass": 1, "over the time limit": 1})

    def test_it_is_set_beside_the_raw_throughput_it_is_read_against(self):
        # 3.5 hours of rounds: 4 rounds, 2 of them good
        self.assertEqual((self.told["rounds_per_pod_hour"], self.told["good_rounds_per_pod_hour"]), (1.14, 0.57))
        self.assertEqual((self.told["minutes_p50"], self.told["minutes_p95"]), (30.0, 90.0))

    def test_dollars_are_counted_only_over_rounds_whose_price_is_known(self):
        self.assertEqual((self.told["priced_rounds"], self.told["good_rounds_per_gpu_usd"]), (1, 1.0))

    def test_parity_with_the_factory_and_why_rounds_did_not_pass_ride_with_it(self):
        wanted = Objectives()
        rows = [marked(a_round(same_verdict=True), wanted),
                marked(a_round("FAIL", same_verdict=False, fail_reasons="CI red"), wanted),
                marked(a_round("FAIL", same_verdict=False, fail_reasons="criteria not met, blocker finding"), wanted),
                marked(a_round("FAIL", same_verdict=None, fail_reasons="CI red"), wanted),
                marked(a_round(fail_reasons="should not be counted: it passed"), wanted)]
        told = goodput(rows, wanted)
        self.assertEqual((told["compared_with_the_factory"], told["same_verdict"], told["verdict_parity"]), (3, 1, 0.333))
        self.assertEqual(told["did_not_pass_because"], {"CI red": 2, "criteria not met": 1, "blocker finding": 1})

    def test_no_rounds_is_no_share_not_zero(self):
        empty = goodput([], Objectives())
        self.assertEqual((empty["rounds"], empty["goodput"], empty["rounds_per_pod_hour"], empty["minutes_p50"]), (0, None, None, None))

    def test_by_ticket_the_most_rounds_first(self):
        lines = goodput_by(self.rows, "ticket", Objectives())
        self.assertEqual([(line["ticket"], line["good"], line["rounds"], line["goodput"]) for line in lines],
                         [("T-1", 2, 3, 0.667), ("T-2", 0, 1, 0.0)])

    def test_the_objectives_are_said_in_words(self):
        self.assertEqual(Objectives().said(), "PASS, within 60 minutes ticket to verdict, a retry allowed")
        self.assertEqual(Objectives(45, 2, False).said(),
                         "PASS, within 45 minutes ticket to verdict, with at most $2 of judge cost, on the first verdict")

    def test_the_percentile_is_the_nearest_rank(self):
        self.assertEqual([percentile([1, 2, 3, 4], p) for p in (50, 95, 100)], [2, 4, 4])


if __name__ == "__main__":
    unittest.main()
