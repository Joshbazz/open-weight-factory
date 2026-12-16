"""Every script the pod is sent, read for mistakes a paid session would otherwise be the first to find.

These do not run the scripts: most need a GPU, a model server or Linux's own process jail. They check that each
one parses, and that the kit sends what is there. Whether the jail holds and the model serves is checked on a pod
(tests/live/).
"""
import py_compile
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from openfactory.adapters.outbound import pod_kit
from openfactory.adapters.outbound.agent_programs import AGENT_PROGRAMS
from openfactory.adapters.outbound.engines import ENGINES
from tests.support import HARNESS

POD = HARNESS / "pod"


class ThePodScripts(unittest.TestCase):
    def test_every_shell_script_parses(self):
        scripts = sorted(POD.glob("*.sh"))
        self.assertGreater(len(scripts), 10)
        for script in scripts:
            with self.subTest(script=script.name):
                checked = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
                self.assertEqual((checked.returncode, checked.stderr), (0, ""))

    def test_no_default_value_holds_a_quote(self):
        # `${NAME:-the pod's model}` parses under `bash -n` and is a bad substitution when the line runs: the DEMO
        # session's first setup stopped there, 13 minutes into a rented machine
        for script in sorted(POD.glob("*.sh")):
            with self.subTest(script=script.name):
                self.assertEqual(re.findall(r"\$\{\w+(?:\[\d+\])?:-[^}\n]*['\"][^}\n]*\}", script.read_text()), [])

    def test_every_python_script_compiles(self):
        scripts = sorted(POD.glob("*.py"))
        self.assertGreater(len(scripts), 5)
        with tempfile.TemporaryDirectory() as tmp:
            for script in scripts:
                with self.subTest(script=script.name):
                    py_compile.compile(str(script), cfile=f"{tmp}/{script.name}c", doraise=True)

    def test_everything_the_kit_names_is_there(self):
        for name in pod_kit.SCRIPTS:
            self.assertTrue((POD / name).is_file(), f"the kit sends pod/{name}, which is not there")
        for source in pod_kit.TOOLS:
            self.assertTrue((HARNESS / source).is_file(), f"the kit sends {source}, which is not there")

    def test_the_jail_refuses_to_run_anything_without_a_port_and_a_command(self):
        """All of the jail a laptop can check: it needs Linux's Landlock and seccomp, which a Mac does not have."""
        ran = subprocess.run([sys.executable, str(POD / "jail.py"), "8000"], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 2)
        self.assertIn("jail.py PORT -- CMD", ran.stderr)


class ANewEngineOrAgentProgramIsOneMoreFileInTheKit(unittest.TestCase):
    """The shared pod scripts pick the engine and the agent program by name, so neither names one of its own."""

    def test_the_kit_carries_a_start_script_for_every_engine_but_the_one_session_up_builds(self):
        for name in ENGINES:
            if name != "llama":
                self.assertIn(f"serve-{name}.sh", pod_kit.SCRIPTS)

    def test_the_kit_carries_a_run_script_for_every_agent_program(self):
        for name in AGENT_PROGRAMS:
            self.assertIn("agent.sh" if name == "claude" else f"agent-{name}.sh", pod_kit.SCRIPTS)

    def test_the_step_that_starts_the_engine_names_no_engine(self):
        text = (POD / "session-up.sh").read_text()
        step = text[text.index("SERVER=${LAB_SERVER:-llama}"):text.index("# 6. nothing of Anthropic")]
        self.assertIn('bash "$KIT/serve-$SERVER.sh"', step)
        for engine in ("vllm", "sglang"):
            self.assertNotIn(engine, step)

    def test_the_scripts_that_set_up_and_serve_name_no_model(self):
        """A new model is one file in harness/models/ and nothing on the pod (12-04). No line of code in these
        scripts carries any model's name, its repos, or where its weights go; comments may tell the history."""
        from openfactory.adapters.outbound.models_folder import every_model
        its_own = set()
        for model in every_model().values():
            its_own |= {model.name, model.display}
            for facts in model.serving.values():
                its_own |= {str(value) for fact, value in facts.items()
                            if fact.endswith(("repo", "dir", "file")) and value}
        self.assertGreater(len(its_own), 12)
        scripts = ["session-up.sh", "model.sh", "restart-test.sh"] + sorted(p.name for p in POD.glob("serve*.sh")) \
            + sorted(p.name for p in POD.glob("install-*.sh"))
        self.assertGreaterEqual(len(scripts), 7)
        for script in scripts:
            code = "\n".join(line.split(" # ")[0] for line in (POD / script).read_text().splitlines()
                             if not line.lstrip().startswith("#"))
            with self.subTest(script=script):
                self.assertEqual(sorted(name for name in its_own if name in code), [])

    def test_a_packet_is_started_in_the_agent_program_it_names(self):
        text = (POD / "run-packet.sh").read_text()
        self.assertIn('[ -f "$B/tools/agent-$NAME.sh" ] && AGENT=agent-$NAME.sh', text)
        self.assertNotIn("agent-dsh.sh", text)

    def test_the_sampler_keeps_any_engines_own_metrics_and_drops_the_buckets(self):
        keep = re.search(r'if (re\.match\(r"[^"]+", line\) and "_bucket\{" not in line):', (POD / "sampler.sh").read_text()).group(1)
        kept = lambda line: bool(eval(keep, {"re": re, "line": line}))
        self.assertEqual([kept(line) for line in ("vllm:num_requests_running 3", "sglang:gen_throughput 96.4", "llamacpp:tokens_predicted_total 9",
                                                   'vllm:e2e_bucket{le="1"} 4', "process_cpu_seconds_total 12", "# HELP vllm:x y")],
                         [True, True, True, False, False, False])


