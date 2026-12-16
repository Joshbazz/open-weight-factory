"""The model server while a round ran, from two or more samples of its counters."""
import unittest

from openfactory.domain.serving import serving_in_time, serving_summary


def sample(t, out, done, running=1, waiting=0, **more):
    return {"t": t, "tokens_out": out, "tokens_in": out * 50, "tokens_cached": out * 45, "done": done,
            "running": running, "waiting": waiting, "ttft": [done * 0.5, done], "itl": [out * 0.02, out],
            "e2e": [done * 10, done], "queue": [0, done], **more}


class TheWholeWindow(unittest.TestCase):
    def test_every_figure_is_what_happened_between_the_first_sample_and_the_last(self):
        told = serving_summary([sample(100, 1000, 10), sample(130, 2000, 14, running=3), sample(160, 4000, 20, waiting=2)])
        self.assertEqual(told, {"server_tokens_per_s": 50.0, "server_requests": 10, "requests_per_min": 10.0,
                                "ttft_s": 0.5, "itl_ms": 20.0, "e2e_request_s": 10.0, "queue_s": 0.0,
                                "cache_hit_share": 0.9, "peak_running": 3, "waiting_share": 0.333})

    def test_fewer_than_two_samples_says_nothing(self):
        self.assertEqual(set(serving_summary([sample(1, 1, 1)]).values()), {None})
        self.assertEqual(set(serving_summary([]).values()), {None})

    def test_a_counter_that_went_down_is_a_restart_and_is_not_counted_as_work(self):
        told = serving_summary([sample(0, 5000, 50), sample(60, 100, 2)])
        self.assertEqual((told["server_tokens_per_s"], told["server_requests"], told["ttft_s"]), (None, None, None))

    def test_a_server_that_does_not_report_a_measure_leaves_it_empty(self):
        bare = [{"t": 0, "tokens_out": 0}, {"t": 10, "tokens_out": 500}]
        told = serving_summary(bare)
        self.assertEqual((told["server_tokens_per_s"], told["itl_ms"], told["cache_hit_share"], told["peak_running"]), (50.0, None, None, 0))


class InStepsOfTime(unittest.TestCase):
    def test_each_step_is_its_own_rate_and_the_most_running_and_waiting_seen_in_it(self):
        samples = [sample(1000, 0, 0), sample(1010, 300, 1, running=2), sample(1030, 900, 2, running=1, waiting=4),
                   sample(1060, 1200, 3)]
        self.assertEqual(serving_in_time(samples, zero=1000, every_s=30),
                         [{"at": 30.0, "tokens_per_s": 30.0, "itl_ms": 20.0, "running": 2, "waiting": 4},
                          {"at": 60.0, "tokens_per_s": 10.0, "itl_ms": 20.0, "running": 1, "waiting": 0}])


if __name__ == "__main__":
    unittest.main()
