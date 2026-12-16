"""The server's counters as a session's pod bundle kept them, under names no engine owns."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.server_samples import ServerSamples, neutral

ENGINE = 'an_engine:'
LABELS = '{engine="0",model_name="m"}'


def moment(ts, out, stopped=0, aborted=0):
    series = {f"{ENGINE}generation_tokens_total{LABELS}": out,
              f"{ENGINE}prompt_tokens_total{LABELS}": out * 10,
              f"{ENGINE}prompt_tokens_cached_total{LABELS}": out * 9,
              f'{ENGINE}prompt_tokens_cached_by_source_total{{source="disk"}}': 77,
              f'{ENGINE}request_success_total{{finished_reason="stop"}}': stopped,
              f'{ENGINE}request_success_total{{finished_reason="abort"}}': aborted,
              f"{ENGINE}num_requests_running{LABELS}": 2.0,
              f"{ENGINE}num_requests_waiting{LABELS}": 1.0,
              f'{ENGINE}num_requests_waiting_by_reason{{reason="capacity"}}': 9.0,
              f"{ENGINE}time_to_first_token_seconds_sum{LABELS}": 3.0,
              f"{ENGINE}time_to_first_token_seconds_count{LABELS}": 6.0,
              f"{ENGINE}time_to_first_token_seconds_created{LABELS}": 1.7e9}
    return {"ts": ts, "m": series}


class OneMoment(unittest.TestCase):
    def test_each_series_gets_the_name_the_core_reads_and_label_sets_are_summed(self):
        self.assertEqual(neutral(moment(100.0, 50, stopped=4, aborted=1)),
                         {"t": 100.0, "tokens_out": 50, "tokens_in": 500, "tokens_cached": 450, "done": 5,
                          "running": 2.0, "waiting": 1.0, "ttft": [3.0, 6.0]})


class WhichFileARoundIsIn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.records = Path(self.tmp.name)
        for session, start, price in (("S1", 1000, None), ("S2", 5000, 2.69)):
            folder = self.records / session / "pod" / "metrics"
            folder.mkdir(parents=True)
            lines = [json.dumps(moment(start + 10 * step, step * 100)) for step in range(11)]
            (folder / "server.prom.jsonl").write_text("\n".join(lines) + "\nnot a sample\n" + lines[-1] + "\n")
            (self.records / session / "clock.json").write_text(json.dumps({"usd_per_hour": price} if price else {}))

    def test_a_rounds_samples_come_from_the_session_whose_clock_covers_it(self):
        found = ServerSamples(self.records).during(5020, 5060)
        self.assertEqual([sample["t"] for sample in found], [5020, 5030, 5040, 5050, 5060])
        self.assertEqual(found[0]["tokens_out"], 200)

    def test_a_round_no_session_sampled_has_none(self):
        self.assertEqual(ServerSamples(self.records).during(3000, 3600), [])
        self.assertEqual(ServerSamples(self.records / "nowhere").during(0, 9e9), [])

    def test_the_price_is_the_sessions_own_when_it_recorded_one(self):
        server = ServerSamples(self.records)
        self.assertEqual((server.price_during(5010), server.price_during(1010), server.price_during(3000)), (2.69, None, None))


if __name__ == "__main__":
    unittest.main()
