"""Tracing at the boundary: what a call across a port leaves in the trace."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.adapters.outbound.traced import Traced, TracedBuilder
from openfactory.application.build import BUILD_LIMITS
from openfactory.domain.records import SessionRequest, SessionResult


class APod:
    def run(self, command, check=True):
        return subprocess.CompletedProcess(command, 3, stdout="", stderr="")

    def push(self, src, dest):
        return None

    def describe(self, text):
        return "not a traced call"


class ACallAcrossAPort(unittest.TestCase):
    def rows(self, act, calls=("run", "push")):
        with tempfile.TemporaryDirectory() as tmp:
            trail = SpanFile(Path(tmp) / "trace.jsonl")
            act(Traced(APod(), trail, "pod", calls))
            return read_spans(Path(tmp) / "trace.jsonl")

    def test_a_pod_command_is_a_span_that_says_which_command_briefly_and_how_it_exited(self):
        long_command = "echo " + "x" * 300
        row = self.rows(lambda pod: pod.run(long_command))[0]
        self.assertEqual((row["name"], row["attributes"]["command"], row["attributes"]["returncode"]), ("pod.run", long_command[:160], 3))
        pushed = self.rows(lambda pod: pod.push("kit.json", "/root/kit/"))[0]
        self.assertEqual((pushed["name"], pushed["attributes"]["command"]), ("pod.push", "kit.json"))

    def test_a_method_not_named_as_a_call_is_passed_through_untraced(self):
        self.assertEqual(self.rows(lambda pod: pod.describe("some text")), [])

    def test_a_text_argument_to_a_call_that_is_not_a_pod_command_is_not_kept(self):
        row = self.rows(lambda pod: pod.describe("a whole diff, perhaps"), calls=("describe",))[0]
        self.assertEqual((row["name"], row["attributes"]), ("pod.describe", {}))


class ASessionInTheTrace(unittest.TestCase):
    def session_row(self, result):
        with tempfile.TemporaryDirectory() as tmp:
            pod = type("Pod", (), {"run": lambda self, requests: {"r-a": result}})()
            TracedBuilder(pod, SpanFile(Path(tmp) / "trace.jsonl")).run([SessionRequest("r-a", "build", "do a", BUILD_LIMITS)])
            return {row["name"]: row for row in read_spans(Path(tmp) / "trace.jsonl")}

    def test_it_carries_the_pods_own_clock_for_the_session(self):
        rows = self.session_row(SessionResult("r-a", 0, "completed", 60, "diff", started=1000.0, ended=1090.0))
        self.assertEqual((rows["session"]["duration_ms"], rows["session"]["parent_span_id"]), (90000.0, rows["builder.run"]["span_id"]))

    def test_with_no_end_recorded_it_ends_its_seconds_after_it_started(self):
        rows = self.session_row(SessionResult("r-a", 0, "completed", 60, "diff", started=1000.0))
        self.assertEqual(rows["session"]["duration_ms"], 60000.0)


class SpansOnSeveralThreads(unittest.TestCase):
    """prepare-pod checks suites on several threads at once (12-01): each thread's spans nest under its own open
    span, or under the span the first thread has open."""

    def test_each_threads_span_has_the_right_parent(self):
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            spans = SpanFile(Path(tmp) / "s.jsonl")
            both_in = threading.Barrier(2, timeout=5)

            def check(name):
                with spans.span(f"check {name}"):
                    both_in.wait()                      # both open at once
                    with spans.span(f"inner {name}"):
                        pass

            with spans.span("prepare") as outer:
                threads = [threading.Thread(target=check, args=(n,)) for n in ("a", "b")]
                [t.start() for t in threads]
                [t.join() for t in threads]
            rows = {row["name"]: row for row in read_spans(Path(tmp) / "s.jsonl")}
            for n in ("a", "b"):
                self.assertEqual(rows[f"check {n}"]["parent_span_id"], outer.id)
                self.assertEqual(rows[f"inner {n}"]["parent_span_id"], rows[f"check {n}"]["span_id"])
