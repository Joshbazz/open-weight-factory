"""Preparing a pod, against a pod that records what it is told."""
import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from openfactory.adapters.outbound.engines import SGLANG, VLLM
from openfactory.application.prepare_pod import (PodNotReady, add_base, check_every_suite, prepare_pod, run_session_up, send_base,
                                                 wait_for_ssh)
from openfactory.domain.records import EngineCache, Kit
from tests.support import FakePod, HARNESS, TICKETS


class PreparingAPod(unittest.TestCase):
    """The prepare-pod use case, against a pod that records what it is told."""

    T, V = "DEMO-001", "qwen3.8-27b.v1"
    POD_ENV = json.loads((HARNESS / "versions" / "qwen3.8-27b.v1.json").read_text())["pod_env"]

    def kit(self, tmp, factory="snap-1"):
        (Path(tmp) / "kit").mkdir(exist_ok=True)
        for name in ("kit.json", "run-packet.sh", "repo.git.tgz"):
            (Path(tmp) / "kit" / name).write_text("x")
        return Kit(str(Path(tmp) / "kit"), tuple(str(Path(tmp) / "kit" / n) for n in ("kit.json", "run-packet.sh", "repo.git.tgz")),
                   str(Path(tmp) / "kit" / "repo.git.tgz"), factory)

    def test_the_steps_in_order_and_what_comes_back(self):
        ticket = TICKETS.ticket(self.T)
        pod = FakePod(answers=[("session-up.log | tail", ["== packages ok\n1 MiB\n", "== suites ready\n1 MiB\nREACHED\n", "== model ready\n9000 MiB\n",
                                                          "== SESSION UP\n61000 MiB\nREACHED\n"])])
        with tempfile.TemporaryDirectory() as tmp:
            kit = self.kit(tmp)

            class OneKit:
                def build(self, t):
                    return kit

            class Checker:
                def pod_matches_docker(self, t):
                    return True

            said = []
            ready = prepare_pod([ticket], pod, OneKit(), Checker(), self.POD_ENV, VLLM, sleep=lambda s: None, say=said.append)
        self.assertEqual((ready.setup_polls, ready.suite_on_pod), (4, {self.T: True}), "two reads to suites ready, two more to up")
        self.assertEqual(said[-1], "session-up: == SESSION UP|61000 MiB|")
        told = [c[1] if c[0] != "push" else f"push {c[1]}" for c in pod.calls]
        self.assertEqual(told[:5], ["true", "rm -rf /root/kit && mkdir -p /root/kit /root/packets", "push kit.json", "push run-packet.sh", "push repo.git.tgz"])
        self.assertEqual(told[5], "rm -f /root/vllm-install.log /root/session-up.log; true")
        self.assertEqual(pod.calls[6][0], "start")
        self.assertTrue(told[-1].endswith("sampler.sh 5 > /dev/null 2>&1 < /dev/null & true"))

    def test_a_failed_setup_step_stops_it(self):
        pod = FakePod(answers=[("session-up.log | tail", ["!! vllm did not start\n0 MiB\n"])])
        with self.assertRaisesRegex(PodNotReady, "session-up.sh failed: !! vllm did not start"):
            run_session_up(pod, self.POD_ENV, VLLM, sleep=lambda s: None, say=lambda line: None)

    def test_a_second_tickets_base_is_sent_to_wait_then_fetched_into_the_pods_repo_under_its_own_branch(self):
        ticket = TICKETS.ticket(self.T)
        pod = FakePod(answers=[("cat /root/kit/kit.json", json.dumps({"factory": "snap-1", "suite": ticket.suite})), ("rev-parse --verify", ticket.base + "\n")])
        with tempfile.TemporaryDirectory() as tmp:
            send_base(pod, self.kit(tmp), ticket)
            add_base(pod, self.kit(tmp), ticket, "/home/builder")
        short = ticket.base[:12]
        self.assertEqual(pod.calls[1], ("run", f"rm -rf /root/bases/{short} && mkdir -p /root/bases/{short}"))
        self.assertEqual(pod.calls[2], ("push", "repo.git.tgz", f"/root/bases/{short}/"))
        self.assertEqual(pod.calls[3], ("run", f"rm -rf /home/builder/src/extra-{short} && mkdir -p /home/builder/src/extra-{short} && "
                                               f"mv /root/bases/{short}/bookshelf.git.tgz /home/builder/src/extra-{short}/"))
        self.assertIn(f"fetch -q /home/builder/src/extra-{short}/bookshelf.git base:refs/heads/base-{short}", pod.calls[4][1])
        self.assertIn(f"rev-parse --verify -q {ticket.base}^{{commit}}", pod.calls[4][1])

    def test_session_up_is_started_detached_with_the_versions_pod_settings(self):
        pod = FakePod(answers=[("session-up.log | tail", ["== SESSION UP\n"])])
        run_session_up(pod, self.POD_ENV, VLLM, sleep=lambda s: None, say=lambda line: None)
        self.assertEqual(pod.calls[1], ("start", "cd /root && LAB_SERVER=vllm LAB_MTP=1 LAB_HARNESS=dsh LAB_SLOTS=8 LAB_CTX=262144 LAB_DSH_CTX=262144 "
                                                 "LAB_VLLM_EFFORT=medium LAB_WATCHDOG_S=1500 setsid nohup bash /root/kit/session-up.sh > /root/session-up.log 2>&1 < /dev/null & sleep 2"))

    def test_a_second_ticket_with_another_factory_snapshot_is_refused(self):
        pod = FakePod(answers=[("cat /root/kit/kit.json", json.dumps({"factory": "snap-1", "suite": "factory"}))])
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(PodNotReady, "the pod's kit is snap-1/factory"):
            send_base(pod, self.kit(tmp, factory="snap-2"), TICKETS.ticket(self.T))


