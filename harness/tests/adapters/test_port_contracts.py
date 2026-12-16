"""Port contracts. A port is a promise; every adapter behind it must keep it, and so must every stand-in the tests
use in its place. Otherwise a test passes against a stand-in that behaves in a way the real thing never would.

Two kinds of check here.
  The shape    every adapter and stand-in has each method its port names, taking the same arguments.
  The promise  for the ports that have two implementations that can both run on a laptop, one set of tests is
               run against each (the classes named ...Contract, below).
The real suite runner, CI and Claude judge need docker or a model: their promise is checked in tests/live/.
"""
import inspect
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from openfactory import ports
from openfactory.adapters.outbound.cases_git import GitCases
from openfactory.adapters.outbound.spec_claude import ClaudeSpecGrader, ClaudeSpecWriter
from openfactory.adapters.outbound.evidence_folder import EvidenceFolder
from openfactory.adapters.outbound.git_history import GitHistory
from openfactory.adapters.outbound.git_workspace import GitWorkspace
from openfactory.adapters.outbound.judge_claude import ClaudeJudge
from openfactory.adapters.outbound.laptop_power import MacLaptop
from openfactory.adapters.outbound.judge_panel import JudgePanel
from openfactory.adapters.outbound.planner_claude import ClaudePlanner
from openfactory.adapters.outbound.pod_kit import KitBuilder
from openfactory.adapters.outbound.pod_packet import PacketWriter
from openfactory.adapters.outbound.pod_ssh import PodBuilder, SshPod
from openfactory.adapters.outbound.provider_runpod import RunpodProvider
from openfactory.adapters.outbound.replay import MemoryNotes, ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.adapters.outbound.source_folder import SourceFolder
from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.adapters.outbound.suites import Suites
from openfactory.adapters.outbound.tickets_folder import TicketsFolder
from openfactory.adapters.outbound.traced import TracedBuilder
from openfactory.application.tracing import NoTrace
from openfactory.domain.records import CiRun, SessionResult, SuiteRun, Verdict
from tests.application.made_up import Rental
from tests.support import RUNS, TICKETS, FakePod, run_name

BEHIND = {ports.Builder: (PodBuilder, ReplayBuilder, TracedBuilder),
          ports.Checker: (Suites, ReplayChecker),
          ports.Judge: (ClaudeJudge, ReplayJudge, JudgePanel),
          ports.Workspace: (GitWorkspace,),
          ports.Tickets: (TicketsFolder,),
          ports.RunStore: (RunFolder,),
          ports.Notes: (RunFolder, MemoryNotes),
          ports.Tracer: (SpanFile, NoTrace),
          ports.EvidenceStore: (EvidenceFolder,),
          ports.Planner: (ClaudePlanner,),
          ports.History: (GitHistory,),
          ports.Cases: (GitCases,),
          ports.SpecWriter: (ClaudeSpecWriter,),
          ports.SpecGrader: (ClaudeSpecGrader,),
          ports.Laptop: (MacLaptop,),
          ports.PodHost: (SshPod, FakePod),
          ports.Provider: (RunpodProvider, Rental),
          ports.Kits: (KitBuilder,)}


def promised(port) -> dict:
    """The methods a port names, each with the names of its arguments."""
    return {name: [p for p in inspect.signature(method).parameters if p != "self"]
            for name, method in vars(port).items() if inspect.isfunction(method) and not name.startswith("_")}


class EveryAdapterHasTheShapeOfItsPort(unittest.TestCase):
    def test_each_method_a_port_names_is_there_and_takes_the_same_arguments(self):
        for port, adapters in BEHIND.items():
            for adapter in adapters:
                for name, wanted in promised(port).items():
                    with self.subTest(port=port.__name__, adapter=adapter.__name__, method=name):
                        self.assertTrue(hasattr(adapter, name), f"{adapter.__name__} has no {name}()")
                        has = [p for p, spec in inspect.signature(getattr(adapter, name)).parameters.items() if p != "self"]
                        open_ended = {"args", "kwargs", "kw", "attributes", "fields", "facts"}
                        self.assertEqual([p for p in has if p not in open_ended][:len([w for w in wanted if w not in open_ended])],
                                         [w for w in wanted if w not in open_ended], f"{adapter.__name__}.{name} takes other arguments than the port says")

    def test_every_port_is_in_the_table_above(self):
        named = {port for port in vars(ports).values() if inspect.isclass(port) and getattr(port, "_is_protocol", False) and port.__module__ == ports.__name__}
        self.assertEqual(named, set(BEHIND), "a port was added without saying which adapters stand behind it")


# ---------------------------------------------------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------------------------------------------------
class NotesContract:
    """What is added comes back, in the order it was added, with the fields it was given."""

    def test_entries_come_back_in_order_with_their_fields(self):
        notes = self.notes()
        self.assertEqual(notes.entries(), [])
        notes.add("planner", "interface", part="a", text="money.total(amounts)")
        notes.add("builder", "decisions", part="b", text="kept the old name")
        got = [{k: e[k] for k in ("role", "kind", "part", "text")} for e in notes.entries()]
        self.assertEqual(got, [{"role": "planner", "kind": "interface", "part": "a", "text": "money.total(amounts)"},
                               {"role": "builder", "kind": "decisions", "part": "b", "text": "kept the old name"}])


