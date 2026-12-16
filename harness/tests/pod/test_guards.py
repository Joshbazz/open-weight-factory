"""The two guards that stop a builder session repeating itself on the pod. They are plain scripts the pod runs,
so each test runs the script itself, the way the pod does, and reads what it prints and how it exits.

    loop-guard.py     asked before every tool call: the same call a third time with no edit between is refused
    repeat-guard.py   reads a session's event log: the same shell step six times in the last twenty calls is a loop
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import HARNESS

POD = HARNESS / "pod"


class TheLoopGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_folder = Path(tmp.name) / "t-1-d1-a"
        (self.run_folder / "out").mkdir(parents=True)
        (self.run_folder / "work").mkdir()

    def ask(self, tool, cwd=None, **tool_input):
        """One tool call put to the guard. -> (exit code, what it printed, what it said to the model)"""
        hook = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd or self.run_folder / "work")}
        ran = subprocess.run([sys.executable, str(POD / "loop-guard.py")], input=json.dumps(hook), capture_output=True, text=True)
        return ran.returncode, ran.stdout, ran.stderr

    def test_the_same_call_is_let_through_twice_and_refused_the_third_time(self):
        asked = [self.ask("Read", file_path="/work/app.py") for _ in range(3)]
        self.assertEqual([code for code, _, _ in asked], [0, 0, 2])
        self.assertIn("Refused: you have already made this exact Read call 2 times", asked[2][2])

    def test_a_different_call_is_not_a_repeat(self):
        self.assertEqual([self.ask("Read", file_path=f"/work/{name}.py")[0] for name in "abcde"], [0] * 5)

    def test_an_edit_clears_the_memory_and_ticking_the_todo_list_does_not(self):
        read = lambda: self.ask("Bash", command="head -80 app.py")[0]
        self.assertEqual([read(), read()], [0, 0])
        self.ask("Edit", file_path="/work/TODO.md")
        self.assertEqual(read(), 2, "the todo list changed, the code did not")
        self.ask("Edit", file_path="/work/app.py")
        self.assertEqual([read(), read(), read()], [0, 0, 2], "the code changed, so reading it again is fair")

    def test_running_the_tests_is_never_a_repeat(self):
        self.assertEqual([self.ask("Bash", command="run-tests repo suite -- tests/test_x.py")[0] for _ in range(6)], [0] * 6)

    def test_after_twelve_refusals_the_session_is_ended_and_a_record_is_left(self):
        said = [self.ask("Grep", pattern="total")[1] for _ in range(2 + 12)]
        self.assertEqual(json.loads(said[-1]), {"continue": False, "stopReason": "loop guard: 12 repeated calls refused"})
        record = json.loads((self.run_folder / "out" / "loop.json").read_text())
        self.assertEqual((record["stopped"], record["refused"], record["calls"], record["last"][0]), (True, 12, 14, "Grep"))

    def test_outside_a_run_folder_it_stays_out_of_the_way(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            self.assertEqual([self.ask("Read", cwd=elsewhere, file_path="/x")[0] for _ in range(5)], [0] * 5)

    def test_input_that_is_not_json_is_let_through(self):
        ran = subprocess.run([sys.executable, str(POD / "loop-guard.py")], input="not json", capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0)


class TheRepeatGuard(unittest.TestCase):
    def check(self, calls, *flags):
        """calls: (tool, description or command) pairs, written as a session event log. -> what the guard printed"""
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "dsh-events.jsonl"
            lines = [json.dumps({"type": "status", "phase": "step_start"}), "not json at all"]
            for tool, text in calls:
                field = "command" if text.startswith(("run-tests", "pytest", "cd ")) or tool != "bash" else "description"
                lines.append(json.dumps({"type": "tool_call", "tool": tool, "input": {field: text}}))
            log.write_text("\n".join(lines) + "\n")
            return subprocess.run([sys.executable, str(POD / "repeat-guard.py"), str(log), *flags], capture_output=True, text=True).stdout.strip()

    def test_six_of_the_same_shell_step_in_the_last_twenty_calls_is_a_loop(self):
        calls = [("bash", "Check the c8 test with debug"), ("bash", "Remove all debug prints")] * 6
        self.assertEqual(json.loads(self.check(calls)), {"loop": True, "what": "check the c8 test with debug", "times": 6, "call": 12})
        self.assertEqual(json.loads(self.check(calls[:10])), {"loop": False}, "five times is not yet a loop")

    def test_edits_reads_and_test_runs_are_ordinary_work_however_often(self):
        self.assertEqual(json.loads(self.check([("edit", "app.py")] * 10 + [("read", "app.py")] * 10)), {"loop": False})
        self.assertEqual(json.loads(self.check([("bash", "run-tests repo suite -- tests/test_x.py")] * 10)), {"loop": False})
        self.assertEqual(json.loads(self.check([("bash", "cd /work && pytest tests/test_x.py")] * 10)), {"loop": False})

    def test_only_the_last_twenty_calls_count(self):
        calls = [("bash", "look at the log")] * 6 + [("bash", f"step {i}") for i in range(20)]
        self.assertEqual(json.loads(self.check(calls)), {"loop": False})

    def test_all_names_the_first_call_at_which_it_would_have_fired(self):
        calls = [("bash", "one")] + [("bash", "look at the log")] * 9
        self.assertEqual(json.loads(self.check(calls, "--all"))["call"], 7)

    def test_after_looks_only_at_what_came_later(self):
        calls = [("bash", "look at the log")] * 6 + [("bash", "something else")] * 3
        self.assertEqual(json.loads(self.check(calls))["loop"], True)
        self.assertEqual(json.loads(self.check(calls, "--after", "6")), {"loop": False}, "the loop did not go on after the nudge")

    def test_plain_is_safe_to_paste_into_a_shell_line(self):
        calls = [("bash", 'Check "it"; rm -rf $HOME')] * 6
        self.assertEqual(self.check(calls, "--plain"), "6|6|check it rm -rf home")
        self.assertEqual(self.check(calls[:2], "--plain"), "")

    def test_a_log_that_is_not_there_is_no_loop(self):
        ran = subprocess.run([sys.executable, str(POD / "repeat-guard.py"), "/no/such/file"], capture_output=True, text=True)
        self.assertEqual((ran.returncode, json.loads(ran.stdout)), (0, {"loop": False}))