class AFailedSetup(unittest.TestCase):
    """S47's second machine: setup said its model server did not start, the pod was stopped, and the logs went with it."""

    def failing(self, tmp, keep):
        pod = FakePod(answers=[("session-up.log | tail", ["!! vllm did not start\n0 MiB\n"])])
        kit = PreparingAPod.kit(PreparingAPod(), tmp)
        kits = type("Kits", (), {"build": lambda self, t: kit})()
        with self.assertRaises(PodNotReady) as refused:
            prepare_pod([TICKETS.ticket(PreparingAPod.T)], pod, kits, None, PreparingAPod.POD_ENV, VLLM,
                        sleep=lambda s: None, keep_logs_in=keep)
        return pod, str(refused.exception)

    def test_its_logs_are_copied_here_before_the_failure_is_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            pod, why = self.failing(tmp, f"{tmp}/failed-setup")
        pulled = [c[1:] for c in pod.calls if c[0] == "pull"]
        self.assertEqual(pulled, [("/root/session-up.log", "session-up.log"), ("/root/vllm-install.log", "vllm-install.log"),
                                  ("/root/vllm.log", "vllm.log"), ("/root/vllm.args", "vllm.args")])
        self.assertIn("session-up.sh failed: !! vllm did not start", why)
        self.assertIn("failed-setup", why, "the failure says where its logs are")

    def test_without_a_folder_nothing_is_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            pod, _ = self.failing(tmp, None)
        self.assertFalse([c for c in pod.calls if c[0] == "pull"])

    def test_a_log_that_cannot_be_copied_does_not_hide_the_failure(self):
        class NoPull(FakePod):
            def pull(self, src, dest):
                raise RuntimeError("scp: No such file")
        pod = NoPull(answers=[("session-up.log | tail", ["!! vllm did not start\n0 MiB\n"])])
        with tempfile.TemporaryDirectory() as tmp:
            kit = PreparingAPod.kit(PreparingAPod(), tmp)
            kits = type("Kits", (), {"build": lambda self, t: kit})()
            with self.assertRaisesRegex(PodNotReady, "vllm did not start"):
                prepare_pod([TICKETS.ticket(PreparingAPod.T)], pod, kits, None, PreparingAPod.POD_ENV, VLLM,
                            sleep=lambda s: None, keep_logs_in=f"{tmp}/x")


class Pod:
    """A pod whose answers a test scripts: `says(command)` gives (return code, stdout, stderr)."""

    def __init__(self, says=lambda command: (0, "", "")):
        self.says, self.calls, self.unchecked = says, [], []

    def run(self, command, check=True, timeout=300):
        self.calls.append(command)
        if not check:
            self.unchecked.append(command)
        code, out, err = self.says(command)
        if code and check:
            raise RuntimeError(f"the pod refused: {command}")
        return subprocess.CompletedProcess(command, code, stdout=out, stderr=err)

    def start(self, command):
        self.calls.append(command)

    def push(self, src, dest):
        self.calls.append(f"push {Path(src).name} {dest}")


