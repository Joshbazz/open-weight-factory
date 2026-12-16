"""The composition root: the one place that knows which adapter stands behind which port.

Every way in (the command line today; an MCP server or anything else later) gets its ports from here, so two
entry points can never wire the application differently.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from .adapters.outbound.cases_git import GitCases
from .adapters.outbound.agent_programs import DSH, AgentProgram, agent_of
from .adapters.outbound.engines import engine_of
from .adapters.outbound import factory_code
from .adapters.outbound.evidence_folder import EvidenceFolder
from .adapters.outbound.git_history import GitHistory, ReposHistory
from .adapters.outbound.git_workspace import GitWorkspace, ReposWorkspace, TicketWorkspaces
from .adapters.outbound.repos_checker import ReposChecker, RuffCi
from .adapters.outbound.judge_claude import ClaudeJudge
from .adapters.outbound.laptop_power import MacLaptop
from .adapters.outbound.judge_panel import JudgePanel
from .adapters.outbound.machines_folder import machine_spec
from .adapters.outbound.models_folder import model_of, pod_file
from .adapters.outbound.planner_claude import ClaudePlanner
from .adapters.outbound.pod_kit import KitBuilder
from .adapters.outbound.pod_packet import PacketWriter, PodConfig
from .adapters.outbound.pod_ssh import Beating, PodBuilder, SshPod
from .adapters.outbound.prompt_files import load_prompts
from .adapters.outbound.provider_runpod import RunpodProvider
from .adapters.outbound.replay import ReplayBuilder, ReplayChecker, ReplayJudge
from .adapters.outbound.run_folder import RunFolder
from .adapters.outbound.server_samples import ServerSamples
from .adapters.outbound.spec_claude import ClaudeSpecGrader, ClaudeSpecWriter
from .adapters.outbound.span_file import SpanFile
from .adapters.outbound.plain_suites import SuitesOfEachKind, checker_class
from .adapters.outbound.suites import Suites
from .adapters.outbound.tickets_folder import TicketsFolder
from .adapters.outbound.traced import Traced, TracedBuilder
from .adapters.outbound.who_answers import ClaudeModel, PodModel
from .application.job import Ports
from .domain.records import SERVED_AS, Change
from .settings import RoundSettings

HARNESS = Path(__file__).resolve().parents[1]
ROOT = HARNESS.parent


WORK = Path.home() / "open-weight-factory-work"


def placed(name: str, default) -> str:
    """Where one of this machine's folders is: the environment says (LAB_RUNS, LAB_REPO, LAB_CASES), else
    harness/places.json (a file of this machine's own, with the keys runs, repo and cases), else the default."""
    file = HARNESS / "places.json"
    kept = json.loads(file.read_text()) if file.exists() else {}
    return os.path.expanduser(str(os.environ.get(f"LAB_{name.upper()}") or kept.get(name) or default))


@dataclass(frozen=True)
class Places:
    """Where things are on this machine."""
    # Rounds in progress, outside every repo.
    runs: Path = Path(placed("runs", WORK / "runs"))
    # The repo tickets are built in. The default is where samples/make-repo.sh puts the sample repo.
    repo: Path = Path(placed("repo", WORK / "bookshelf"))
    # The folder of that repo its investigation cases are in (the spec writer's tests).
    cases: str = placed("cases", "evals/investigations")
    tickets: Path = ROOT / "tickets"
    golden: Path = ROOT / "evals" / "golden"
    versions: Path = HARNESS / "versions"

    def run(self, ticket_id: str, rep: str) -> Path:
        return self.runs / ticket_id / f"D-{rep}"

    def checkout(self, repo: str) -> Path:
        """The primary checkout of a repo: the one the lab builds in, or a sibling of it with the repo's name."""
        return self.repo if repo == self.repo.name else self.repo.parent / repo


def workspace_for(places: Places, ticket, work: Path):
    """The workspace a ticket's change is made in: one repo's git worktree, or one per repo for a ticket that
    writes several (12-01)."""
    if not ticket.multi:
        return GitWorkspace(places.repo, work)
    return ReposWorkspace({r.repo: places.checkout(r.repo) for r in ticket.repos}, work)


def run_name(ticket_id: str, rep: str) -> str:
    """T-12, 3 -> "t-12-d3": the prefix of every session id in that round."""
    return f"{ticket_id}-d{rep}".lower()


def version(places: Places, version_id: str) -> tuple[dict, RoundSettings]:
    """A harness version file, and the round's settings read from it."""
    file = places.versions / f"{version_id}.json"
    return json.loads(file.read_text()), RoundSettings.from_version(file)


def plan_name(version: dict, ticket_id: str) -> str:
    """The version file names the plan as "plans/<ticket>.s29.json"; the plan's name is "s29"."""
    file = Path(version["round_env"]["LAB_PLAN"].replace("<ticket>", ticket_id))
    return file.stem.removeprefix(ticket_id + ".")


# ----------------------------------------------------------------------------------------------------- tracing


def tracer(path: Path, store=None) -> SpanFile:
    """The audit trail for one command. With a run's store, each span's start and end is also a line on the
    round's timeline, which is what `status` reads."""
    return SpanFile(path, on_edge=store.mark if store is not None else None)


def command_trail(places: Places, command: str) -> SpanFile:
    """The audit trail of a command that has no run folder: <runs>/traces/<UTC time>-<command>.jsonl."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return tracer(places.runs / "traces" / f"{stamp}-{command}.jsonl")


def traced(ports: Ports, trail, agent: AgentProgram = DSH) -> Ports:
    """The same ports with every call across them made a span. No adapter knows it is being traced.
    `agent` is the agent program the sessions run in: its event log gives each session's steps."""
    checker_calls = ("suite", "own_check", "ci", "pod_matches_docker", "preflight")
    workspace_calls = ("join", "replace", "tidy", "factory_diff")
    return Ports(
        builder=TracedBuilder(ports.builder, trail, agent) if ports.builder is not None else None,
        checker=Traced(ports.checker, trail, "checker", checker_calls) if ports.checker is not None else None,
        judge=Traced(ports.judge, trail, "judge", ("judge",)) if ports.judge is not None else None,
        workspace=Traced(ports.workspace, trail, "workspace", workspace_calls),
        store=ports.store, notes=ports.notes, prompts=ports.prompts, tracer=trail)


# ------------------------------------------------------------------------------- the ports for each use case


def the_pods_model(places: Places) -> PodModel:
    """The open-weight model on this session's pod, under the name its server gives it."""
    pod = pod_if_any(places)
    if pod is None:
        raise ValueError("the open-weight model is on a pod, and no pod session is recorded: rent a machine and "
                         "`prepare-pod` it first")
    return PodModel(pod, os.environ.get("LAB_SERVED_MODEL", SERVED_AS), effort=the_sessions_model(places).claude_effort)


def the_sessions_model(places: Places):
    """The model this session's pod was prepared with: `prepare-pod` writes its harness version beside the pod's
    address. A session recorded before 2026-12-04 names none and was the first model."""
    session = json.loads((places.runs / "session.json").read_text())
    named = session.get("harness_version")
    return model_of(version(places, named)[0] if named else {})


def model_on_pod(its_version: dict) -> tuple:
    """The model a harness version builds with, and its facts for that version's engine as the pod's scripts read
    them. Refused here, before any pod time, when the model cannot run with the version's settings.
    -> (the model, the text of the pod's model file)"""
    model, engine = model_of(its_version), engine_of(its_version)
    pod_env = its_version.get("pod_env", {})
    refusal = model.refuses(pod_env.get("LAB_VLLM_EFFORT", ""))       # the server's default for every request
    if refusal:
        raise ValueError(refusal)
    return model, pod_file(model, engine.name, pod_env)


# Who can answer a judge's or a planner's session, by name: a function from the places to the model.
MODELS = {"claude": lambda places: ClaudeModel(),
          "open-weight": the_pods_model}
# Each judge and each planner by name: the adapter, and who answers for it. Today both are a `claude` session
# with one model or the other behind it; one that is not is one more adapter and one more line here.
JUDGES = {name: (ClaudeJudge, model) for name, model in MODELS.items()}
PLANNERS = {name: (ClaudePlanner, model) for name, model in MODELS.items()}


def named(what: str, known: dict, name: str):
    """The adapter of that name, or a refusal that says which names there are."""
    if name not in known:
        raise ValueError(f"no {what} named {name}: this harness knows {', '.join(sorted(known))}")
    return known[name]


def judges(places: Places, store: RunFolder, checker: Suites, trail, how_many: int = 1, who: str = "claude",
           notes: tuple[str, ...] = ()):
    """The judge of a round, by its name in JUDGES: the Opus verifier through `claude` today. A panel of them when
    the version asks for more than one; each seat after the first keeps its own logs (verifier-j2.jsonl, ...).
    A mixed panel would be wired here and nowhere else."""
    kind, its_model = named("judge", JUDGES, who)
    answers = its_model(places)
    seat = lambda number: kind(places.repo, places.runs / "grade", store.out, checker.base_suite,
                               places.tickets, traceparent=trail.traceparent,
                               seat="" if number == 1 else f"-j{number}", answers=answers, notes=notes)
    if how_many < 1:
        raise ValueError(f"a round needs at least one judge, and LAB_JUDGES is {how_many}")
    if how_many == 1:
        return seat(1)
    return JudgePanel([Traced(seat(number), trail, f"judge.seat{number}", ("judge",))
                       for number in range(1, how_many + 1)])


def ci_of(env: dict, cache: Path, places: Places, pod, ticket):
    """The CI third of the Checker, or None for a repo that has no pull-request CI to run here: a round of such
    a ticket is checked by its suite alone. A repo of the kit has none."""
    if not factory_code.profile(ticket).get("container", True):
        return None




def real_ports(places: Places, ticket, run: Path, name: str, version: dict, resume: bool = False,
               how_many_judges: int = 1, judge: str = "claude") -> Ports:
    """A real round: sessions on the pod, the suite on the pod or in docker, the Opus verifier through `claude`.
    Traced end to end: its spans go to <run>/out/trace.jsonl as it runs."""
    env = version["round_env"]
    store = RunFolder(run)
    workspace = workspace_for(places, ticket, run / "work")
    trail = tracer(store.out / "trace.jsonl", store)
    pod = SshPod.from_session(places.runs / "session.json")

    ci = ci_of(env, store.out / "ci-cache", places, pod, ticket)
    checker = checker_for(places, ticket, workspace, store.out, ci, pod, use_pod=env.get("LAB_GATE") == "pod")
    agent = agent_of(version)
    packets = PacketWriter(PodConfig(agent=agent.name))
    builder = PodBuilder(pod, packets, ticket, run, name, resume=resume, traceparent=trail.traceparent)
    judge = judges(places, store, checker, trail, how_many_judges, judge, notes=judge_notes(env))
    prompts = load_prompts(pitfalls=env.get("LAB_PITFALLS") or None)
    return traced(Ports(builder, checker, judge, workspace, store, store, prompts), trail, agent)


def checker_for(places: Places, ticket, workspace, out: Path, ci, pod, use_pod: bool = False):
    """The Checker of a round. A ticket that writes several repos (12-01) gets one Suites per repo, each with its
    repo's own workspace and its own out folder (the first repo's is the round's), and each repo's own CI: the
    first repo's CI given here for the first, ruff for an agent repo, none for a repo that has no CI."""
    if not ticket.multi:
        return checker_class(ticket)(workspace, out, places.runs, ci, pod, use_pod=use_pod)
    profiles = json.loads((factory_code.snapshot(ticket) / "profiles.json").read_text())
    checkers, cis = {}, {}
    for number, r in enumerate(ticket.repos):
        own_out = out if number == 0 else out / "repos" / r.repo
        checkers[r.repo] = Suites(workspace.each[r.repo], own_out, places.runs, None, pod, use_pod=use_pod)
        agentic = profiles.get(r.repo, {}).get("agentic")
        cis[r.repo] = ci if number == 0 else RuffCi(own_out / "ci-cache", places.checkout(r.repo), places.runs) \
            if agentic else None
    return ReposChecker(checkers, cis)


def judge_notes(env: dict) -> tuple[str, ...]:
    """LAB_JUDGE_NOTES: more note files from prompts/, comma-separated, added to the judge's prompt (12-01:
    verifier.all-findings.md, so that one verdict lists every defect for the one retry)."""
    return tuple(name.strip() for name in env.get("LAB_JUDGE_NOTES", "").split(",") if name.strip())


def examine_ports(places: Places, ticket, run: Path, name: str, with_pod: bool, how_many_judges: int = 1,
                  judge: str = "claude") -> Ports:
    """Examining a saved change: the suite in docker (the reference, as the control has always used), the Opus
    verifier, and the pod only when the reviewers are asked."""
    store = RunFolder(run)
    workspace = workspace_for(places, ticket, run / "work")
    trail = tracer(store.out / "trace.jsonl", store)

    ci = ci_of({}, store.out / "ci-cache", places, None, ticket)
    checker = checker_for(places, ticket, workspace, store.out, ci, pod=None)
    builder = None
    if with_pod:
        pod = SshPod.from_session(places.runs / "session.json")
        builder = PodBuilder(pod, PacketWriter(), ticket, run, name, traceparent=trail.traceparent)
    judge = judges(places, store, checker, trail, how_many_judges, judge)
    return traced(Ports(builder, checker, judge, workspace, store, store, load_prompts()), trail)


KEPT_ROUNDS = HARNESS / "tests" / "fixtures" / "runs"
SAMPLES = HARNESS / "samples"


def saved_round_places(places: Places, ticket_id: str, rep: str) -> tuple[Places, str]:
    """Where a round to replay is read from: this machine's runs folder when the round is there, else the rounds
    kept with the harness (the ones its tests replay). Returns the places to use and a line saying which."""
    if (places.run(ticket_id, rep) / "out" / "plan.json").exists():
        return places, f"this machine's runs ({places.run(ticket_id, rep)})"
    kept = replace(places, runs=KEPT_ROUNDS)
    if (kept.run(ticket_id, rep) / "out" / "plan.json").exists():
        return kept, f"the round kept with the harness ({kept.run(ticket_id, rep).relative_to(HARNESS)})"
    return places, "nowhere"


def with_a_repo(places: Places, ticket, scratch: Path) -> Places:
    """The places, with a repo to replay in. A machine that never made the sample repo gets one for the length of
    the replay, under `scratch`: samples/make-repo.sh gives the same commit on every machine."""
    if (places.repo / ".git").exists() or not (SAMPLES / ticket.repo).is_dir():
        return places
    made = scratch / ticket.repo
    subprocess.run(["sh", str(SAMPLES / "make-repo.sh"), str(made)], check=True, capture_output=True, text=True)
    return replace(places, repo=made)


def replay_ports(places: Places, saved: RunFolder, scratch: Path) -> Ports:
    """A saved round again: the pod, the suite, CI and the judge answer from its folder. Git and the fit checks
    are real."""
    new = RunFolder(scratch / "run")
    workspace = GitWorkspace(places.repo, scratch / "work")
    trail = tracer(new.out / "trace.jsonl", new)
    from_the_saved_round = Ports(ReplayBuilder(saved), ReplayChecker(saved), ReplayJudge(saved), workspace,
                                 store=new, notes=new, prompts=load_prompts())
    return traced(from_the_saved_round, trail)


# ------------------------------------------------------------------------------------- the other use cases


def base_trees(places: Places, ticket) -> Path:
    """The folder the planner reads the base from: <runs>/base/<sha>/work, as the checker's base suite makes it.
    A multi-repo ticket gets a folder of its own with a link per repo to that repo's base checkout, each made here
    when the checker has not made it (a repo with no suite)."""
    one = lambda r: places.runs / "base" / r.base[:12] / "work"
    if not ticket.multi:
        return one(ticket)
    folder = places.runs / "base" / "repos" / ticket.id / "work"
    folder.mkdir(parents=True, exist_ok=True)
    for r in ticket.repos:
        tree = one(r) / r.repo
        if not tree.exists():
            tree.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "-C", str(places.checkout(r.repo)), "worktree", "add", "--detach", "-q",
                            str(tree), r.base], check=True, capture_output=True, text=True)
        link = folder / r.repo
        if not link.is_symlink():
            link.symlink_to(tree)
    return folder


