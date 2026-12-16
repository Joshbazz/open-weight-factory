"""Ports: what the stages need from the outside world. A stage is given objects that satisfy these; it never names
ssh, docker, git or the `claude` command.

Each port has a real adapter under adapters/outbound/. Builder, Checker and Judge also have a stand-in that
answers from a saved round (replay.py), and Notes and Tracer have ones that keep nothing on disk. A stand-in is
held to the same port as the real adapter: tests/adapters/test_port_contracts.py checks both.
"""
from __future__ import annotations

from typing import Optional, Protocol, Sequence

from .domain.spec_cases import SpecCase, SpecDraft
from .domain.records import (Assembly, Attempt, BuildResult, Change, CheckResult, CiRun, FixResult, GateRecord,
                             JudgeCase, Kit, Machine, MachineSpec, Outcome, OwnCheck, Plan, PlanDraft, Quote,
                             RetryResult, ReviewResult, SessionRequest, SessionResult, SuiteRun, TestList, Ticket,
                             Tidying, Verdict)


class Builder(Protocol):
    """The open-weight model on the pod."""

    def run(self, requests: Sequence[SessionRequest]) -> dict[str, SessionResult]:
        """Start every session at once, wait for all of them, return one result per request id."""


class Checker(Protocol):
    """Three ways a change is tested. Each reports only what fails on the change and not on the base."""

    def suite(self, ticket: Ticket, change: Change) -> SuiteRun: ...

    def own_check(self, ticket: Ticket, change: Change) -> Optional[OwnCheck]:
        """The ticket's own Verification command, or None when the ticket has none."""

    def ci(self, ticket: Ticket, change: Change) -> CiRun: ...

    def test_list(self, check: CheckResult) -> TestList:
        """Which tests that check's suite run had, and which of them passed."""

    def pod_matches_docker(self, ticket: Ticket) -> bool:
        """May this ticket's suite run on the pod? Only once the pod has given docker's result on the bare base."""

    def preflight(self, ticket: Ticket) -> None:
        """Is this machine able to test the ticket at all? Raises when it is not, before any pod time is spent."""


class Tracer(Protocol):
    """The audit trail of what ran: spans, in one trace per command. The core opens a span for every use case and
    every stage; a wrapper around each other port opens one for every call that leaves the core."""

    trace_id: str

    def span(self, name: str, /, **attributes):
        """A context manager: the span is open inside it and ends when it exits; an exception marks it failed.
        It yields a handle with `id` and `set(**attributes)`. The span's name is positional only, so an
        attribute may itself be called `name`."""

    def add(self, name: str, started: float, ended: float, parent: Optional[str] = None, **attributes) -> str:
        """A span for something that already happened elsewhere, with that place's own clock. Its parent is
        `parent`, or the span open now. -> its id"""

    def traceparent(self) -> str:
        """The W3C trace header for the span open now, to hand the trace to another process."""


class EvidenceStore(Protocol):
    """The lab's evidence: the append-only ledger of steps, the record folder of each session, and its clock."""

    def entries(self) -> list[dict]: ...

    def append(self, entry: dict) -> None: ...

    def describe(self, path: str) -> dict:
        """A file or folder as a ledger entry names it: path, size, sha256."""

    def commits(self) -> dict: ...

    def tools(self) -> dict: ...

    def now(self) -> dict:
        """{"epoch", "utc", "et"}"""

    def clock(self, record: str) -> dict: ...

    def stamp(self, record: str, key: str, ticket_id: Optional[str] = None, **facts) -> None: ...

    def keep_pod_bundle(self, record: str, pod) -> bool: ...

    def keep_run(self, record: str, ticket_id: str, run_folder: str) -> list[str]: ...


class Planner(Protocol):
    """Divides a ticket into parts. It reads the ticket and the repo; it never sees the holdout checks."""

    def plan(self, ticket: Ticket, note: str = "", attempt: int = 1) -> PlanDraft:
        """`note` is added to its prompt on a second try: why the first plan was refused."""


class Provider(Protocol):
    """Whoever rents out the machine: Runpod today. Everything that costs money goes through here, and nothing
    else in the application knows a provider's name."""

    name: str

    def quote(self, spec: MachineSpec) -> Quote:
        """The live price and whether one is free. Costs nothing."""

    def machines(self) -> list[Machine]:
        """Every machine on the account as it is right now, stopped ones too. Costs nothing."""

    def machine(self, machine_id: str) -> Machine:
        """One machine, read afresh: its state, and its address once it has one."""

    def rent(self, spec: MachineSpec, name: str) -> Machine:
        """Create and start a machine. Billing starts here."""

    def stop(self, machine_id: str) -> None:
        """Ask for it to be stopped. Whether it did stop is read back with machine()."""

    def stop_from_inside(self, machine_id: str) -> str:
        """The shell command that, run on the machine itself, stops it: what its self-stop runs when the
        laptop has gone quiet."""


class Laptop(Protocol):
    """This machine, where every command of a session is typed."""

    def on_mains(self) -> Optional[bool]:
        """True on mains power, False on battery, None when it cannot be told."""

    def cannot_check_rounds(self) -> Optional[str]:
        """Why this machine cannot check a round's work right now (its suite runs here), or None when it can."""


class PodHost(Protocol):
    """The rented machine itself, for setting it up. (Sessions on it go through the Builder.)"""

    def run(self, command: str, check: bool = True, timeout: int = 300):
        """One short command; the answer has `returncode`, `stdout` and `stderr`."""

    def start(self, command: str) -> None:
        """A command that is left running: nothing waits for it."""

    def push(self, src, dest: str) -> None: ...

    def pull(self, src: str, dest) -> None: ...