class WaitingForThePod(unittest.TestCase):
    def test_it_asks_until_ssh_answers_ten_seconds_apart(self):
        tries, slept = iter([1, 1, 0]), []
        pod = Pod(lambda command: (next(tries), "", ""))
        wait_for_ssh(pod, slept.append)
        self.assertEqual((pod.calls, pod.unchecked, slept), (["true"] * 3, ["true"] * 3, [10, 10]))

    def test_it_gives_up_after_eight_tries(self):
        pod, slept = Pod(lambda command: (255, "", "")), []
        with self.assertRaisesRegex(PodNotReady, "did not answer over ssh"):
            wait_for_ssh(pod, slept.append)
        self.assertEqual((len(pod.calls), slept), (8, [10] * 8))


class WatchingSetup(unittest.TestCase):
    ENV = {"LAB_SERVER": "vllm", "LAB_NOTE": "two words"}

    def setup_says(self, lines, finished=True):
        lines = iter(lines)
        return lambda command: ((0, next(lines), "") if "tail -1" in command else (0 if finished else 1, "", "") if "grep -q" in command else (0, "", ""))

    def test_it_asks_every_fifteen_seconds_until_setup_says_it_is_up(self):
        pod, slept, said = Pod(self.setup_says(["== packages\n1 MiB\n", "== model\n9 MiB\n", "== SESSION UP\n61000 MiB\n"])), [], []
        self.assertEqual(run_session_up(pod, self.ENV, VLLM, slept.append, said.append), 3)
        self.assertEqual(slept, [10, 15, 15], "ten seconds for it to start, then fifteen between reads")
        self.assertEqual(said, ["session-up: == packages|1 MiB|", "session-up: == model|9 MiB|", "session-up: == SESSION UP|61000 MiB|"])
        self.assertIn("LAB_SERVER=vllm LAB_NOTE='two words' setsid nohup bash /root/kit/session-up.sh", pod.calls[1])
        self.assertEqual(len(pod.unchecked), 4, "a read that finds nothing yet, and the last look, must not stop the setup")

    def test_a_step_that_fails_stops_it_at_once(self):
        for line in ("!! pip failed\n0 MiB\n", "== vllm did not start\n0 MiB\n"):
            pod, slept = Pod(self.setup_says(["== packages\n", line, "== never read\n"])), []
            with self.subTest(line=line), self.assertRaisesRegex(PodNotReady, "session-up.sh failed: " + line.split("\n")[0]):
                run_session_up(pod, self.ENV, VLLM, slept.append, lambda line: None)
            self.assertEqual(slept, [10, 15])

    def test_a_setup_script_that_is_gone_without_saying_up_stops_it_at_once(self):
        """S51: a bad substitution ended session-up.sh with no `!!` line; the laptop read its last step for nine
        minutes of a rented machine."""
        dead = "== suites ready\n0 MiB\nEXITED\n"
        lines = iter(["== packages\n0 MiB\n", dead, "== never read\n"])
        says = lambda command: ((0, next(lines), "") if "tail -1" in command else
                                (0, "line 168: bad substitution\n", "") if "tail -5" in command else (0, "", ""))
        pod, slept = Pod(says), []
        with self.assertRaisesRegex(PodNotReady, r"session-up.sh is no longer running and never said SESSION UP.*"
                                                 r"last step: == suites ready.*line 168: bad substitution"):
            run_session_up(pod, self.ENV, VLLM, slept.append, lambda line: None)
        self.assertEqual(slept, [10, 15])
        self.assertIn('pgrep -f "[b]ash /root/kit/session-up.sh" > /dev/null || echo EXITED',
                      next(c for c in pod.calls if "tail -1" in c))

    def test_a_script_that_ended_having_said_up_is_up(self):
        pod = Pod(self.setup_says(["== SESSION UP\n61000 MiB\nREACHED\nEXITED\n"]))
        said = []
        self.assertEqual(run_session_up(pod, self.ENV, VLLM, lambda s: None, said.append), 1)
        self.assertEqual(said, ["session-up: == SESSION UP|61000 MiB|"])

    def test_setup_is_given_half_an_hour_and_no_longer(self):
        pod, slept = Pod(self.setup_says(["== still downloading\n"] * 500, finished=False)), []
        with self.assertRaisesRegex(PodNotReady, "did not finish: no SESSION UP in its log"):
            run_session_up(pod, self.ENV, VLLM, slept.append, lambda line: None)
        self.assertEqual((sum("tail -1" in c for c in pod.calls), sum(slept)), (120, 10 + 120 * 15))

    def test_up_is_believed_only_when_the_log_says_so(self):
        pod = Pod(self.setup_says(["== SESSION UP\n"], finished=False))
        with self.assertRaisesRegex(PodNotReady, "did not finish"):
            run_session_up(pod, self.ENV, VLLM, lambda s: None, lambda line: None)