def planner(places: Places, ticket, name: str, who: str = "claude", trail=None, prompt_file: str = "",
            pitfalls_file: str = ""):
    """The planner of that name in PLANNERS (Opus through `claude` today), working in
    <runs>/plans/<ticket>-<name>. Given a trail, each call to it is a span, `planner.plan`.
    -> (the planner, a workspace to read the base from, its working folder)"""
    kind, its_model = named("planner", PLANNERS, who)
    out = places.runs / "plans" / f"{ticket.id}-{name}"
    out.mkdir(parents=True, exist_ok=True)
    base_tree = base_trees(places, ticket)
    asked = {"prompt_file": prompt_file} if prompt_file else {}       # none named: the adapter's own default
    if pitfalls_file:
        asked["pitfalls_file"] = pitfalls_file
    planner = kind(base_tree, out, answers=its_model(places), **asked)
    if trail is not None:
        planner = Traced(planner, trail, "planner", ("plan",))
    return planner, workspace_for(places, ticket, out / "work"), out


def evidence(record: str = "") -> EvidenceFolder:
    """The lab's evidence. Given a session's record, the pod bundle it collects is for the engine that session's
    harness version ran on, and the event logs it keeps are that version's agent program's (the version is
    stamped in the session's clock when its pod is prepared)."""
    store = EvidenceFolder(ROOT, Places().repo)
    version_id = store.clock(record).get("harness_version") if record else None
    if not version_id:
        return store
    its_version, _ = version(Places(), version_id)
    return EvidenceFolder(ROOT, Places().repo, engine=engine_of(its_version), agent=agent_of(its_version))


