"""Use case: make a fresh pod ready to run rounds.

    kit -> wait for ssh -> send the kit -> start session-up.sh -> send the other tickets' bases
        -> wait until the suites can run -> add the bases, show the pod's suite run matches docker's (all at once)
        -> wait for the model server -> start the sampler

Since 12-01 the bases and the suite checks go while session-up.sh is still installing and starting the model
server. S46 did them after it, one ticket at a time: 9 of its 23 minutes of setup.

It replaces three `lab.py` commands and the shell script that strung them together (bin/session.sh). Renting the
pod is not here: that is a person's decision, with a price.
"""
from __future__ import annotations

import json
import shlex
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional, Sequence

from ..domain.records import EngineCache, EngineOnPod, Kit, PodReady, Ticket
from ..ports import Checker, Kits, PodHost

POLL_S, POLLS = 15, 120                 # session-up.sh is given half an hour: it downloads a model
SETUP_LOG = "/root/session-up.log"
SUITES_READY, SESSION_UP = "== suites ready", "SESSION UP"
BASES_WAITING = "/root/bases"            # where other tickets' bases wait until the builder exists
CACHE_ON_POD, CACHE_COMING = "/root/engine-cache.tgz", "/root/engine-cache.coming"   # serve-<engine>.sh reads both
MODEL_ON_POD, END_OF_FILE = "/root/kit/model.env", "END-OF-MODEL-FILE"   # every pod script reads it
SSH_TRIES, SSH_WAIT_S = 8, 10
START_THE_SAMPLER = "setsid nohup bash /root/kit/sampler.sh 5 > /dev/null 2>&1 < /dev/null & true"


class PodNotReady(Exception):
    pass


def prepare_pod(tickets: Sequence[Ticket], pod: PodHost, kits: Kits, checker: Checker, pod_env: dict[str, str],
                engine: EngineOnPod, sleep: Callable[[float], None], say: Callable[[str], None] = lambda line: None,
                home: str = "/home/builder", cache: Optional[EngineCache] = None,
                keep_logs_in: Optional[str] = None, model_file: str = "") -> PodReady:
    """`tickets[0]` sets up the pod; any others are added to it and must share its factory snapshot and suite.
    `pod_env` is the harness version's pod settings: which model, which server, how many slots.
    `engine` says where that server's files are on the pod. `model_file` is the model's facts for that engine, as
    the pod's scripts read them: the pod names no model of its own, so its setup stops without it. When setup
    fails after the pod answered, its logs are
    copied to `keep_logs_in` before the failure is raised: whoever stops the pod next takes them with it (S47's
    second machine said its model server did not start, and nothing kept the log of why)."""
    kit = kits.build(tickets[0])
    others = [(ticket, kits.build(ticket)) for ticket in tickets[1:]]
    wait_for_ssh(pod, sleep)
    try:
        return set_up(tickets, others, kit, pod, checker, pod_env, engine, sleep, say, home, cache, model_file)
    except Exception as failure:
        if keep_logs_in:
            kept = keep_setup_logs(pod, engine, keep_logs_in)
            say(f"setup failed; the pod's logs kept in {keep_logs_in}: {', '.join(kept) or 'none could be copied'}")
            if isinstance(failure, PodNotReady):
                raise PodNotReady(f"{failure} (the pod's logs: {keep_logs_in})") from failure
        raise


def keep_setup_logs(pod: PodHost, engine: EngineOnPod, folder: str) -> list[str]:
    """Copy every setup log the pod has into `folder`. -> the names copied. A log that is not there is skipped."""
    kept = []
    for path in (SETUP_LOG, engine.install_log, engine.log, engine.args_file):
        if not path:
            continue
        name = path.rsplit("/", 1)[-1]
        try:
            pod.pull(path, f"{folder}/{name}")
            kept.append(name)
        except Exception:
            pass
    return kept


def set_up(tickets, others, kit, pod: PodHost, checker: Checker, pod_env: dict[str, str], engine: EngineOnPod,
           sleep, say, home: str, cache: Optional[EngineCache], model_file: str = "") -> PodReady:
    send_kit(pod, kit, engine, model_file)
    sending_a_cache = bool(cache and cache.have_one and engine.cache_dirs)
    if sending_a_cache:
        pod.run(f"touch {CACHE_COMING}")            # the server's start waits for it, a few minutes at most
    start_session_up(pod, pod_env, engine, sleep)
    if sending_a_cache:
        send_engine_cache(pod, cache)
    for ticket, its_kit in others:
        send_base(pod, its_kit, ticket)

    polls = wait_for_setup(pod, SUITES_READY, sleep, say)
    for ticket, its_kit in others:
        add_base(pod, its_kit, ticket, home)
    for its_kit in [kit] + [k for _, k in others]:
        add_other_repos(pod, its_kit, say)
    suite_on_pod = check_every_suite(checker, tickets)
    polls += wait_for_setup(pod, SESSION_UP, sleep, say)
    if pod.run(f'grep -q "SESSION UP" {SETUP_LOG}', check=False).returncode:
        raise PodNotReady("session-up.sh did not finish: no SESSION UP in its log")

    if cache and engine.cache_dirs:
        keep_engine_cache(pod, engine, cache)
    # Show how the model server was started, then leave the GPU and memory sampler running.
    pod.run(f"cat {engine.args_file} | cut -c1-200; {START_THE_SAMPLER}")
    return PodReady(kit=kit, setup_polls=polls, suite_on_pod=suite_on_pod)