class ASecondTicketOnThePod(unittest.TestCase):
    T = TICKETS.ticket("DEMO-001")
    KIT = Kit("/kit", ("/kit/kit.json",), "/kit/repo.git.tgz", "snap-1")

    def pod(self, code=0, out=None, err=""):
        kit = json.dumps({"factory": "snap-1", "suite": self.T.suite})
        return Pod(lambda command: (0, kit, "") if "kit.json" in command else (code, self.T.base + "\n" if out is None else out, err) if "rev-parse" in command else (0, "", ""))

    def test_its_base_must_be_seen_on_the_pod_afterwards(self):
        add_base(self.pod(), self.KIT, self.T, "/home/builder")
        for name, pod in (("the fetch failed", self.pod(code=1, err="e" * 400 + "fatal: no such ref")), ("another commit answered", self.pod(out="0000\n")),
                          ("nothing answered", self.pod(out=""))):
            with self.subTest(name), self.assertRaisesRegex(PodNotReady, f"DEMO-001's base {self.T.base} did not reach the pod"):
                add_base(pod, self.KIT, self.T, "/home/builder")
        with self.assertRaises(PodNotReady) as refused:
            add_base(self.pod(code=1, err="e" * 400 + "fatal: no such ref"), self.KIT, self.T, "/home/builder")
        self.assertEqual(str(refused.exception).split("did not reach the pod: ")[1], "e" * 282 + "fatal: no such ref")

    def test_the_first_ticket_sets_the_pod_up_and_only_the_others_are_added(self):
        added, built = [], []

        class Kits:
            def build(_, ticket):
                built.append(ticket.id)
                return self.KIT

        class Checker:
            def pod_matches_docker(_, ticket):
                return ticket.id == "DEMO-001"

        other = replace(self.T, id="T-9999", base="f" * 40)
        kit = json.dumps({"factory": "snap-1", "suite": self.T.suite})
        pod = Pod(lambda command: (0, "== SESSION UP\n", "") if "tail -1" in command else (0, kit, "") if "kit.json" in command
                  else (0, "f" * 40 + "\n", "") if "rev-parse" in command else (0, "", ""))
        ready = prepare_pod([self.T, other], pod, Kits(), Checker(), {}, VLLM, lambda s: None)
        self.assertEqual((built, ready.suite_on_pod, ready.kit), (["DEMO-001", "T-9999"], {"DEMO-001": True, "T-9999": False}, self.KIT))
        self.assertEqual(sum("extra-" in c and c.startswith("rm -rf") for c in pod.calls), 1, "one base added: the second ticket's")
        self.assertIn(f"extra-{'f' * 12}", " ".join(pod.calls))


class AnotherEngine(unittest.TestCase):
    """Preparing a pod names no engine itself: it reads where the engine's files are from what it is handed."""

    def commands(self, engine):
        pod = Pod(lambda command: (0, "== SESSION UP\n", "") if "tail -1" in command else (0, "", ""))
        kit = Kit("/kit", ("/kit/kit.json",), "/kit/repo.git.tgz", "snap-1")
        kits = type("Kits", (), {"build": lambda self, ticket: kit})()
        checker = type("Checker", (), {"pod_matches_docker": lambda self, ticket: False})()
        prepare_pod([TICKETS.ticket("DEMO-001")], pod, kits, checker, {}, engine, lambda s: None)
        return pod.calls

    def test_each_engines_own_files_are_cleared_before_setup_and_shown_after_it(self):
        vllm, sglang = self.commands(VLLM), self.commands(SGLANG)
        self.assertIn("rm -f /root/vllm-install.log /root/session-up.log; true", vllm)
        self.assertIn("rm -f /root/session-up.log; true", sglang, "an engine with no install log of its own")
        self.assertTrue(vllm[-1].startswith("cat /root/vllm.args | cut -c1-200; setsid nohup bash /root/kit/sampler.sh 5"))
        self.assertTrue(sglang[-1].startswith("cat /root/sglang.args | cut -c1-200; setsid nohup bash /root/kit/sampler.sh 5"))
        self.assertEqual([c for c in sglang if "vllm" in c], [], "nothing of another engine is named")


