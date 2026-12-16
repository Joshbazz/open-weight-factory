"""The records the stages hand each other. Plain data: nothing here reads a file or runs a program.

Read top to bottom, they follow one ticket through a round:

    Ticket + Plan  ->  SessionRequest -> SessionResult  ->  Change  ->  CheckResult  ->  Verdict  ->  Outcome
                       (one per plan part)   BuildResult    \\________ one Attempt ________/
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Literal, Optional

# ------------------------------------------------------------------------------------------- the work to be done


@dataclass(frozen=True)
class RepoAt:
    """One repo a ticket writes, at the commit its build starts from."""
    repo: str                   # "bookshelf"
    base: str
    factory_head: str = ""      # the head of the factory's own merged change in this repo
    suite: str = ""             # its test suite; "" for a repo with none


@dataclass(frozen=True)
class Ticket:
    """One ticket from the factory's history, pinned to the commit the factory's builder started from."""
    id: str                     # "DEMO-001"
    repo: str                   # "bookshelf"
    base: str                   # the commit every build starts from
    text: str                   # what the builder is told. Holdout checks are never in here.
    suite: str = ""             # the test suite of the repo this ticket's change is run against
    app: str = ""               # the folder of the repo the ticket's change lives in ("apps/library")
    factory_head: str = ""      # the head of the factory's own merged change for this ticket: the control
    # The other repos it writes (12-01). Empty for most tickets, and then nothing below changes how a round runs.
    # When it has any, the ticket's change is one diff with every path prefixed by its repo (domain/repos.py).
    also: tuple[RepoAt, ...] = ()

    @property
    def multi(self) -> bool:
        return bool(self.also)

    @property
    def repos(self) -> tuple[RepoAt, ...]:
        return (RepoAt(self.repo, self.base, self.factory_head, self.suite),) + self.also

    def at(self, repo: str) -> RepoAt:
        return next(r for r in self.repos if r.repo == repo)

    def only(self, repo: str) -> "Ticket":
        """This ticket as a one-repo ticket in `repo`: what a one-repo adapter is handed, one repo at a time."""
        r = self.at(repo)
        app = self.app if repo == self.repo else ""
        return replace(self, repo=r.repo, base=r.base, factory_head=r.factory_head, suite=r.suite, app=app, also=())


@dataclass(frozen=True)
class PlanPart:
    """One slice of the plan, built by one session. Parts own disjoint files, so they can be built at once."""
    id: str                     # "a", "b", ...
    title: str
    write_files: tuple[str, ...]            # the files this part owns
    read_files: tuple[str, ...] = ()        # worth reading first
    scope: str = ""
    provides: tuple[str, ...] = ()          # names and behaviour the other parts rely on
    constraints: tuple[str, ...] = ()       # rules from the ticket that bind this part
    where: tuple[str, ...] = ()             # where each change goes, as the planner read the code
    acceptance: tuple[str, ...] = ()        # the acceptance criteria this part covers


@dataclass(frozen=True)
class Plan:
    """The planner's split of a ticket into parts."""
    parts: tuple[PlanPart, ...]
    integration: str = ""       # what must hold once the parts are together
    source: str = ""            # the planner's own file, as written, kept with the run

    def part(self, part_id: str) -> PlanPart:
        return next(p for p in self.parts if p.id == part_id)


@dataclass(frozen=True)
class PlanDraft:
    """The planner's answer, as it gave it, and what the call cost."""
    plan: dict                  # its own JSON: rationale, shards (the parts), integration, uncovered
    usage: dict = field(default_factory=dict)       # usd, is_error, num_turns, duration_s


@dataclass(frozen=True)
class MachineSpec:
    """The machine a round needs, in words any provider can be asked for."""
    name: str                   # "rtx-pro-6000-96gb": the file it came from, in harness/machines/
    gpu: str                    # the GPU model, as people say it: "RTX PRO 6000"
    vram_gb: int
    gpu_count: int = 1
    disk_gb: int = 120
    image: str = ""             # the container image it starts from
    min_cuda: str = ""          # the oldest CUDA the host may have
    secure: bool = True         # a data-center machine, not one rented from another customer
    ports: tuple[str, ...] = ("22/tcp",)


@dataclass(frozen=True)
class Quote:
    """What a provider says right now about one machine spec: read before anything is rented."""
    provider: str
    spec: MachineSpec
    usd_per_hour: float
    available: bool
    note: str = ""              # the provider's own words on stock or place, for the person reading