def send_engine_cache(pod: PodHost, cache: EngineCache) -> None:
    """The engine's compile cache from an earlier pod, sent while the engine installs. It lands under another name
    first, so the server's start never unpacks half a file."""
    pod.push(cache.on_this_machine, f"{CACHE_ON_POD}.part")
    pod.run(f"mv {CACHE_ON_POD}.part {CACHE_ON_POD}")


def keep_engine_cache(pod: PodHost, engine: EngineOnPod, cache: EngineCache) -> None:
    """When this start compiled afresh (no cache, or one that no longer fits), bring its cache back for next time."""
    compiled = pod.run(engine.compiled_afresh, check=False).returncode == 0
    if cache.have_one and not compiled:
        return
    folders = " ".join(engine.cache_dirs)
    pod.run(f"tar czf /root/engine-cache-out.tgz -C / {folders} 2>/dev/null; true")
    pod.pull("/root/engine-cache-out.tgz", cache.on_this_machine)


def check_every_suite(checker: Checker, tickets: Sequence[Ticket]) -> dict[str, bool]:
    """Per ticket: does the pod run its bare base suite as docker does? All tickets at once, each on its own thread.
    Each check is a suite run on the pod and nearly all waiting; S46 ran eight in a row, 7 minutes."""
    with ThreadPoolExecutor(max_workers=max(1, len(tickets))) as pool:
        answers = list(pool.map(checker.pod_matches_docker, tickets))
    return {ticket.id: answer for ticket, answer in zip(tickets, answers)}


def wait_for_ssh(pod: PodHost, sleep) -> None:
    for _ in range(SSH_TRIES):
        if pod.run("true", check=False).returncode == 0:
            return
        sleep(SSH_WAIT_S)
    raise PodNotReady("the pod did not answer over ssh")


def send_kit(pod: PodHost, kit: Kit, engine: EngineOnPod, model_file: str = "") -> None:
    """Every file of the kit but another engine's own, and the model's facts beside them."""
    pod.run("rm -rf /root/kit && mkdir -p /root/kit /root/packets")
    for path in kit.files_for(engine.name):
        pod.push(path, "/root/kit/")
    if model_file:
        pod.run(f"cat > {MODEL_ON_POD} <<'{END_OF_FILE}'\n{model_file}{END_OF_FILE}")


def run_session_up(pod: PodHost, pod_env: dict[str, str], engine: EngineOnPod, sleep, say) -> int:
    """Start session-up.sh and wait until it says SESSION UP. -> how many times it was asked."""
    start_session_up(pod, pod_env, engine, sleep)
    polls = wait_for_setup(pod, SESSION_UP, sleep, say)
    if pod.run(f'grep -q "SESSION UP" {SETUP_LOG}', check=False).returncode:
        raise PodNotReady("session-up.sh did not finish: no SESSION UP in its log")
    return polls


def start_session_up(pod: PodHost, pod_env: dict[str, str], engine: EngineOnPod, sleep) -> None:
    """session-up.sh installs everything and starts the model server. It runs detached, and prints one `== step`
    line as it goes, a `!!` line if a step fails, and `SESSION UP` at the end."""
    settings = " ".join(f"{k}={shlex.quote(str(v))}" for k, v in pod_env.items())
    # Logs left by an earlier setup on this pod would be read as this one's.
    left_over = " ".join(file for file in (engine.install_log, SETUP_LOG) if file)
    pod.run(f"rm -f {left_over}; true")
    pod.start(f"cd /root && {settings} setsid nohup bash /root/kit/session-up.sh "
              f"> {SETUP_LOG} 2>&1 < /dev/null & sleep 2")
    sleep(10)