PROVIDERS = {"runpod": RunpodProvider}        # a second GPU provider is one more adapter and one more line here


def provider(name: str = "runpod"):
    """Who machines are rented from. -> the Provider adapter of that name."""
    return named("provider", PROVIDERS, name)()


def laptop() -> MacLaptop:
    return MacLaptop()


def pod_at(ip: str, port: int) -> SshPod:
    """A machine that was just rented, before any session is recorded for it."""
    return SshPod(ip, port)


def beating(places: Places) -> Beating:
    """A heartbeat to the session's pod for as long as a command runs; nothing when there is no pod."""
    return Beating(pod_if_any(places))


SELF_STOP_SCRIPT = HARNESS / "pod" / "self-stop.sh"


def pod_if_any(places: Places):
    """The session's pod, or None when no session is recorded."""
    session = places.runs / "session.json"
    return SshPod.from_session(session) if session.exists() else None


def all_runs(places: Places) -> list[RunFolder]:
    """Every run on this machine that got as far as a build record."""
    return [RunFolder(meta.parent.parent) for meta in sorted(places.runs.glob("*/*/out/meta.json"))]


def every_run(places: Places) -> list[tuple[RunFolder, dict]]:
    """Every run folder on this machine (<ticket>/<letter>-<name>/out), oldest first by name, each with the
    harness version file its env names: {} when it names none, or one that is gone."""
    found = []
    for out in sorted(places.runs.glob("*/[A-Z]-*/out")):
        run = RunFolder(out.parent)
        named = (run._json("env.json") or {}).get("harness_version")
        file = places.versions / f"{named}.json"
        found.append((run, json.loads(file.read_text()) if named and file.exists() else {}))
    return found