@dataclass(frozen=True)
class Machine:
    """A rented machine, as its provider reports it."""
    id: str
    provider: str
    state: str                  # "starting" | "running" | "stopped" | "gone"
    name: str = ""
    ip: str = ""                # empty until it answers over ssh
    port: int = 0
    usd_per_hour: float = 0.0

    @property
    def billing(self) -> bool:
        """It costs money while it is starting or running. A stopped machine costs nothing here."""
        return self.state in ("starting", "running")

    @property
    def reachable(self) -> bool:
        return self.state == "running" and bool(self.ip) and bool(self.port)


@dataclass(frozen=True)
class EngineOnPod:
    """An inference engine as the harness sees it once it is on the pod: where its files are. Which engines there
    are, and what each must do, is in adapters/outbound/engines.py."""
    name: str                   # as a harness version's LAB_SERVER setting names it
    args_file: str              # where its start script writes the command line it started with
    log: str                    # its own output
    install_log: str            # written while it installs, before setup proper; "" when it has none
    versions: str               # a shell command that prints the versions of what it is built from
    # Its compile cache, kept between pods (12-01): folders under / to pack, and a shell test that is true when this
    # start compiled afresh rather than loading the cache. Empty: the engine keeps nothing.
    cache_dirs: tuple[str, ...] = ()
    compiled_afresh: str = ""


# The name every engine answers to and every packet asks for, whichever model is served. It was the first model's
# own name; saved rounds carry it, so it stays. Which model answered is in the harness version and the server's args.
SERVED_AS = "qwen3.8-27b"


@dataclass(frozen=True)
class ModelOnPod:
    """An open-weight model as the harness needs to know it: its name, what it can be asked for, and, for each
    engine that can serve it, the facts that engine's scripts on the pod read. One file each in harness/models/
    (adapters/outbound/models_folder.py); nothing on the pod and nothing else here names a model."""
    name: str                       # as a harness version's LAB_MODEL names it: the file it came from
    display: str                    # as people say it
    efforts: tuple[str, ...]        # the reasoning efforts its chat template takes
    claude_effort: str              # the effort a `claude` session is given when this model answers it
    serving: dict                   # engine name -> that engine's facts for this model (repo, parsers, drafting, ...)
    aka: tuple[str, ...] = ()       # other names a harness version may have used for it

    def served_by(self, engine_name: str) -> dict:
        """The facts one engine needs to serve it, or a refusal that says which engines can."""
        if engine_name not in self.serving:
            raise ValueError(f"{self.name} has no facts for the engine {engine_name}: its file names "
                             f"{', '.join(sorted(self.serving))}")
        return self.serving[engine_name]

    def refuses(self, effort: str) -> str:
        """Why this model cannot be asked for that reasoning effort, or "" when it can ("" asks for none). Found
        on the laptop, before a pod is rented."""
        if effort and effort not in self.efforts:
            return f"{self.name} has no reasoning effort {effort!r}: it takes {', '.join(self.efforts)}"
        return ""


@dataclass(frozen=True)
class EngineCache:
    """Where this machine keeps an engine's compile cache for one harness version, and whether it has one yet."""
    on_this_machine: str
    have_one: bool


@dataclass(frozen=True)
class OtherRepo:
    """One more repo a multi-repo ticket writes, as its kit sends it (12-01): the repo at its base as one archive,
    and its suites' private dependencies, each as an archive of a clone at the pinned ref."""
    repo: str
    base: str
    archive: str
    pydeps: tuple[str, ...] = ()


@dataclass(frozen=True)
class Kit:
    """What a fresh pod is sent before it can run a ticket: tools, scripts and a copy of the repo at the base."""
    folder: str                 # where the kit was built on this machine
    to_send: tuple[str, ...]    # the files and folders that go to the pod
    repo_archive: str           # the repo as one file: source only, a few hundred commits
    factory: str                # which factory snapshot its tools came from
    megabytes: float = 0.0
    # Files in to_send that one engine alone uses, as (file, engine name). They go only to a pod serving that engine:
    # S46 spent 126 s of its setup sending an 87 MB build of one engine to a pod that served with another.
    one_engine_only: tuple[tuple[str, str], ...] = ()
    others: tuple[OtherRepo, ...] = ()      # a multi-repo ticket's other repos; none for a one-repo ticket

    def files_for(self, engine_name: str) -> tuple[str, ...]:
        """What goes to a pod that serves with `engine_name`: every file but another engine's own."""
        not_ours = {file for file, owner in self.one_engine_only if owner != engine_name}
        return tuple(file for file in self.to_send if file not in not_ours)