class Kits(Protocol):
    """Builds what a fresh pod is sent for a ticket."""

    def build(self, ticket: Ticket) -> Kit: ...


class Notes(Protocol):
    """The build notes: what each session decided, kept for the sessions after it. The verifier never sees them."""

    def add(self, role: str, kind: str, **fields) -> None: ...

    def entries(self) -> list[dict]: ...


class Judge(Protocol):
    """The verifier. It alone sees the holdout checks."""

    def judge(self, case: JudgeCase) -> Verdict: ...


class Workspace(Protocol):
    """A clean copy of the repo at the ticket's base, to apply diffs to."""

    def read_at_base(self, ticket: Ticket, path: str) -> Optional[str]:
        """A file's text as it is at the ticket's base commit, or None when it is not there."""

    def read(self, path: str) -> Optional[str]:
        """A file's text as it stands now, with the change applied, or None when it is not there."""

    def is_file(self, path: str) -> bool: ...

    def find(self, pattern: str) -> list[str]:
        """Files of the joined code matching a glob pattern."""

    def join(self, ticket: Ticket, diffs: dict[str, str]) -> tuple[Change, dict[str, str]]:
        """Apply each part's diff to the base. Returns the whole change, and how each part went in:
        "applied", "applied-3way", "conflict" or "empty"."""

    def factory_diff(self, ticket: Ticket) -> str:
        """The factory's own merged change for this ticket, as a diff against its base."""

    def replace(self, ticket: Ticket, diff: str, revision: int) -> Change:
        """Start again from the base and apply one whole diff: what a repair or retry session sends back."""

    def tidy(self, ticket: Ticket, change: Change, planned: Sequence[str]) -> tuple[Change, Tidying]:
        """Remove stray files the change adds and no plan lists (binaries, .probe, .orig, ...)."""


class Tickets(Protocol):
    """Where tickets and their plans come from."""

    def ticket(self, ticket_id: str) -> Ticket: ...

    def plan(self, ticket_id: str, name: str) -> Plan: ...

    def save_plan(self, ticket_id: str, name: str, plan: dict) -> str:
        """Keep a new plan under a name. A name is never reused. -> where it was kept."""

    def plans(self, ticket_id: str) -> dict[str, dict]:
        """Every plan kept for a ticket, as written, by its name."""

    def holdouts(self, ticket_id: str) -> int:
        """How many holdout checks the ticket has. The count only: their text is the judge's alone."""

    def critical(self, repo: str) -> tuple[str, ...]:
        """The path patterns of a repo that the lab has named as critical."""

    def factory_run(self, ticket_id: str) -> dict:
        """What the Claude-only factory's own run of this ticket came to: merged (it was), verdict, minutes and
        usd (imputed), each None when it was not recorded."""

    def save_profile(self, ticket_id: str, profile: dict) -> str:
        """Keep the ticket's profile beside it, replacing the last one. -> where it was kept."""

    def profile(self, ticket_id: str) -> Optional[dict]:
        """The ticket's kept profile, or None when none has been made."""


class Cases(Protocol):
    """The investigation cases: the spec writer's tests."""

    def names(self) -> list[str]:
        """Every case's folder name, oldest first."""

    def case(self, folder: str) -> SpecCase: ...

    def commit_before(self, case: SpecCase) -> str:
        """The repo's commit as it stood before the case's day: what a writer may read without seeing the answer."""


class SpecWriter(Protocol):
    """Turns a trigger and a question into a ticket the factory can build, resting on what it read."""

    def write(self, case: SpecCase, commit: str) -> SpecDraft:
        """It is told the case's brief and may read the repo at `commit`. It never sees the case's answer."""


class SpecGrader(Protocol):
    """Marks a draft against a case's answer: each expected fact found or not, each wrong answer present or not."""

    def grade(self, case: SpecCase, draft: SpecDraft) -> dict: ...


class History(Protocol):
    """The past of the repo's files, as of a ticket's base commit and never after it."""

    def history(self, ticket: Ticket, files: list[str]) -> dict[str, dict]:
        """For each file: commits, authors, fixes, days_since_last, lines_at_base, usually_with."""


class RunStore(Protocol):
    """The record of one round: each stage's result, saved as it arrives."""

    def mark(self, stage: str, phase: str, **fields) -> None:
        """One line on the round's timeline: a stage starting or ending."""

    def save_plan(self, plan: Plan) -> None: ...

    def save_build(self, built: BuildResult) -> None: ...

    def save_change(self, change: Change, report: str) -> None:
        """A change that no build of this round made: the factory's own, or a saved one being examined."""

    def facts(self) -> dict:
        """The run's saved records as they are on disk, for the summary: meta, measures, score, score2."""

    def save_misfits(self, interface: Sequence[str], fit: Sequence[str]) -> None: ...

    def save_gate(self, gate: GateRecord, assembly: Optional[Assembly] = None) -> None: ...

    def save_review(self, reviewed: ReviewResult) -> None: ...

    def save_fix(self, fixed: FixResult, assembly: Assembly) -> None: ...

    def save_verdict(self, change: Change, verdict: Verdict) -> None: ...

    def save_retry(self, tried: RetryResult) -> None: ...

    def save_outcome(self, outcome: Outcome, before_ci_retry: bool = False) -> None: ...

    def attempts(self) -> list[Attempt]: ...

    def outcome(self) -> Optional[Outcome]: ...