def profiling(places: Places):
    """What profiling a ticket needs. -> (the tickets, a workspace to read the factory's change from, the repo's
    history)"""
    tickets = TicketsFolder(places.tickets)
    work = places.runs / "profile" / "work"
    workspaces = TicketWorkspaces(lambda ticket: workspace_for(places, ticket, work))
    return tickets, workspaces, ReposHistory(lambda repo: GitHistory(places.checkout(repo)))


# The spec writer by name: the adapter, and who answers for it. As for the judge and the planner.
SPEC_WRITERS = {name: (ClaudeSpecWriter, model) for name, model in MODELS.items()}


def spec_writing(places: Places, case_folder: str, name: str, who: str = "claude", grade: bool = True, trail=None):
    """What answering a case needs. -> (the cases, the writer, the grader or None, the folder its records go in).
    The grader is always Claude: it holds the case's answer and its marks are the measure."""
    kind, its_model = named("spec writer", SPEC_WRITERS, who)
    out = places.runs / "specs" / case_folder / name
    out.mkdir(parents=True, exist_ok=True)
    writer = kind(places.repo, out, answers=its_model(places))
    grader = ClaudeSpecGrader(out) if grade else None
    if trail is not None:
        writer = Traced(writer, trail, "spec_writer", ("write",))
        grader = Traced(grader, trail, "spec_grader", ("grade",)) if grader else None
    return GitCases(places.repo, folder=places.cases), writer, grader, out


def server_samples() -> ServerSamples:
    """The model server's counters, as every session's pod bundle in runs/records kept them."""
    return ServerSamples(ROOT / "runs" / "records")


def pod_setup(places: Places, ip: str, port: int, version_id: str = ""):
    """What preparing a pod needs. -> (the pod, a kit builder, the checker that proves the pod's suite runs, and
    the command's trail). Each is traced. The harness version is kept beside the pod's address: it says which
    model the pod serves, for anything later that has that model answer (an open-weight judge or planner)."""
    trail = command_trail(places, "prepare-pod")
    pod = SshPod(ip, port)
    pod.save_session(places.runs / "session.json", harness_version=version_id)

    # The checker needs the repo only: the pod's run of the bare base suite is set beside docker's.
    setup = places.runs / "pod-setup"
    checker = SuitesOfEachKind(GitWorkspace(places.repo, setup / "work"), setup, places.runs, None, pod, use_pod=True)
    kits = KitBuilder(places.runs, places.repo)
    return (Traced(pod, trail, "pod", ("run", "start", "push", "pull")),
            Traced(kits, trail, "kits", ("build",)),
            Traced(checker, trail, "checker", ("pod_matches_docker",)),
            trail)