@dataclass(frozen=True)
class PodReady:
    """A pod set up for rounds."""
    kit: Kit
    setup_polls: int                        # how many times the pod was asked before its setup finished
    suite_on_pod: dict[str, bool]           # per ticket: may the suite run on the pod? False means docker is used


# ------------------------------------------------------------------------------- one job for the builder model

Role = Literal["build", "repair", "review", "fix", "retry"]


@dataclass(frozen=True)
class SessionLimits:
    """When a session is stopped or nudged. A review and a repair get shorter clocks than a build."""
    timeout_s: int
    first_edit_s: int = 0       # stop a session that has edited nothing by now (0 = no such rule)
    read_budget: int = 0        # file reads before a nudge to start editing (0 = none)
    nudge_s: int = 0            # seconds without an edit before a nudge (0 = none)
    stall_tokens: int = 0       # output tokens without an edit before a nudge (0 = none)
    force_write: bool = False   # a nudge hands the cut thinking back, closed, so the model acts (stream tap)


@dataclass(frozen=True)
class SessionRequest:
    """Everything one session needs except the repo and the tools, which the pod already has."""
    id: str                     # "t-12-d3-a"
    role: Role
    instructions: str           # what to do. The adapter wraps this in the prompt its agent program expects.
    limits: SessionLimits
    start_diff: str = ""        # the change so far; empty for a first build


@dataclass(frozen=True)
class SessionResult:
    """What one session sent back."""
    id: str
    exit_code: int
    reason: str                 # "completed", or why it was stopped
    seconds: float
    diff: str                   # what it changed, as one diff against its starting point
    started: float = 0.0        # when it started and ended, by the pod's own clock
    ended: float = 0.0
    report: str = ""            # its closing report (STATUS, CHANGED, TESTS, ACCEPTANCE, BLOCKERS)
    stopped_reason: Optional[str] = None    # set when the harness stopped it (no edit for too long, a loop, ...)
    review_file: str = ""       # a reviewer saves its findings to a file as it goes; this is that file's text
    timed_out: bool = False
    folder: str = ""            # where its log and the other files it left are kept
    reasoning: str = ""         # what a stopped session had worked out, from its saved answers (stopped only)

    @property
    def completed(self) -> bool:
        return self.exit_code == 0 and self.reason == "completed"

    @property
    def ended_early(self) -> bool:
        """It stopped for a reason other than finishing or running out of time: an error, a crash, a lost
        server."""
        return self.reason not in ("completed", None) and not self.timed_out

    @property
    def stopped_empty(self) -> bool:
        """Stopped by the harness with nothing written: the one case where a part is started again."""
        return self.stopped_reason is not None and not self.diff.strip()


# -------------------------------------------------------------------- the change and what was found out about it


@dataclass(frozen=True)
class Change:
    """One version of the whole change, as a diff against the ticket's base. A fix or a retry makes the next
    revision."""
    revision: int               # 1 = as first judged, 2 = after the first retry, ...
    diff: str

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(re.findall(r"^diff --git a/(\S+)", self.diff, re.M))

    @property
    def empty(self) -> bool:
        return not self.diff.strip()


@dataclass(frozen=True)
class PartJoin:
    """How one part's diff went into the whole change."""
    applied: str                            # "applied", "applied-3way", "conflict" or "empty"
    files: tuple[str, ...]
    out_of_scope: tuple[str, ...]           # files it changed that the plan gave to nobody or to another part
    report_status: Optional[str]            # the STATUS line of its report: "done", "partial", "blocked"


@dataclass(frozen=True)
class Assembly:
    """The record of putting the parts together. No model is involved."""
    parts: dict[str, PartJoin]
    same_file: tuple[str, ...]              # "path: parts a and b": two parts changed one file

    @property
    def conflicts(self) -> int:
        return sum(p.applied == "conflict" for p in self.parts.values())


@dataclass(frozen=True)
class BuildResult:
    """What the build stage hands on."""
    change: Change
    assembly: Assembly
    sessions: dict[str, SessionResult]      # by part id: the session whose work was used
    first_tries: dict[str, SessionResult]   # by part id: a first session that was stopped empty and run again
    report: str                             # every part's closing report, joined