class SetupWhileTheServerStarts(unittest.TestCase):
    """Since 12-01: bases go while session-up.sh runs, and the suite checks run all at once as soon as the suites
    can run, before the model server is up. S46 did both after, one at a time: 9 of its 23 minutes of setup."""

    T = TICKETS.ticket("DEMO-001")
    OTHER = replace(T, id="T-9999", base="f" * 40)

    def test_bases_are_sent_before_the_wait_and_checks_run_before_the_server_is_up(self):
        kit = Kit("/kit", ("/kit/kit.json",), "/kit/bookshelf.git.tgz", "snap-1")
        kits = type("Kits", (), {"build": lambda self, ticket: kit})()
        progress = iter(["== deps\n0 MiB\n", "== suites ready\n0 MiB\nREACHED\n", "== vllm\n30000 MiB\n", "== SESSION UP\n90000 MiB\nREACHED\n"])
        kit_json = json.dumps({"factory": "snap-1", "suite": self.T.suite})
        order = []

        def says(command):
            if "tail -1" in command:
                line = next(progress)
                order.append(line.split("\n")[0])
                return 0, line, ""
            return (0, kit_json, "") if "kit.json" in command else (0, "f" * 40 + "\n", "") if "rev-parse" in command else (0, "", "")

        class Checker:
            def pod_matches_docker(_, ticket):
                order.append(f"check {ticket.id}")
                return True

        pod = Pod(says)
        ready = prepare_pod([self.T, self.OTHER], pod, kits, Checker(), {}, VLLM, lambda s: None)
        pushed_base = next(i for i, c in enumerate(pod.calls) if c.startswith("push bookshelf.git.tgz /root/bases/"))
        first_read = next(i for i, c in enumerate(pod.calls) if "tail -1" in c)
        self.assertLess(pushed_base, first_read, "the other base is sent before setup is waited on")
        self.assertEqual(order[:2], ["== deps", "== suites ready"])
        self.assertEqual(sorted(order[2:4]), ["check DEMO-001", "check T-9999"], "both checks, before the server is up")
        self.assertEqual(order[4:], ["== vllm", "== SESSION UP"])
        self.assertEqual((ready.setup_polls, ready.suite_on_pod), (4, {"DEMO-001": True, "T-9999": True}))

    def test_the_checks_run_at_the_same_time(self):
        import threading
        both_in = threading.Barrier(2, timeout=5)

        class Checker:
            def pod_matches_docker(_, ticket):
                both_in.wait()            # raises BrokenBarrierError if the second never arrives alongside
                return ticket.id == "DEMO-001"

        self.assertEqual(check_every_suite(Checker(), [self.T, self.OTHER]), {"DEMO-001": True, "T-9999": False})


