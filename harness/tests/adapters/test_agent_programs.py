"""The agent programs the harness knows, and the three places one shows: the prompt, the trace, the evidence."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from openfactory.adapters.outbound.agent_programs import AGENT_PROGRAMS, CLAUDE_CODE, DSH, AgentProgram, agent_named, agent_of, dsh_steps
from openfactory.adapters.outbound.evidence_folder import EvidenceFolder, pod_info_command
from openfactory.adapters.outbound.engines import VLLM
from openfactory.adapters.outbound.pod_packet import PacketWriter, PodConfig
from openfactory.adapters.outbound.span_file import SpanFile, read_spans
from openfactory.adapters.outbound.traced import TracedBuilder
from openfactory.application.build import BUILD_LIMITS
from openfactory.domain.records import SessionRequest, SessionResult
from tests.support import HARNESS, TICKETS


def marks(events):
    """A made-up agent program's event log: one line per step, "start end"."""
    if not events or not events.exists():
        return
    for number, line in enumerate(events.read_text().splitlines(), 1):
        start, end = map(float, line.split())
        yield "agent.step", start, end, {"step": number}


ANOTHER = AgentProgram("another", "builder.dsh.md", "marks.txt", marks, "another --version", ("echo '== another settings'",))


class TheAgentProgramsThereAre(unittest.TestCase):
    def test_each_has_its_prompt_in_the_repo(self):
        self.assertEqual(sorted(AGENT_PROGRAMS), ["claude", "dsh"])
        for program in AGENT_PROGRAMS.values():
            self.assertTrue((HARNESS / "prompts" / program.builder_prompt).is_file(), program.builder_prompt)

    def test_every_harness_version_names_one_this_harness_knows(self):
        versions = sorted((HARNESS / "versions").glob("*.json"))
        self.assertGreater(len(versions), 0)
        for file in versions:
            self.assertEqual(agent_of(json.loads(file.read_text())), DSH, file.name)

    def test_a_version_that_names_none_gets_dsh_and_an_unknown_one_is_refused(self):
        self.assertEqual((agent_of({}), agent_of({"round_env": {"LAB_HARNESS": "claude"}})), (DSH, CLAUDE_CODE))
        with self.assertRaisesRegex(ValueError, "no agent program called 'aider': this harness knows claude, dsh"):
            agent_named("aider")


class WhereAnAgentProgramShows(unittest.TestCase):
    T = TICKETS.ticket("DEMO-001")
    REQUEST = SessionRequest("r-a", "build", "do part a", BUILD_LIMITS)

    def test_a_builders_prompt_is_made_from_its_own_template_and_the_packet_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            prompts = {}
            for name in ("dsh", "claude"):
                packet = PacketWriter(PodConfig(agent=name)).write(self.REQUEST, self.T, Path(tmp) / name)
                prompts[name] = (packet / "prompt.md").read_text()
                self.assertEqual(json.loads((packet / "meta.json").read_text())["harness"], name)
            with self.assertRaisesRegex(ValueError, "no agent program called 'aider'"):
                PacketWriter(PodConfig(agent="aider")).write(self.REQUEST, self.T, Path(tmp) / "aider")
        self.assertNotEqual(prompts["dsh"], prompts["claude"])
        for prompt in prompts.values():
            self.assertIn("do part a", prompt)

    def trace_of(self, agent, events_file, events_text):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            (out / events_file).write_text(events_text)
            result = SessionResult("r-a", 0, "completed", 60, "diff", started=100.0, ended=160.0, folder=str(out))
            pod = type("Pod", (), {"run": lambda self, requests: {"r-a": result}})()
            trail = SpanFile(Path(tmp) / "trace.jsonl")
            TracedBuilder(pod, trail, agent).run([self.REQUEST])
            return [row["name"] for row in read_spans(Path(tmp) / "trace.jsonl")]

    def test_a_sessions_steps_in_the_trace_come_from_its_own_event_log_read_its_own_way(self):
        dsh_log = "\n".join(json.dumps(e) for e in (
            {"type": "status", "phase": "step_start", "step": 1, "ts": 101}, {"type": "tool_call", "callId": "c1", "tool": "read", "ts": 102},
            {"type": "tool_result", "callId": "c1", "status": "ok", "ts": 103},
            {"type": "status", "phase": "step_end", "step": 1, "ts": 104, "usage": "{'inputTokens': 10, 'outputTokens': 5}"}))
        self.assertEqual(sorted(self.trace_of(DSH, "dsh-events.jsonl", dsh_log)), ["agent.step", "agent.tool", "builder.run", "session"])
        self.assertEqual(sorted(self.trace_of(ANOTHER, "marks.txt", "101 104\n105 110\n")), ["agent.step", "agent.step", "builder.run", "session"])
        self.assertEqual(sorted(self.trace_of(CLAUDE_CODE, "dsh-events.jsonl", dsh_log)), ["builder.run", "session"],
                         "an agent program with no event log of its own: the session is there, without steps")
        self.assertEqual(sorted(self.trace_of(ANOTHER, "dsh-events.jsonl", dsh_log)), ["builder.run", "session"],
                         "another program's log is not read as this one's")

    def test_the_dsh_reader_gives_each_steps_tokens_and_each_tool_calls_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "dsh-events.jsonl"
            log.write_text("not json\n" + "\n".join(json.dumps(e) for e in (
                {"type": "status", "phase": "step_start", "step": 1, "ts": 10}, {"type": "tool_call", "callId": "c1", "tool": "bash", "ts": 11},
                {"type": "tool_result", "callId": "c1", "status": "ok", "ts": 13}, {"type": "tool_result", "callId": "never-called", "ts": 14},
                {"type": "status", "phase": "step_end", "step": 1, "ts": 15, "usage": "{'inputTokens': 10, 'outputTokens': 5, 'totalTokens': 15}"},
                {"type": "status", "phase": "step_end", "step": 2, "ts": 16}, {"type": "thinking", "text": "no ts"})))
            self.assertEqual(list(dsh_steps(log)), [("agent.tool", 11, 13, {"tool": "bash", "status": "ok"}),
                                                    ("agent.step", 10, 15, {"step": 1, "input_tokens": 10, "output_tokens": 5, "total_tokens": 15})])
            self.assertEqual((list(dsh_steps(None)), list(dsh_steps(Path(tmp) / "gone"))), ([], []))

    def test_the_record_of_the_pod_and_of_each_session_keeps_that_programs_own_files(self):
        said = pod_info_command(VLLM, ANOTHER)
        self.assertIn("another --version; uname -a", said)
        self.assertIn("echo '== another settings'; echo '== lab.env'", said)
        self.assertNotIn("dsh", said)
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "runs" / "T-1" / "D-1"
            for name in ("out/ready.json", "parts/a/out/done.json", "parts/a/out/marks.txt", "parts/a/out/dsh-events.jsonl"):
                (run / name).parent.mkdir(parents=True, exist_ok=True)
                (run / name).write_text("{}")
            ours = EvidenceFolder(Path(tmp) / "one", agent=ANOTHER).keep_run("S99", "T-1", str(run))
            dsh = EvidenceFolder(Path(tmp) / "two").keep_run("S99", "T-1", str(run))
        self.assertIn("T-1-D-1/parts/a/marks.txt.gz", ours)
        self.assertNotIn("T-1-D-1/parts/a/dsh-events.jsonl.gz", ours)
        self.assertIn("T-1-D-1/parts/a/dsh-events.jsonl.gz", dsh)