class NotesInMemory(NotesContract, unittest.TestCase):
    def notes(self):
        return MemoryNotes()


class NotesInARunFolder(NotesContract, unittest.TestCase):
    def notes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return RunFolder(Path(tmp.name) / "run")


# ---------------------------------------------------------------------------------------------------------------------
# Tracer
# ---------------------------------------------------------------------------------------------------------------------
class TracerContract:
    """A span is open inside its `with` and closed after it, whatever happens inside; a failure still reaches the caller."""

    def test_a_span_gives_a_handle_and_closes(self):
        tracer = self.tracer()
        with tracer.span("outer", ticket="T-1", name="an attribute may be called name") as outer:
            outer.set(parts=2)
            with tracer.span("inner") as inner:
                self.assertIsInstance(inner.id, str)
        self.assertIsInstance(tracer.traceparent(), str)
        self.assertIsInstance(tracer.add("elsewhere", 10.0, 12.5, parent=outer.id, session="r-a"), str)
        self.assertIsInstance(tracer.trace_id, str)

    def test_a_failure_inside_a_span_reaches_the_caller(self):
        tracer = self.tracer()
        with self.assertRaisesRegex(RuntimeError, "fell over"):
            with tracer.span("outer"):
                raise RuntimeError("fell over")
        with tracer.span("after"):             # and the tracer is still usable
            pass


class TracingSwitchedOff(TracerContract, unittest.TestCase):
    def tracer(self):
        return NoTrace()


class TracingToAFile(TracerContract, unittest.TestCase):
    def tracer(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "trace.jsonl"
        return SpanFile(self.file)

    def test_what_the_file_holds(self):
        """Beyond the contract: the rows, their parents and the header handed to another process."""
        tracer = self.tracer()
        with tracer.span("outer", ticket="T-1") as outer:
            header = tracer.traceparent()
            with tracer.span("inner"):
                pass
            added = tracer.add("elsewhere", 10.0, 12.5, session="r-a")
        rows = {r["name"]: r for r in read_spans(self.file)}
        self.assertEqual(header, f"00-{tracer.trace_id}-{outer.id}-01")
        self.assertEqual((rows["inner"]["parent_span_id"], rows["elsewhere"]["parent_span_id"], rows["outer"]["parent_span_id"]), (outer.id, outer.id, None))
        self.assertEqual((rows["elsewhere"]["span_id"], rows["elsewhere"]["duration_ms"], rows["outer"]["attributes"]), (added, 2500.0, {"ticket": "T-1"}))
        self.assertEqual({r["trace_id"] for r in rows.values()}, {tracer.trace_id})


# ---------------------------------------------------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------------------------------------------------
class BuilderContract:
    """Asked for sessions, a builder returns one SessionResult per request, under the request's id."""

    RUN = RUNS / "T-1322" / "D-3"

    def requests(self):
        saved = RunFolder(self.RUN).sessions()
        from openfactory.application.build import BUILD_LIMITS
        from openfactory.domain.records import SessionRequest
        return [SessionRequest(saved[part].id, "build", f"do part {part}", BUILD_LIMITS) for part in ("a", "b")]

    def test_one_result_per_request_under_its_id(self):
        requests = self.requests()
        results = self.builder().run(requests)
        self.assertEqual(sorted(results), sorted(r.id for r in requests))
        for request in requests:
            result = results[request.id]
            self.assertIsInstance(result, SessionResult)
            self.assertEqual(result.id, request.id)
            self.assertTrue(result.completed)
            self.assertTrue(result.diff.startswith("diff --git "))
            self.assertIn("STATUS", result.report)
            self.assertGreater(result.seconds, 0)






# ---------------------------------------------------------------------------------------------------------------------
# The stand-ins for the checker and the judge answer with the port's own records
# ---------------------------------------------------------------------------------------------------------------------


# ---------------------------------------------------------------------------------------------------------------------
# Reading the joined code: a plain folder and the git workspace
# ---------------------------------------------------------------------------------------------------------------------
class ReadingSource(unittest.TestCase):
    def test_a_folder_reads_finds_and_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "app" / "pkg").mkdir(parents=True)
            (Path(tmp) / "app" / "pkg" / "money.py").write_text("RATE = 2\n")
            source = SourceFolder(Path(tmp))
            self.assertEqual((source.read("app/pkg/money.py"), source.read("app/pkg/gone.py")), ("RATE = 2\n", None))
            self.assertEqual((source.is_file("app/pkg/money.py"), source.is_file("app/pkg"), source.is_file("app/pkg/gone.py")), (True, False, False))
            self.assertEqual(source.find("app/**/*.py"), ["app/pkg/money.py"])