class OnlyThisEnginesFiles(unittest.TestCase):
    def test_another_engines_own_files_are_not_sent(self):
        kit = Kit("/kit", ("/kit/kit.json", "/kit/llama-server", "/kit/llama-server.COMMIT", "/kit/serve-vllm.sh"), "/kit/r.tgz", "snap-1",
                  one_engine_only=(("/kit/llama-server", "llama"), ("/kit/llama-server.COMMIT", "llama")))
        self.assertEqual(kit.files_for("vllm"), ("/kit/kit.json", "/kit/serve-vllm.sh"))
        self.assertEqual(kit.files_for("llama"), kit.to_send)
        pod = Pod()
        from openfactory.application.prepare_pod import send_kit
        send_kit(pod, kit, VLLM)
        self.assertEqual(pod.calls[1:], ["push kit.json /root/kit/", "push serve-vllm.sh /root/kit/"])

    def test_the_models_facts_go_beside_the_kit_as_the_one_file_every_pod_script_reads(self):
        """The pod names no model (12-04): which one it serves is this file, written from harness/models/."""
        kit = Kit("/kit", ("/kit/kit.json", "/kit/serve-vllm.sh"), "/kit/r.tgz", "snap-1")
        pod = Pod()
        from openfactory.application.prepare_pod import send_kit
        send_kit(pod, kit, VLLM, "MODEL_NAME=some-model\nMODEL_REPO=someone/some-model\n")
        self.assertEqual(pod.calls[1:3], ["push kit.json /root/kit/", "push serve-vllm.sh /root/kit/"])
        self.assertEqual(pod.calls[3], "cat > /root/kit/model.env <<'END-OF-MODEL-FILE'\nMODEL_NAME=some-model\n"
                                       "MODEL_REPO=someone/some-model\nEND-OF-MODEL-FILE")


class TheEnginesCompileCache(unittest.TestCase):
    """Since 12-01 a pod gets the compile cache an earlier pod made, while the engine installs, and a start that
    compiled afresh sends its cache back. S46 spent 58 s compiling."""

    T = TICKETS.ticket("DEMO-001")

    def run_it(self, cache, compiled):
        kit = Kit("/kit", ("/kit/kit.json",), "/kit/r.tgz", "snap-1")
        kits = type("Kits", (), {"build": lambda self, ticket: kit})()
        checker = type("Checker", (), {"pod_matches_docker": lambda self, ticket: True})()
        pod = FakePod(answers=[("session-up.log | tail", ["== SESSION UP\n90000 MiB\nREACHED\n"])])
        original_run = pod.run

        def run(command, check=True, timeout=300):
            if command == VLLM.compiled_afresh:
                pod.calls.append(("run", command))
                return subprocess.CompletedProcess(command, 0 if compiled else 1, stdout="", stderr="")
            return original_run(command, check, timeout)
        pod.run = run
        prepare_pod([self.T], pod, kits, checker, {}, VLLM, lambda s: None, cache=cache)
        return [c[1] if c[0] == "run" else " ".join(c) for c in pod.calls]

    def test_a_kept_cache_is_sent_after_setup_starts_and_not_brought_back_when_it_was_used(self):
        told = self.run_it(EngineCache("/laptop/v6.tgz", True), compiled=False)
        coming, started = told.index("touch /root/engine-cache.coming"), next(i for i, c in enumerate(told) if c.startswith("start "))
        pushed = told.index("push v6.tgz /root/engine-cache.tgz.part")
        self.assertLess(coming, started, "the server's start must know a cache is coming")
        self.assertLess(started, pushed, "sent while setup runs, not before it")
        self.assertEqual(told[pushed + 1], "mv /root/engine-cache.tgz.part /root/engine-cache.tgz")
        self.assertFalse(any(c.startswith("pull ") for c in told))

    def test_a_start_that_compiled_brings_its_cache_back(self):
        for cache in (EngineCache("/laptop/v6.tgz", False), EngineCache("/laptop/v6.tgz", True)):
            with self.subTest(have_one=cache.have_one):
                told = self.run_it(cache, compiled=True)
                self.assertIn("tar czf /root/engine-cache-out.tgz -C / root/.cache/vllm root/.triton 2>/dev/null; true", told)
                self.assertIn("pull /root/engine-cache-out.tgz v6.tgz", told)
                self.assertEqual("touch /root/engine-cache.coming" in told, cache.have_one)

    def test_an_engine_that_keeps_nothing_is_sent_nothing(self):
        told = self.run_it(EngineCache("/laptop/v6.tgz", True), compiled=True)
        sglang_told = []
        kit = Kit("/kit", ("/kit/kit.json",), "/kit/r.tgz", "snap-1")
        pod = FakePod(answers=[("session-up.log | tail", ["== SESSION UP\nREACHED\n"])])
        prepare_pod([self.T], pod, type("K", (), {"build": lambda s, t: kit})(), type("C", (), {"pod_matches_docker": lambda s, t: True})(), {}, SGLANG,
                    lambda s: None, cache=EngineCache("/laptop/v6.tgz", True))
        self.assertFalse(any("engine-cache" in str(c) for c in pod.calls))
        self.assertTrue(told)