@dataclass(frozen=True)
class SuiteRun:
    """The whole test suite, run on one Change."""
    tests_run: int
    new_failures: tuple[str, ...]           # tests that fail on the change and pass on the base
    crashed: bool = False                   # the suite did not finish
    seconds: float = 0.0
    junit: str = ""                         # where the suite's own report of this run is kept
    reports: tuple[tuple[str, str], ...] = ()   # several repos (12-01): (repo, its junit) for each repo whose suite ran


@dataclass(frozen=True)
class TestList:
    """The tests of one suite run, by name ("<module>::<test>")."""
    present: frozenset = frozenset()
    passed: frozenset = frozenset()


@dataclass(frozen=True)
class OwnCheck:
    """The ticket's own Verification command, run by itself. It can fail while the whole suite passes, when one
    test leaves something changed for the tests after it (S14)."""
    expression: str                         # the -k expression from the ticket
    failures: tuple[str, ...]               # tests that fail here and pass on the base


@dataclass(frozen=True)
class CiRun:
    """The repo's pull-request CI jobs, run on one Change in the containers the workflow file names."""
    green: bool
    jobs: dict[str, str]                    # job name -> "success" | "failure" | "skipped"
    new_failures: tuple[str, ...] = ()      # "[CI <job>] <test id>": fails on the change and not on the base
    log: str = ""                           # the end of each failed job's log, for the repair session


@dataclass(frozen=True)
class CheckResult:
    """Everything that was run on one Change, as one answer. Only failures the change introduced are listed."""
    tests_run: int
    new_failures: tuple[str, ...]           # from the suite, then from CI
    crashed: bool = False
    seconds: float = 0.0                    # the suite's time
    repaired: bool = False                  # true when this is the result after a repair session
    junit: str = ""                         # where the suite's own report of this run is kept
    own_check: Optional[OwnCheck] = None    # None when the ticket has no Verification command
    ci_failures: tuple[str, ...] = ()       # the part of new_failures that came from CI
    ci_log: str = ""
    reports: tuple[tuple[str, str], ...] = ()   # several repos (12-01): (repo, its junit); see SuiteRun

    @property
    def green(self) -> bool:
        return not self.crashed and not self.new_failures and not (self.own_check and self.own_check.failures)


@dataclass(frozen=True)
class Tidying:
    """Stray files a builder left behind, removed before anything is tested. Debug lines are listed, not
    removed."""
    removed: tuple[dict, ...] = ()          # {"file", "why", "bytes"}
    debug_lines: tuple[dict, ...] = ()      # {"file", "line"}


@dataclass(frozen=True)
class GateRecord:
    """One trip through make_green: check, and on red one repair session and a second check."""
    change: Change                          # the change as it stands at the end
    before: CheckResult
    after: Optional[CheckResult] = None     # set when a repair ran
    repair: Optional[SessionResult] = None
    tidying: Tidying = Tidying()
    misfits: tuple[str, ...] = ()           # names the parts use on each other that the joined code does not have

    @property
    def repaired(self) -> bool:
        return self.after is not None

    @property
    def result(self) -> CheckResult:
        """The check that stands."""
        return self.after if self.after is not None else self.before


@dataclass(frozen=True)
class CiResult:
    """The repo's pull-request CI jobs, run on the final change."""
    green: bool
    jobs: dict[str, str] = field(default_factory=dict)   # job name -> "success" | "failure" | "skipped"


@dataclass(frozen=True)
class Finding:
    """One problem somebody found in a Change."""
    severity: str               # the verifier's words: "blocker", "should_fix", "note"
    where: str                  # file and line, as written by whoever raised it
    detail: str
    raised_by: str = "verifier"  # "verifier", or "reviewer:<part id>"


@dataclass(frozen=True)
class ReviewerShare:
    """What one reviewer is asked to look at."""
    id: str                         # "a", "a-2", "all": names its session and its findings
    title: str
    files: tuple[str, ...]
    acceptance: tuple[str, ...]     # the acceptance criteria it owns


@dataclass(frozen=True)
class ReviewFinding:
    """One problem a reviewer reported, after its quotes were matched against the real file and the real ticket."""
    n: int                                  # its number in the list it is shown in
    severity: str                           # "blocker" or "should_fix"
    file: str
    line: object                            # as the reviewer wrote it: usually a number
    code: object                            # the line it quotes from the file
    ticket: object                          # the sentence it quotes from the ticket
    problem: object
    scenario: object                        # the concrete case in which it goes wrong
    after_the_fix: object = None            # what must be true once it is fixed
    contract: object = None
    part: str = ""                          # which part's reviewer raised it
    part_n: int = 0                         # its number in that reviewer's own list
    also: tuple[dict, ...] = ()             # the same defect as another reviewer saw it

    def numbered(self, n: int, part: str) -> "ReviewFinding":
        return replace(self, n=n, part=part, part_n=self.n)

    def with_also(self, seen: dict) -> "ReviewFinding":
        return replace(self, also=self.also + (seen,))