class TheEngineStartsEarlyWhenTheVersionSaysSo(unittest.TestCase):
    """LAB_SERVER_EARLY=1 (v7): session-up.sh starts the engine in the background once its install is done, and the
    engine step only waits for its exit code. Run here on the two pieces of session-up.sh that do it, with /root
    moved into a temporary folder and a stand-in engine whose start says a line and exits."""

    def run_setup(self, early: str, engine_exit: int) -> tuple[subprocess.CompletedProcess, Path]:
        text = (POD / "session-up.sh").read_text()
        start = text[text.index("ENGINE=${LAB_SERVER:-llama}"):text.index('if [ -z "${LAB_SIM:-}" ]')]
        step = text[text.index("SERVER=${LAB_SERVER:-llama}"):text.index("# 6. nothing of Anthropic")]
        root = Path(tempfile.mkdtemp())
        kit, shims = root / "kit", root / "shims"
        kit.mkdir(); shims.mkdir()
        (kit / "serve-fake.sh").write_text(f'echo "fake serving $1 slots"; echo "--max-num-seqs $1" > {root}/fake.args; exit {engine_exit}\n')
        (root / "fake-install.log").write_text("PREFETCH DONE 2026-12-01T18:50:30Z\n")
        (shims / "setsid").write_text('#!/bin/sh\nexec "$@"\n'); (shims / "setsid").chmod(0o755)   # macOS has none
        script = f"KIT={kit}\n{start}\n{step}\necho REACHED THE END\n".replace("/root/", f"{root}/")
        env = {"PATH": f"{shims}:/usr/bin:/bin", "LAB_SERVER": "fake", "LAB_SERVER_EARLY": early, "LAB_SLOTS": "8"}
        return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60), root

    def test_the_engine_starts_in_the_background_and_its_step_shows_what_it_said(self):
        done, root = self.run_setup("1", 0)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("== fake: starting in the background", done.stdout)
        self.assertIn("fake serving 8 slots", done.stdout)
        self.assertIn("REACHED THE END", done.stdout)
        self.assertEqual((root / "fake-start.rc").read_text().strip(), "0")

    def test_an_engine_that_did_not_start_fails_its_step(self):
        done, _ = self.run_setup("1", 3)
        self.assertEqual(done.returncode, 1)
        self.assertIn("!! fake did not start", done.stdout)
        self.assertNotIn("REACHED THE END", done.stdout)

    def test_without_the_setting_the_engine_starts_in_its_step_as_before(self):
        done, root = self.run_setup("0", 0)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("starting in the background", done.stdout)
        self.assertIn("fake serving 8 slots", done.stdout)
        self.assertFalse((root / "fake-start.rc").exists())
