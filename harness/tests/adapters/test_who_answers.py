"""Who answers a judge's or a planner's session: Anthropic's model, or the open-weight model on the pod."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfactory import bootstrap
from openfactory.adapters.outbound import judge_claude, planner_claude
from openfactory.adapters.outbound.judge_claude import ClaudeJudge
from openfactory.adapters.outbound.planner_claude import ClaudePlanner
from openfactory.adapters.outbound.pod_ssh import PodError, SshPod
from openfactory.adapters.outbound.session_log import answer_of
from openfactory.adapters.outbound.who_answers import ClaudeModel, PodModel


class Tunnel:
    def __init__(self, dies=False):
        self.dies, self.closed = dies, False

    def poll(self):
        return 255 if self.dies else None

    def terminate(self):
        self.closed = True


class ThePodsModel(unittest.TestCase):
    def test_the_tunnel_is_open_only_while_the_session_runs_and_closes_even_when_it_fails(self):
        tunnel = Tunnel()
        model = PodModel(pod=None, open_tunnel=lambda: tunnel, listening=lambda port: True)
        with self.assertRaises(RuntimeError):
            with model.reached() as env:
                self.assertFalse(tunnel.closed)
                self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:19931")
                raise RuntimeError("the session broke")
        self.assertTrue(tunnel.closed)

    def test_every_model_name_the_command_might_ask_for_is_the_pods_and_no_key_of_ours_is_sent(self):
        env = PodModel(pod=None, model="some-open-model").environment()
        names = [value for key, value in env.items() if key.endswith("_MODEL")]
        self.assertEqual((set(names), len(names)), ({"some-open-model"}, 5))
        self.assertEqual((env["ANTHROPIC_API_KEY"], env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"]), ("", "1"))

    def test_a_tunnel_that_dies_is_a_pod_that_is_not_ready_and_is_said_so(self):
        tunnel = Tunnel(dies=True)
        model = PodModel(pod=None, open_tunnel=lambda: tunnel, listening=lambda port: False)
        with self.assertRaisesRegex(PodError, "no tunnel to the pod's model server"):
            with model.reached():
                self.fail("the session must not start")
        self.assertTrue(tunnel.closed)

    def test_the_tunnel_goes_to_the_servers_own_port_on_the_pod(self):
        with mock.patch("subprocess.Popen") as started:
            PodModel(SshPod("10.0.0.1", 2222)).ssh_tunnel()
        command = started.call_args.args[0]
        self.assertIn("127.0.0.1:19931:127.0.0.1:9931", command)
        self.assertEqual(command[-3:], ["-p", "2222", "root@10.0.0.1"])

    def test_claude_needs_nothing_added(self):
        with ClaudeModel().reached() as env:
            self.assertEqual(env, {})


class TheSameSessionWithAnotherModelBehindIt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pods = PodModel(pod=None, model="open-model", open_tunnel=Tunnel, listening=lambda port: True)

    def test_the_planner_asks_the_pods_model_and_its_plan_costs_no_claude(self):
        out = Path(self.tmp.name)
        last = {"type": "result", "total_cost_usd": 4.2, "num_turns": 3, "duration_ms": 9000, "is_error": False,
                "structured_output": {"shards": [{"id": "a"}]}}

        def the_command(command, env, stdout, **rest):
            self.assertEqual(command[command.index("--model") + 1], "open-model")
            self.assertEqual(command[-2:], ["--effort", "medium"], "the pod's server refuses the command's own default")
            self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:19931")
            stdout.write(json.dumps(last) + "\n")

        planner = ClaudePlanner(out, out, answers=self.pods)
        (out / "root").mkdir()
        with mock.patch.object(planner, "prepare", lambda ticket, note, where: ("the prompt", out / "settings.json")), \
                mock.patch.object(planner_claude.subprocess, "run", the_command):
            draft = planner.plan(ticket=None)
        self.assertEqual(draft.plan, {"shards": [{"id": "a"}]})
        self.assertEqual((draft.usage["planner"], draft.usage["model"], draft.usage["usd"]), ("open-weight", "open-model", 0.0))

    def test_the_judge_asks_the_pods_model_with_the_same_prompt_settings_and_schema(self):
        asked = {}

        def the_command(command, env, **rest):
            asked.update(model=command[command.index("--model") + 1], url=env["ANTHROPIC_BASE_URL"],
                         effort=command[command.index("--effort") + 1],
                         schema="--json-schema" in command, prompt=command[command.index("-p") + 1])

        judge = ClaudeJudge(Path("."), Path("."), Path(self.tmp.name), None, Path("."), answers=self.pods)
        ready = mock.Mock(prompt="the verifier prompt", settings="s.json", folder=Path(self.tmp.name))
        ticket = mock.Mock(id="T-1")
        with mock.patch.object(judge, "factory", lambda ticket: Path(self.tmp.name)), \
                mock.patch.object(judge_claude.subprocess, "run", the_command):
            (Path(self.tmp.name) / "verdict.schema.json").write_text("{}")
            judge.ask(ready, ticket, Path(self.tmp.name) / "verifier.jsonl")
        self.assertEqual(asked, {"model": "open-model", "url": "http://127.0.0.1:19931", "schema": True, "effort": "medium",
                                 "prompt": "the verifier prompt"})
        self.assertEqual((judge.name, judge.model), ("open-weight", "open-model"))

    def test_claude_stays_what_it_was(self):
        judge = ClaudeJudge(Path("."), Path("."), Path("."), None, Path("."))
        self.assertEqual((judge.name, judge.model, judge.answers.priced, judge.answers.flags),
                         ("claude", "claude-opus-5-5", True, ()))


class TheAnswerHoweverItWasGiven(unittest.TestCase):
    def test_the_structured_answer_is_used_when_there_is_one(self):
        self.assertEqual(answer_of([{"structured_output": {"verdict": "pass"}, "result": "{\"verdict\": \"fix\"}"}]), {"verdict": "pass"})

    def test_a_model_that_wrote_its_answer_as_text_is_read_from_the_text(self):
        for text in ('{"verdict": "fix"}', 'Here is my verdict:\n```json\n{"verdict": "fix"}\n```\nDone.'):
            with self.subTest(text=text[:20]):
                self.assertEqual(answer_of([{"structured_output": None, "result": text}]), {"verdict": "fix"})

    def test_no_answer_is_no_answer(self):
        for turns in ([], [{"result": "I could not decide."}], [{"result": "{broken"}], [{"result": "[1, 2]"}]):
            self.assertEqual(answer_of(turns), {})


class WiredByName(unittest.TestCase):
    def test_the_open_weight_judge_and_planner_need_a_pod_and_say_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            places = bootstrap.Places(runs=Path(tmp))
            with self.assertRaisesRegex(ValueError, "no pod session is recorded"):
                bootstrap.judges(places, mock.Mock(), mock.Mock(), mock.Mock(), who="open-weight")
            (Path(tmp) / "session.json").write_text(json.dumps({"ip": "10.0.0.1", "port": 22}))
            judge = bootstrap.judges(places, mock.Mock(out=Path(tmp)), mock.Mock(), mock.Mock(), who="open-weight")
            self.assertEqual((judge.name, judge.model), ("open-weight", "qwen3.8-27b"))

    def test_the_pods_model_is_asked_at_an_effort_that_model_takes(self):
        """`prepare-pod` keeps the harness version beside the pod's address; the version names the model. A `claude`
        session asks for effort high unless told otherwise, which Qwen 3.8's server refuses (S42), and Qwen4 has
        no medium: the effort is the model's own fact."""
        with tempfile.TemporaryDirectory() as tmp:
            places, session = bootstrap.Places(runs=Path(tmp)), Path(tmp) / "session.json"
            SshPod("10.0.0.1", 22).save_session(session)
            self.assertEqual(bootstrap.the_pods_model(places).flags, ("--effort", "medium"), "no version: the first model")
            SshPod("10.0.0.1", 22).save_session(session, harness_version="qwen3.8-27b.v7")
            self.assertEqual(json.loads(session.read_text())["harness_version"], "qwen3.8-27b.v7")
            self.assertEqual(bootstrap.the_pods_model(places).flags, ("--effort", "medium"))
            SshPod("10.0.0.1", 22).save_session(session, harness_version="qwen4-35b-a3b.v1")
            self.assertEqual(bootstrap.the_pods_model(places).flags, ("--effort", "high"))
            self.assertEqual(SshPod.from_session(session).ip, "10.0.0.1", "the address is read as before")

    def test_both_registries_know_the_same_two_names(self):
        self.assertEqual((sorted(bootstrap.JUDGES), sorted(bootstrap.PLANNERS)), (["claude", "open-weight"],) * 2)


if __name__ == "__main__":
    unittest.main()