def wait_for_setup(pod: PodHost, until: str, sleep, say) -> int:
    """Read session-up.sh's progress every fifteen seconds until its log has a line starting `until`, or it is up.
    -> how many times it was asked. Half an hour in all, whatever it waits for."""
    # The last step line of its log, the GPU memory in use, whether the awaited line is anywhere in the log, and
    # whether the script is still running: one that has gone without saying it is up will never say it (S51).
    # (`[b]ash`: the shell that runs this very line has the pattern in its own command line, and must not match.)
    read_progress = (f'touch /root/heartbeat; grep "^==\\|^!!" {SETUP_LOG} | tail -1 | cut -c1-120; '
                     "nvidia-smi --query-gpu=memory.used --format=csv,noheader; "
                     f'grep -q "^{until}\\|SESSION UP" {SETUP_LOG} && echo REACHED; '
                     'pgrep -f "[b]ash /root/kit/session-up.sh" > /dev/null || echo EXITED')
    for n in range(1, POLLS + 1):
        said = pod.run(read_progress, check=False).stdout
        marks = [mark for mark in ("REACHED", "EXITED") if mark in said.splitlines()]
        line = "|".join(part for part in said.strip("\n").split("\n") if part not in ("REACHED", "EXITED")) + "|"
        say(f"session-up: {line}")
        if line.startswith("!!") or "did not start" in line:
            raise PodNotReady(f"session-up.sh failed: {line}")
        if "REACHED" in marks or SESSION_UP in line:
            return n
        if "EXITED" in marks:
            last = pod.run(f"tail -5 {SETUP_LOG} | cut -c1-300", check=False).stdout.strip()
            raise PodNotReady(f"session-up.sh is no longer running and never said SESSION UP; "
                              f"last step: {line} its log ends: {last}")
        sleep(POLL_S)
    return n


def send_base(pod: PodHost, kit: Kit, ticket: Ticket) -> None:
    """Another ticket's base, sent while session-up.sh runs: it waits in /root/bases until the builder exists.
    Tools, profiles and test dependencies are shared, so the two tickets must have the same factory snapshot and
    suite (S39: two tickets on one pod)."""
    on_pod = json.loads(pod.run("cat /root/kit/kit.json").stdout)
    if (on_pod["factory"], on_pod["suite"]) != (kit.factory, ticket.suite):
        raise PodNotReady(f"the pod's kit is {on_pod['factory']}/{on_pod['suite']}, "
                          f"{ticket.id} needs {kit.factory}/{ticket.suite}")
    waiting = f"{BASES_WAITING}/{ticket.base[:12]}"
    pod.run(f"rm -rf {waiting} && mkdir -p {waiting}")
    pod.push(kit.repo_archive, f"{waiting}/")


def add_other_repos(pod: PodHost, kit: Kit, say) -> None:
    """A multi-repo ticket's other repos (12-01): each one's archive and private dependencies go to the pod, and
    pod/repo-up.sh puts the repo at its base beside the first and makes its suites' venvs. Run after the builder
    exists; a one-repo kit has none, so nothing happens."""
    for other in kit.others:
        folder = f"{BASES_WAITING}/repos/{other.repo}-{other.base[:12]}"
        pod.run(f"rm -rf {folder} && mkdir -p {folder}")
        for archive in (other.archive, *other.pydeps):
            pod.push(archive, f"{folder}/")
        done = pod.run(f"/root/kit/repo-up.sh {other.repo} {other.base} {folder}", check=False)
        if done.returncode or f"REPO UP {other.repo}" not in done.stdout:
            said = (done.stdout + done.stderr)[-400:]
            raise PodNotReady(f"{other.repo} at {other.base[:12]} did not come up: {said}")
        say(f"repo-up: {other.repo} {other.base[:12]}")


def add_base(pod: PodHost, kit: Kit, ticket: Ticket, home: str) -> None:
    """The pod's copy of the repo holds one ticket's base. This fetches another ticket's base, sent earlier by
    send_base, into it as branch base-<sha12>."""
    # The archive moves under the builder's home: the builder cannot read /root.
    short, repo = ticket.base[:12], ticket.repo
    extra = f"{home}/src/extra-{short}"
    archive = f"{BASES_WAITING}/{short}/{repo}.git.tgz"
    pod.run(f"rm -rf {extra} && mkdir -p {extra} && mv {archive} {extra}/")

    # Unpack it, fetch its base into the pod's repo as a branch, and ask the repo for that commit by name.
    git = f"runuser -u builder -- env HOME={home} git -C {home}/src/{repo}.git"
    unpack = f"cd {extra} && tar -xzf {repo}.git.tgz && rm {repo}.git.tgz && chown -R builder:builder {extra}"
    fetch = f"{git} fetch -q {extra}/{repo}.git base:refs/heads/base-{short}"
    confirm = f"{git} rev-parse --verify -q {ticket.base}^{{commit}}"
    done = pod.run(f"{unpack} && {fetch} && {confirm}", check=False)
    if done.returncode or not done.stdout.strip().endswith(ticket.base):
        raise PodNotReady(f"{ticket.id}'s base {ticket.base} did not reach the pod: {done.stderr[-300:]}")