@dataclass(frozen=True)
class ReviewResult:
    """What the reviewers found, after the mechanical check and the folding of duplicates."""
    kept: tuple[ReviewFinding, ...]
    duplicates: tuple[dict, ...] = ()
    dropped: tuple[dict, ...] = ()          # with the reason for each
    per_part: dict[str, dict] = field(default_factory=dict)     # raised, kept, parsed, partial
    sessions: dict[str, SessionResult] = field(default_factory=dict)


@dataclass(frozen=True)
class FixResult:
    """What became of the reviewers' findings."""
    change: Change                          # the change as it stands: fixed, or as it was
    sent: int = 0
    session: Optional[SessionResult] = None
    outcomes: dict[int, object] = field(default_factory=dict)   # finding number -> "fixed" | "not_reproduced"
    changed: bool = False
    gate: Optional["GateRecord"] = None     # the check of the fixed change
    reverted: bool = False                  # the fix left the suite red and was thrown away


@dataclass(frozen=True)
class JudgeCase:
    """Everything a judge is given. Nothing in it says which model or which setup built the change."""
    ticket: Ticket
    change: Change
    check: CheckResult          # the check that stands for this change
    report: str                 # the closing report of whoever built this revision


@dataclass(frozen=True)
class RetryAttempt:
    """One retry session and what became of its work."""
    name: str                               # "retry", then "retryb" for the fresh second attempt
    session: SessionResult
    changed: bool
    red: tuple[str, ...]                    # the tests it left failing
    why: str                                # why it was thrown away, or "" when it held
    diff: str = ""                          # the change as this attempt left it


@dataclass(frozen=True)
class RetryResult:
    """What the retry stage hands on."""
    change: Change                          # the next revision: the retry's work, or the change as it was
    attempts: tuple[RetryAttempt, ...]
    gate: Optional["GateRecord"] = None     # the last check that ran: of what held, or of a thrown-away attempt
    guard: dict = field(default_factory=dict)       # protected tests: how many still pass, which are gone or fail
    carried_over: str = ""                  # set when nothing new is left to judge: the earlier verdict stands
    findings_sent: int = 0


Answer = Literal["pass", "fix", "incomplete", "no_change"]


@dataclass(frozen=True)
class Verdict:
    """The judge's answer on one Change."""
    answer: Optional[Answer]    # None when the judge returned nothing that could be read
    suite_ok: bool              # the suite showed no new failure when the judge looked
    gates_ok: bool              # the factory's own hard gates held (report present, no weakened test, ...)
    findings: tuple[Finding, ...] = ()
    summary: str = ""
    criteria: tuple[tuple, ...] = ()        # (status, the acceptance criterion) for each one
    holdouts_passed: int = 0
    holdouts_failed: int = 0
    holdouts_total: int = 0
    holdouts_by_check: dict = field(default_factory=dict)
    incomplete: tuple[str, ...] = ()        # answer "incomplete": the tests still red, so no judge was asked
    usd: float = 0.0            # imputed: subscription-equivalent API cost, never summed with GPU cash
    seconds: float = 0.0
    carried_over: str = ""      # set when an earlier verdict stands in: the retry left nothing new to judge
    raw: dict = field(default_factory=dict)         # the judge's own structured answer, as it gave it
    measures: dict = field(default_factory=dict)    # what was counted along the way: lines, turns, tokens, ...

    @property
    def passed(self) -> bool:
        return self.answer == "pass" and self.suite_ok and self.gates_ok


@dataclass(frozen=True)
class Attempt:
    """One version of the change with everything learned about it. A round is a short list of these."""
    change: Change
    check: Optional[CheckResult] = None
    verdict: Optional[Verdict] = None


# ------------------------------------------------------------------------------------------------------ the result


@dataclass(frozen=True)
class Outcome:
    """How the round ended. PASS means: the verifier passed the deciding attempt and CI is green."""
    passed: bool
    decided_by: int             # the revision whose verdict decided it
    verdict: Optional[Verdict]
    ci: Optional[CiResult] = None

    @property
    def label(self) -> str:
        return "PASS: ready to merge" if self.passed else "FAIL: needs a person (draft PR)"
