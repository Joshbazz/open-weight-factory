"""The command line: one way into the application. It turns arguments into a use case call and the result into
one JSON object on stdout. It decides nothing itself.

    python3 -m openfactory capabilities                          what this can do, as JSON
    python3 -m openfactory quote-machine                         the live price and stock of the lab's machine. Free.
    python3 -m openfactory rent-machine NAME --approved-usd-per-hour N      rent it, at or under the agreed price
    python3 -m openfactory stop-machine ID                       stop it, and read back that it stopped
    python3 -m openfactory prepare-pod IP PORT TICKET --version VERSION     make a running pod ready for rounds
    python3 -m openfactory round TICKET REP --version VERSION    one real round: the pod, docker and Claude
    python3 -m openfactory replay TICKET REP                     a saved round again, on this machine, for free
    python3 -m openfactory examine TICKET NAME                   the factory's own change, checked and judged
    python3 -m openfactory summary                               one row of figures per run

Run from harness/. Built for people and for agents alike: nothing prompts, every result is one JSON object, and
the exit code says what happened (see EXIT).

How this file is laid out, top to bottom:
    one function per command    arguments in, (exit code, result) out
    RETURNS                     what each command's result holds: the contract `capabilities` prints
    the parser                  each command's arguments and its one-line description
    main                        runs the command, prints its result, turns a refusal into an exit code
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from ... import bootstrap
from ...adapters.outbound.charts_page import write_page
from ...adapters.outbound.pod_ssh import PodError
from ...adapters.outbound.provider_runpod import ProviderError
from ...adapters.outbound.run_folder import RunFolder
from ...adapters.outbound.suites import DockerError
from ...adapters.outbound.span_file import read_spans
from ...adapters.outbound.telemetry import join_trace, snapshot_env, write_spans
from ...adapters.outbound.tickets_folder import TicketsFolder
from ...domain.records import SERVED_AS, EngineCache
from ...application.evidence import audit_ledger, collect_session, record_step, session_status
from ...application.examine import examine_change
from ...application.machine import (NotRented, StillBilling, arm_self_stop, quote_machine, rent_machine,
                                    stop_machine, why_not_start)
from ...application.plan_ticket import plan_ticket
from ...application.profile_ticket import profile_ticket
from ...application.write_spec import write_spec
from ...application.prepare_pod import PodNotReady, prepare_pod
from ...application.replay import replay_round
from ...application.round import run_round
from ...domain.charts import at, chart_data
from ...domain.failures import judge_findings
from ...domain.preflight import preflight
from ...domain.goodput import Objectives, goodput, marked
from ...domain.serving import serving_in_time
from ...domain.rounds import COLUMNS, round_row, rounds_table
from ...domain.summary import summary_row, summary_table
from ...settings import RoundSettings

# These three have no run folder, so main() traces them. The others open their own trace.
CHANGES_SOMETHING = ("plan", "record", "collect", "write-spec")
BUILDER_MODEL = SERVED_AS            # the name the pod's model server answers to, whichever model it serves
EXIT = {0: "done; for a round, the outcome was PASS",
        1: "the round ran and its outcome was FAIL",
        2: "the command line was not understood",
        3: "refused: the request is not allowed as given",
        4: "this machine or the pod is not ready"}


# The programs this harness drives and does not carry. A machine without one is told what to install.
NEEDED_PROGRAMS = {
    "runpodctl": "this machine has no `runpodctl` command: install Runpod's command line and give it the account's "
                 "API key (`runpodctl config --apiKey ...`). It holds the key; this harness never reads it. "
                 "Nothing was asked of the provider, and nothing was rented.",
    "claude": "this machine has no `claude` command: install Claude Code and log in. The planner and the judge are "
              "sessions of it. Nothing was asked of a model.",
    "docker": "this machine has no `docker` command, and this ticket's suite runs in a test container.",
    "git": "this machine has no `git` command.",
    "ssh": "this machine has no `ssh` command, and the pod is reached over it.",
}


class Refused(Exception):
    """The request is understood and not allowed as given. Exit 3."""


# ======================================================================================================
# The commands. Each takes the parsed arguments and returns (exit code, the result to print).
# ======================================================================================================


def round_(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    version, settings = bootstrap.version(places, args.version)
    tickets = TicketsFolder(places.tickets)
    plan_name = bootstrap.plan_name(version, args.ticket)
    plan_file = places.tickets / args.ticket / "plans" / f"{plan_name}.json"
    run = places.run(args.ticket, args.rep)
    name = bootstrap.run_name(args.ticket, args.rep)

    if (run / "out").exists() and not args.resume:
        raise Refused(f"{run} already ran; move it aside to run again (runs are never overwritten), "
                      f"or pick it up with --resume")
    if args.resume:
        set_aside(run / "out")

    ticket = tickets.ticket(args.ticket)
    ports = bootstrap.real_ports(places, ticket, run, name, version, resume=args.resume,
                                 how_many_judges=settings.judges, judge=settings.judge)

    def stamp(key: str) -> None:
        """The round's start and end go in the session's clock, when a session record was named."""
        if args.record:
            bootstrap.evidence().stamp(args.record, key, args.ticket)

    try:
        with bootstrap.beating(places), ports.tracer.span("cli.round", ticket=args.ticket, rep=args.rep,
                                                           harness_version=args.version, resume=args.resume):
            ports.checker.preflight(ticket)                 # docker must be whole before any pod time is spent
            snapshot_env(run / "out", args.version, version, settings, plan_file, places.repo)
            stamp("round_start")
            try:
                outcome = run_round(ticket, tickets.plan(args.ticket, plan_name), ports, settings, name)
            finally:
                stamp("round_end")                          # the clock stops even when the round dies
    finally:
        spans = close_trail(run, ticket, name, ports.tracer.trace_id)    # the trail is kept whatever happened

    result = {"ticket": args.ticket,
              "run": str(run),
              "outcome": outcome.label,
              "passed": outcome.passed,
              "decided_by_revision": outcome.decided_by,
              "trace_id": ports.tracer.trace_id,
              "spans": spans}
    return (0 if outcome.passed else 1), result


def set_aside(out: Path) -> None:
    """A resumed round starts its records again. What the first try wrote is kept beside them, numbered."""
    if out.exists():
        n = len(list(out.parent.glob("out.before-resume-*"))) + 1
        out.rename(out.parent / f"out.before-resume-{n}")


def close_trail(run: Path, ticket, name: str, trace_id: str) -> int:
    """The model sessions' spans are built with the factory's span builder and joined into the round's own trace:
    one file, <run>/out/spans.jsonl, one trace id. -> how many spans it holds."""
    if not (run / "out").exists():
        return 0
    try:
        write_spans(run, ticket, name)
    except Exception as error:
        # No verifier session to convert is not a reason to lose the rest of the trail.
        note = {"note": f"the session spans were not built: {type(error).__name__}"}
        print(json.dumps(note), file=sys.stderr)
    return join_trace(run / "out", trace_id)


def replay(args) -> tuple[int, dict]:
    places, came_from = bootstrap.saved_round_places(bootstrap.Places(), args.ticket, args.rep)
    saved = RunFolder(places.run(args.ticket, args.rep))
    if not (saved.out / "plan.json").exists():
        raise Refused(f"no saved round at {saved.path}")

    tickets = TicketsFolder(places.tickets)
    scratch = Path(tempfile.mkdtemp(prefix="openfactory-replay-"))
    try:
        places = bootstrap.with_a_repo(places, tickets.ticket(args.ticket), scratch)
        ports = bootstrap.replay_ports(places, saved, scratch)
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    try:
        settings = RoundSettings.from_env(json.loads((saved.out / "env.json").read_text())["env"])
        name = bootstrap.run_name(args.ticket, args.rep)
        with ports.tracer.span("cli.replay", ticket=args.ticket, rep=args.rep):
            report = replay_round(tickets.ticket(args.ticket), tickets.plan_from_run(saved), ports, settings, name,
                                  saved)
        spans = read_spans(ports.store.out / "trace.jsonl")
        if args.keep_trace:
            shutil.copy(ports.store.out / "trace.jsonl", args.keep_trace)
        files = sorted(file.name for file in ports.store.out.iterdir())
    finally:
        ports.workspace.close()
        shutil.rmtree(scratch, ignore_errors=True)

    names = sorted({span["name"] for span in spans})
    result = {"ticket": args.ticket,
              "replayed": report.replayed.label,
              "saved": report.saved.label if report.saved else None,
              "same": report.same,
              "from": came_from,
              "files_written": files,
              "trace_id": ports.tracer.trace_id,
              "spans": len(spans),
              "spans_by_name": {name: sum(span["name"] == name for span in spans) for name in names}}
    return 0, result


def examine(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    ask = [who.strip() for who in args.ask.split(",") if who.strip()]
    only_the_reviewers = ask == ["reviewers"]
    tickets = TicketsFolder(places.tickets)
    ticket = tickets.ticket(args.ticket)

    run = places.runs / args.ticket / f"{'X' if only_the_reviewers else 'K'}-{args.name}"
    if (run / "out").exists():
        raise Refused(f"{run} already ran")
    name = f"{args.ticket}-{run.name.replace('-', '', 1)}".lower()
    ports = bootstrap.examine_ports(places, ticket, run, name, with_pod="reviewers" in ask,
                                    how_many_judges=args.judges, judge=args.judge)

    # Which change: a golden case, a saved diff, or (the control) the factory's own merged change.
    if args.golden:
        diff = (places.golden / "cases" / args.golden / "change.diff").read_text()
        source = f"golden case {args.golden}"
    elif args.diff:
        diff = Path(args.diff).read_text()
        source = args.diff
    else:
        diff = ports.workspace.factory_diff(ticket)
        source = f"the factory's own change, {ticket.base[:10]}..{ticket.factory_head[:10]}"

    plan = tickets.plan(args.ticket, args.plan) if "reviewers" in ask else None
    try:
        with ports.tracer.span("cli.examine", ticket=args.ticket, name=args.name, ask=",".join(ask),
                               change=source):
            with bootstrap.beating(places):
                seen = examine_change(ticket, plan, diff, ports, name, ask)
    finally:
        ports.workspace.close()
        close_trail(run, ticket, name, ports.tracer.trace_id)

    check = reviewers = verdict = None
    if seen.gate is not None:
        check = {"green": seen.gate.before.green, "new_failures": list(seen.gate.before.new_failures)}
    if seen.reviewed is not None:
        reviewers = {"kept": len(seen.reviewed.kept), "dropped": len(seen.reviewed.dropped)}
    if seen.verdict is not None:
        verdict = seen.verdict.answer
    result = {"ticket": args.ticket, "run": str(run), "change": source, "check": check, "reviewers": reviewers,
              "verdict": verdict}
    return 0, result


def plan(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    tickets = TicketsFolder(places.tickets)
    ticket = tickets.ticket(args.ticket)
    if (places.tickets / args.ticket / "plans" / f"{args.name}.json").exists():
        raise Refused(f"{args.ticket} already has a plan named {args.name}: a plan's name is never reused")

    planner, workspace, out = bootstrap.planner(places, ticket, args.name, args.planner,
                                                getattr(args, "trail", None), args.prompt, args.pitfalls)
    with bootstrap.beating(places):
        planned = plan_ticket(ticket, planner, workspace)
    (out / "check.json").write_text(json.dumps(planned.check, indent=1))
    # A kept plan says who made it: a round is traced back to its planner through the plan it was built from.
    made_by = {"planner": planned.check.get("planner"), "model": planned.check.get("model"),
               "prompt": planned.check.get("prompt")}
    kept = None
    if planned.usable:
        kept = tickets.save_plan(args.ticket, args.name, {**planned.plan, "planned_by": made_by})

    result = {"ticket": args.ticket,
              "plan": kept,
              **made_by,
              "usable": planned.usable,
              "parts": planned.check["parts"],
              "too_big": planned.check["too_big"],
              "file_overlap": planned.check["file_overlap"],
              "first_plan_refused": bool(planned.refused_first),
              "usd": planned.check.get("usd"),
              "working_folder": str(out)}
    return (0 if kept else 1), result


def record(args) -> tuple[int, dict]:
    entry = record_step(bootstrap.evidence(), args.step, args.title, args.cmd, args.ins, args.out, args.result,
                        args.note, args.removed)
    named = entry["inputs"] + entry["outputs"]
    result = {"recorded": entry["step"],
              "title": entry["title"],
              "inputs": len(entry["inputs"]),
              "outputs": len(entry["outputs"]),
              "missing": [file["path"] for file in named if file.get("missing")]}
    return 0, result


def audit(args) -> tuple[int, dict]:
    report = audit_ledger(bootstrap.evidence())
    if args.table:
        print("\n".join(report.lines), file=sys.stderr)
    result = {"failures": report.failures,
              "problems": [line.strip() for line in report.lines if line.startswith("   ")],
              "steps": len(bootstrap.evidence().entries())}
    return (1 if report.failures else 0), result


def collect(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    run = str(places.run(args.ticket, args.rep))
    got = collect_session(bootstrap.evidence(args.record), args.record, args.ticket, run, bootstrap.pod_if_any(places))
    result = {"record": got.record,
              "pod_bundle": got.pod_bundle,
              "files_kept": len(got.kept),
              "holdout_text_in": got.holdout_text_in}
    return 0, result


def status(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    run = RunFolder(places.run(args.ticket, args.rep))
    name = bootstrap.run_name(args.ticket, args.rep)
    read = session_status(bootstrap.evidence(), args.record, args.ticket, name, run.timeline(),
                          bootstrap.pod_if_any(places))
    return 0, read


def summary(args) -> tuple[int, dict]:
    rows = []
    for run in bootstrap.all_runs(bootstrap.Places()):
        facts = run.facts()
        rows.append(summary_row(facts["meta"], facts["measures"], facts["score"], facts["score2"], BUILDER_MODEL))
    if args.table:
        print(summary_table(rows), file=sys.stderr)
    return 0, {"runs": len(rows), "rows": rows}


def every_row(places, wanted: Objectives, ticket: str = "", kind: str = "") -> tuple[list[dict], dict, dict]:
    """-> (a row for each run asked for, oldest first, marked good or not; each of those runs' spans by its
    folder; and, for the runs the model server was sampled during, the server in steps of time)"""
    rows, traces, serving = [], {}, {}
    server = bootstrap.server_samples()
    tickets = TicketsFolder(places.tickets)
    for run, version in bootstrap.every_run(places):
        records = run.records()
        entry = tickets.manifest.get(run.path.parent.name)
        if entry:
            records.update(ticket_profile=tickets.profile(run.path.parent.name),
                           critical=tickets.critical(entry.get("repo", "")))
        name = (run.path.parent.name, run.path.name, str(run.path))
        timed = round_row(*name, {**records, "version": version})
        if (ticket and timed["ticket"] != ticket) or (kind and timed["kind"] != kind):
            continue
        start, samples = at(timed["started_utc"]), []
        if start and timed["round_s"] and timed["kind"] == "round":
            samples = server.during(start, start + timed["round_s"])
            records.update(server_samples=samples, usd_per_hour=server.price_during(start))
        rows.append(marked(round_row(*name, {**records, "version": version}), wanted))
        traces[name[2]] = records["spans"]
        serving[name[2]] = serving_in_time(samples, start) if samples else []
    return sorted(rows, key=lambda row: row["started_utc"] or ""), traces, serving


def objectives(args) -> Objectives:
    return Objectives(max_minutes=args.max_minutes, max_judge_usd=args.max_judge_usd,
                      retries_count=not args.first_verdict_only)


def rounds(args) -> tuple[int, dict]:
    wanted = objectives(args)
    rows, _, _ = every_row(bootstrap.Places(), wanted, args.ticket, args.kind)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text("".join(json.dumps(row) + "\n" for row in rows))
    if args.table:
        print(rounds_table(rows), file=sys.stderr)
    return 0, {"runs": len(rows), "goodput": goodput(rows, wanted), "columns": COLUMNS, "kept": args.out,
               "rows": rows}


def findings(args) -> tuple[int, dict]:
    """Every finding the judge wrote, one row each, for writing a pitfalls file from (prompts/pitfalls.*.md)."""
    rows = []
    for run, _ in bootstrap.every_run(bootstrap.Places()):
        records = run.records()
        ticket, name = run.path.parent.name, run.path.name
        kind = round_row(ticket, name, str(run.path), {**records, "version": None})["kind"]
        if (args.ticket and ticket != args.ticket) or (args.kind and kind != args.kind):
            continue
        rows += judge_findings(ticket, name, kind, records.get("scores") or [])
    if args.severity:
        rows = [row for row in rows if row["severity"] in args.severity]
    usable = [row for row in rows if not row["from_holdout"]]
    by = lambda field: dict(sorted(Counter(row[field] for row in rows).items(), key=lambda kv: -kv[1]))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text("".join(json.dumps(row) + "\n" for row in rows))
    return 0, {"findings": len(rows), "from_holdout": len(rows) - len(usable), "by_severity": by("severity"),
               "by_ticket": by("ticket"), "kept": args.out, "rows": rows}


def profile(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    tickets, workspace, history = bootstrap.profiling(places)
    wanted = args.tickets or sorted(key for key, entry in tickets.manifest.items()
                                    if isinstance(entry, dict) and entry.get("repo"))
    kept = {}
    for ticket_id in wanted:
        made = profile_ticket(tickets.ticket(ticket_id), tickets, workspace, history)
        reference = made["reference"] or {}
        kept[ticket_id] = {"profile": tickets.save_profile(ticket_id, made),
                           "has_reference_change": bool(reference),
                           "files": reference.get("files"), "hunks": reference.get("hunks"),
                           "lines_changed": reference.get("lines_changed"), "composite": reference.get("composite"),
                           "critical": reference.get("critical"), "criteria": made["text"]["criteria"]}
    return 0, {"tickets": len(kept), "kept": kept}


def preflight_(args) -> tuple[int, dict]:
    """The check is on the profile as it is worked out now, not on the one last kept."""
    places = bootstrap.Places()
    tickets, workspace, history = bootstrap.profiling(places)
    made = profile_ticket(tickets.ticket(args.ticket), tickets, workspace, history)
    checked = preflight(made, args.plan)
    return (0 if checked["ready"] else 1), {"ticket": args.ticket, **checked}


def spec_cases(args) -> tuple[int, dict]:
    cases = bootstrap.GitCases(bootstrap.Places().repo, folder=bootstrap.Places().cases)
    listed = [cases.case(folder) for folder in cases.names()]
    kept = [case for case in listed if case.is_a_ticket_case or args.all]
    rows = [{"case": case.folder, "kind": case.kind, "expected": len(case.expected), "must_not": len(case.must_not),
             "reads_it_needed": len(case.access), "time_budget_min": case.time_budget_min,
             "tickets": list(case.tickets), "question": case.question} for case in kept]
    return 0, {"cases": len(rows), "of": len(listed), "rows": rows}


def write_spec_(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    cases, writer, grader, out = bootstrap.spec_writing(places, args.case, args.name, args.writer,
                                                        grade=not args.no_grade, trail=getattr(args, "trail", None))
    if (out / "draft.json").exists():
        raise Refused(f"{out} already has a draft: a name is never reused")
    with bootstrap.beating(places):
        written = write_spec(cases.case(args.case), cases, writer, grader)
    draft = written.draft
    (out / "ticket.md").write_text(draft.ticket_md)
    kept = {"case": args.case, "commit": written.commit, "writer": draft.usage, "facts": list(draft.facts),
            "not_read": list(draft.not_read), "ask_a_person": list(draft.ask_a_person), "score": written.score,
            "marks": written.marks, "text": written.text, "flags": written.flags}
    (out / "draft.json").write_text(json.dumps(kept, indent=1))
    result = {"case": args.case, "folder": str(out), "ticket": str(out / "ticket.md"), "commit": written.commit[:12],
              "writer": draft.usage, "grader": (written.marks or {}).get("usage"), "score": written.score,
              "ticket_words": written.text["words"], "ticket_criteria": written.text["criteria"],
              "facts": len(draft.facts), "not_read": len(draft.not_read), "ask_a_person": len(draft.ask_a_person),
              "flags": [flag["flag"] for flag in written.flags]}
    return (0 if draft.ticket_md else 1), result


def charts(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    wanted = objectives(args)
    rows, traces, serving = every_row(places, wanted)
    figures = chart_data(rows, traces, time.strftime("%F %H:%M", time.gmtime()), wanted, serving)
    page = write_page(figures, Path(args.out) if args.out else places.runs / "charts" / "index.html")
    return 0, {"page": str(page),
               "runs": len(rows),
               "goodput": figures["goodput"],
               "counts": figures["counts"],
               "changes_judged_more_than_once": len(figures["same_change_judged"]),
               "of_those_split": sum(not entry["all_agree"] for entry in figures["same_change_judged"]),
               "rounds_drawn_along_their_clock": len(figures["round_in_time"])}


def prepare_pod_(args) -> tuple[int, dict]:
    places = bootstrap.Places()
    version, _ = bootstrap.version(places, args.version)
    model, model_file = bootstrap.model_on_pod(version)         # refused here when the model cannot run this version
    tickets = TicketsFolder(places.tickets)
    pod, kits, checker, trail = bootstrap.pod_setup(places, args.ip, args.port, args.version)
    where = f"{args.ip}:{args.port}"
    if args.record:
        bootstrap.evidence().stamp(args.record, "setup_start", harness_version=args.version,
                                   tickets=list(args.tickets))

    say = lambda line: print(line, file=sys.stderr, flush=True)
    with trail.span("cli.prepare-pod", pod=where, harness_version=args.version, tickets=",".join(args.tickets)):
        kept = places.runs / "engine-cache" / f"{args.version}.tgz"
        cache = EngineCache(str(kept), kept.exists() and kept.stat().st_size > 0)
        # A failed setup's logs go beside the session's records, or under runs/ when there is no record.
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        logs = (bootstrap.ROOT / "runs" / "records" / args.record / f"failed-setup-{stamp}" if args.record
                else places.runs / "failed-setup" / stamp)
        ready = prepare_pod([tickets.ticket(t) for t in args.tickets], pod, kits, checker, version["pod_env"],
                            bootstrap.engine_of(version), time.sleep, say=say, cache=cache, keep_logs_in=str(logs),
                            model_file=model_file)

    result = {"pod": where,
              "version": args.version,
              "kit": ready.kit.folder,
              "kit_megabytes": ready.kit.megabytes,
              "setup_polls": ready.setup_polls,
              "suite_on_pod": ready.suite_on_pod,
              "engine": bootstrap.engine_of(version).name,
              "model": model.name,
              "trace_id": trail.trace_id,
              "trace": str(trail.path)}
    return 0, result


def quote_machine_(args) -> tuple[int, dict]:
    quote = quote_machine(bootstrap.provider(args.provider), bootstrap.machine_spec(args.machine))
    result = {"provider": quote.provider,
              "machine": quote.spec.name,
              "gpu": quote.spec.gpu,
              "usd_per_hour": quote.usd_per_hour,
              "available": quote.available,
              "note": quote.note}
    return 0, result


def machines(args) -> tuple[int, dict]:
    every = bootstrap.provider(args.provider).machines()
    shown = every if args.all else [machine for machine in every if machine.billing]
    result = {"provider": args.provider,
              "billing": sum(1 for machine in every if machine.billing),
              "machines": [as_json(machine) for machine in shown]}
    return 0, result


def rent_machine_(args) -> tuple[int, dict]:
    """The one command that spends GPU money. The price that was agreed to must be given, every time."""
    say = lambda line: print(line, file=sys.stderr, flush=True)
    provider, spec = bootstrap.provider(args.provider), bootstrap.machine_spec(args.machine)
    refusal = why_not_start(bootstrap.laptop(), args.on_battery, rounds=not args.no_rounds)
    if refusal:
        raise NotRented(refusal)
    machine = rent_machine(provider, spec, args.name, args.approved_usd_per_hour, time.sleep, say)
    if args.record:
        bootstrap.evidence().stamp(args.record, "machine_rented", machine=machine.id, provider=machine.provider,
                                   usd_per_hour=machine.usd_per_hour)
    try:
        arm_self_stop(bootstrap.pod_at(machine.ip, machine.port), str(bootstrap.SELF_STOP_SCRIPT),
                      provider.stop_from_inside(machine.id), args.self_stop_minutes)
    except Exception as error:
        # A machine that cannot stop itself is not kept: it is stopped now, from here.
        stop_machine(provider, machine.id, time.sleep, say)
        raise NotRented(f"{machine.id} could not be given its self-stop ({error}); it was stopped") from error
    say(f"  {machine.id} stops itself after {args.self_stop_minutes:g} minutes without a heartbeat")
    return 0, {**as_json(machine), "self_stop_minutes": args.self_stop_minutes}


def stop_machine_(args) -> tuple[int, dict]:
    say = lambda line: print(line, file=sys.stderr, flush=True)
    machine = stop_machine(bootstrap.provider(args.provider), args.id, time.sleep, say)
    if args.record:
        bootstrap.evidence().stamp(args.record, "machine_stopped", machine=machine.id)
    return 0, as_json(machine)


def as_json(machine) -> dict:
    return {"id": machine.id,
            "provider": machine.provider,
            "name": machine.name,
            "state": machine.state,
            "billing": machine.billing,
            "ip": machine.ip,
            "port": machine.port,
            "usd_per_hour": machine.usd_per_hour}


def capabilities(args) -> tuple[int, dict]:
    """Every command, its arguments and what it returns, read from the parser itself so it cannot go stale."""
    commands = {}
    for name, command in parser()._subparsers._group_actions[0].choices.items():
        arguments = [{"name": a.option_strings[0] if a.option_strings else a.dest,
                      "required": a.required or not a.option_strings,
                      "help": a.help}
                     for a in command._actions if a.dest != "help"]
        commands[name] = {"does": command.description, "returns": RETURNS.get(name, {}), "arguments": arguments}
    result = {"program": "python3 -m openfactory",
              "run_from": "harness/",
              "output": "one JSON object on stdout; an error is one JSON object on stderr",
              "exit_codes": {str(code): meaning for code, meaning in EXIT.items()},
              "commands": commands}
    return 0, result


# ======================================================================================================
# What each command's result holds. `capabilities` prints this; tests/cli/ holds every command to it.
# ======================================================================================================

ITS_TRACE = {"trace_id": "the trace this command left", "trace": "the file its spans are in"}

MACHINE = {"id": "the provider's id for it", "provider": "who it is rented from", "name": "the name it was given",
           "state": "starting, running, stopped or gone", "billing": "true while it costs money",
           "ip": "its ssh address, once it answers", "port": "its ssh port",
           "usd_per_hour": "what it costs while it bills (GPU cash)"}

RETURNS = {
    "round": {
        "ticket": "the ticket id",
        "run": "the round's folder",
        "outcome": "PASS: ready to merge | FAIL: needs a person (draft PR)",
        "passed": "true or false",
        "decided_by_revision": "1, or 2 when the verdict after the retry decided",
        "trace_id": "the round's trace: every span in <run>/out/spans.jsonl carries it",
        "spans": "how many"},
    "replay": {
        "ticket": "the ticket id",
        "replayed": "the outcome the round reached this time",
        "saved": "the outcome it reached when it ran",
        "same": "true when both passed or both failed on the same revision",
        "from": "where the saved round was read: this machine's runs folder, or the round kept with the harness",
        "files_written": "the record files the replay wrote",
        "trace_id": "the replay's trace",
        "spans": "how many",
        "spans_by_name": "how many of each"},
    "prepare-pod": {
        "pod": "ip:port",
        "version": "the harness version used",
        "kit": "where the kit was built here",
        "kit_megabytes": "size of the repo archive",
        "setup_polls": "how many times the pod was asked before setup finished (15 s apart)",
        "suite_on_pod": "per ticket, true when the pod's suite run matched docker's on the bare base",
        "engine": "the inference engine the version runs on",
        "model": "the model it serves (harness/models/<name>.json)",
        **ITS_TRACE},
    "quote-machine": {
        "provider": "who was asked",
        "machine": "the machine spec (harness/machines/<name>.json)",
        "gpu": "its GPU",
        "usd_per_hour": "the live price",
        "available": "true when the provider has one free now",
        "note": "the provider's own words on stock and place"},
    "machines": {
        "provider": "who was asked",
        "billing": "how many machines cost money right now",
        "machines": "the billing ones, or every one with --all"},
    "rent-machine": {**MACHINE, "self_stop_minutes": "it stops itself after this long without a heartbeat"},
    "stop-machine": MACHINE,
    "examine": {
        "ticket": "the ticket id",
        "run": "the folder the records were written to",
        "change": "which change was examined",
        "check": "null if not asked, else {green, new_failures}",
        "reviewers": "null if not asked, else {kept, dropped}",
        "verdict": "null if not asked, else pass | fix | incomplete"},
    "plan": {
        "ticket": "the ticket id",
        "plan": "where the plan was kept, or null when it was not usable",
        "planner": "which planner made it, by its name",
        "model": "the model that planner asked",
        "prompt": "the prompt file it was given",
        "usable": "true or false",
        "parts": "how many",
        "too_big": "parts that break the size rule",
        "file_overlap": "files two parts both own",
        "first_plan_refused": "true when the planner was asked a second time",
        "usd": "what the planner cost",
        "working_folder": "its prompt, log and check",
        **ITS_TRACE},
    "record": {
        "recorded": "the step",
        "title": "its title",
        "inputs": "how many",
        "outputs": "how many",
        "missing": "named files that are not there",
        **ITS_TRACE},
    "audit": {
        "failures": "files missing or changed with the recorded version nowhere in git; exit 1 when above 0",
        "problems": "one line each",
        "steps": "ledger entries read"},
    "collect": {
        "record": "the record folder",
        "pod_bundle": "false when the pod no longer answered",
        "files_kept": "how many",
        "holdout_text_in": "readable copies that carry holdout text: should be empty",
        **ITS_TRACE},
    "status": {
        "record": "the record folder",
        "ticket": "the ticket id",
        "with_setup_min": "minutes since setup started",
        "without_setup_min": "minutes since the round started (ticket to verdict)",
        "last_stage_finished": "a stage name",
        "stages_finished": "in order",
        "sessions": "per session figures from the pod, or null with no pod"},
    "summary": {
        "runs": "how many",
        "rows": "one object per run, with the columns the lab has always printed"},
    "rounds": {
        "runs": "how many",
        "goodput": "of the rounds with an outcome, the share that ended PASS within the objectives, with the counts",
        "columns": "each column of a row and what it means",
        "kept": "the file the rows were also written to, or null",
        "rows": "one flat object per run: what it ran with beside what came of it"},
    "findings": {
        "findings": "how many",
        "from_holdout": "how many came from a verdict that failed a holdout check: never put these in a pitfalls file",
        "by_severity": "how many of each severity",
        "by_ticket": "how many for each ticket",
        "kept": "the file the rows were also written to, or null",
        "rows": "one per finding: ticket, run, kind, revision, verdict, severity, where, detail, from_holdout"},
    "profile": {
        "tickets": "how many were profiled",
        "kept": "for each: where its profile was kept, whether it has a reference change, and the headline counts"},
    "preflight": {
        "ticket": "the ticket id",
        "ready": "true when nothing was warned about",
        "flags": "each thing seen: its level (warn or note), what it is, and why it matters",
        "expects": "what the check took the change to be: files, criteria, holdouts, the plan"},
    "spec-cases": {
        "cases": "how many are listed",
        "of": "how many cases there are in all",
        "rows": "each case: its kind, how many facts and wrong answers it has, the reads it needed, its tickets"},
    "write-spec": {
        "case": "the case",
        "folder": "where the draft, the ticket, the marks and both sessions' logs are",
        "ticket": "the ticket the writer wrote",
        "commit": "the repo commit the writer read",
        "writer": "who wrote it, the model, cost, turns, seconds",
        "grader": "the same for the grader, or null when it was not graded",
        "score": "expected facts found of the total, wrong answers given, or null when it was not graded",
        "ticket_words": "the ticket's length",
        "ticket_criteria": "acceptance criteria counted in it",
        "facts": "facts the writer says the ticket rests on",
        "not_read": "things it says it could not reach",
        "ask_a_person": "questions it leaves for a person",
        "flags": "what a preflight says of the ticket's text",
        **ITS_TRACE},
    "charts": {
        "page": "the file to open in a browser",
        "runs": "how many runs it draws",
        "goodput": "the page's headline: the share of rounds that were good, the counts, and why the rest missed",
        "counts": "runs, rounds, rounds with an outcome, rounds passed, controls, verdicts",
        "changes_judged_more_than_once": "how many",
        "of_those_split": "how many of them got different answers",
        "rounds_drawn_along_their_clock": "rounds whose trace has the builder's steps"},
    "capabilities": {
        "commands": "this listing"},
}


# ======================================================================================================
# The parser: each command's one-line description and its arguments.
# ======================================================================================================




def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="openfactory", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = p.add_subparsers(dest="command", required=True)
    for add in (the_round_command, the_examine_command, the_plan_command, the_record_command, the_audit_command,
                the_collect_command, the_status_command, the_summary_command, the_rounds_command, the_findings_command,
                the_profile_command,
                the_preflight_command, the_spec_commands,
                the_charts_command,
                the_replay_command,
                the_machine_commands, the_prepare_pod_command, the_capabilities_command):
        add(commands)
    return p


def the_round_command(commands) -> None:
    c = commands.add_parser("round", description="Run one real round of a ticket: build on the pod, check, "
                            "review, judge, retry once, CI. Costs GPU time.")
    c.add_argument("ticket", help="a ticket in tickets/, for example DEMO-001")
    c.add_argument("rep", help="which run of that ticket this is; its folder is D-<rep>")
    c.add_argument("--version", required=True, help="a harness version: a file in versions/, without .json")
    c.add_argument("--resume", action="store_true", help="pick up a round whose laptop side stopped: sessions "
                   "already on the pod are fetched, not started again; the checks and the verdict run again")
    c.add_argument("--record", help="the session's record folder (S40): the round's start and end are stamped "
                   "in its clock")
    c.set_defaults(run=round_)




def the_examine_command(commands) -> None:
    c = commands.add_parser("examine", description="Put a change that already exists in front of the checks, "
                            "the reviewers or the judge, and record what they say. Nothing is built, repaired or "
                            "fixed. With no --diff or --golden it is the control: the factory's own merged "
                            "change, which should pass.")
    c.add_argument("ticket", help="the ticket the change is for")
    c.add_argument("name", help="a name for this look; its folder is K-<name>, or X-<name> when only the "
                   "reviewers are asked")
    c.add_argument("--ask", default="check,judge", help="who is asked, comma-separated: check, reviewers, judge "
                   "(default: check,judge)")
    c.add_argument("--diff", help="a saved change, as a diff file against the ticket's base")
    c.add_argument("--golden", help="a case of the golden set (evals/golden/cases/<id>), in place of --diff")
    c.add_argument("--plan", default="s29", help="the plan the reviewers are split by (default: s29)")
    c.add_argument("--judges", type=int, default=1, help="how many judges are asked; the change passes when "
                   "most pass (default: 1)")
    c.add_argument("--judge", default="claude", help="which judge, by name (default: claude, the Opus verifier)")
    c.set_defaults(run=examine)


def the_plan_command(commands) -> None:
    c = commands.add_parser("plan", description="Have the planner divide a ticket into parts for the builders. "
                            "A plan whose parts are too big is refused and planned once more. With the Opus "
                            "planner it costs about a dollar of Claude and no GPU.")
    c.add_argument("ticket", help="a ticket in tickets/")
    c.add_argument("name", help="a name for the plan; it is kept as tickets/<ticket>/plans/<name>.json and a "
                   "name is never reused")
    c.add_argument("--planner", default="claude", help="which planner, by name (default: claude, the Opus "
                   "planner)")
    c.add_argument("--prompt", default="", help="a planner prompt file in prompts/ other than the default "
                   "(for trying a new one; the kept plan records which made it)")
    c.add_argument("--pitfalls", default="", help="a pitfalls file in prompts/ (pitfalls.p1.md) for a prompt that "
                   "takes one (planner.p5.md): the planner puts its rules on the parts they apply to")
    c.set_defaults(run=plan)


def the_record_command(commands) -> None:
    c = commands.add_parser("record", description="Append one step to the evidence ledger: its commands, every "
                            "input and output file with its sha256, the commits and the tool versions. The ledger "
                            "is append-only; a correction is a new step.")
    c.add_argument("step", help="the step's name, for example S40")
    c.add_argument("title", help="one line on what was done")
    c.add_argument("--cmd", action="append", default=[], help="a command that was run (repeat for more)")
    c.add_argument("--in", dest="ins", action="append", default=[],
                   help="an input file or folder (repeat for more)")
    c.add_argument("--out", action="append", default=[], help="an output file or folder (repeat for more)")
    c.add_argument("--removed", action="append", default=[], help="a file or folder this step retired on "
                   "purpose, from the repo root (repeat for more)")
    c.add_argument("--result", default="", help="what came of it")
    c.add_argument("--note", default="")
    c.set_defaults(run=record)


def the_audit_command(commands) -> None:
    c = commands.add_parser("audit", description="Check the evidence ledger against the disk: every output file a "
                            "step names must still be there with the recorded hash, or have been rewritten by a "
                            "later step, or have its recorded version in git.")
    c.add_argument("--table", action="store_true", help="also print the full table on stderr, one line per step")
    c.set_defaults(run=audit)


def the_collect_command(commands) -> None:
    c = commands.add_parser("collect", description="Copy everything a round produced into runs/records/<record>/, "
                            "with the pod's metrics and logs when the pod still answers. Run it before the pod is "
                            "stopped.")
    c.add_argument("record", help="the session's record folder, for example S40")
    c.add_argument("ticket")
    c.add_argument("rep")
    c.set_defaults(run=collect)


def the_status_command(commands) -> None:
    c = commands.add_parser("status", description="One read of a running round: both wall clocks, the stages "
                            "finished, and each session's steps, tokens, reads, edits and tests as counted on the "
                            "pod.")
    c.add_argument("record", help="the session's record folder, for example S40")
    c.add_argument("ticket")
    c.add_argument("rep")
    c.set_defaults(run=status)


def the_summary_command(commands) -> None:
    c = commands.add_parser("summary", description="One row of figures per run on this machine: time, tokens, the "
                            "gate, the verdict, holdouts, cost.")
    c.add_argument("--table", action="store_true", help="also print the rows as a markdown table on stderr, for "
                   "reading")
    c.set_defaults(run=summary)


def the_objectives(c) -> None:
    """What a round must meet to count as good: goodput is the share of rounds that do."""
    c.add_argument("--max-minutes", type=float, default=60, help="goodput: a good round ends PASS within this "
                   "many minutes, ticket to verdict (default: 60)")
    c.add_argument("--max-judge-usd", type=float, help="goodput: and with no more than this much imputed judge "
                   "cost (default: no limit)")
    c.add_argument("--first-verdict-only", action="store_true", help="goodput: a PASS that needed a retry is not "
                   "good (default: it is, as the factory allows one retry)")


def the_rounds_command(commands) -> None:
    c = commands.add_parser("rounds", description="One row per run on this machine, with what it ran with (planner, "
                            "model, engine, agent program, judge, how many judges) beside what came of it (verdicts, "
                            "times, tokens, the judge's cost): the table experiments are compared from. Free.")
    c.add_argument("--ticket", help="only this ticket's runs")
    c.add_argument("--kind", choices=("round", "control", "reviewers only", "old arm"), help="only runs of this kind")
    c.add_argument("--out", help="also keep the rows in this file, one JSON object per line")
    c.add_argument("--table", action="store_true", help="also print some columns as a markdown table on stderr")
    the_objectives(c)
    c.set_defaults(run=rounds)


def the_findings_command(commands) -> None:
    c = commands.add_parser("findings", description="Every finding the judge wrote for the runs on this machine, one "
                            "row each: what a pitfalls file for the planner and the builder is written from. Free.")
    c.add_argument("--ticket", help="only this ticket's runs")
    c.add_argument("--kind", default="round", choices=("round", "control", "reviewers only", "old arm"),
                   help="only runs of this kind (default: round)")
    c.add_argument("--severity", action="append", choices=("blocker", "should_fix", "note"),
                   help="only findings of this severity (repeat for more; default: every one)")
    c.add_argument("--out", help="also keep the rows in this file, one JSON object per line")
    c.set_defaults(run=findings)


def the_profile_command(commands) -> None:
    c = commands.add_parser("profile", description="Work out what each ticket is up against and keep it beside the "
                            "ticket (tickets/<ticket>/profile.json): how scattered and how big its reference change "
                            "is, which critical paths it touches, its files' past as of the base, its text, and what "
                            "each of its plans foresaw. Reads the repo's git history. Free.")
    c.add_argument("tickets", nargs="*", help="tickets to profile (default: every ticket in the manifest)")
    c.set_defaults(run=profile)


def the_preflight_command(commands) -> None:
    c = commands.add_parser("preflight", description="Check a ticket before a round is spent on it: what in its "
                            "profile is known to go with trouble (no criteria, seven files or more, a plan that "
                            "misses files, critical paths). Refuses nothing; exit 1 when it warns. Free.")
    c.add_argument("ticket", help="a ticket in tickets/")
    c.add_argument("--plan", help="the plan the round would be built from: its files and its foresight are checked")
    c.set_defaults(run=preflight_)


def the_spec_commands(commands) -> None:
    c = commands.add_parser("spec-cases", description="List the investigation cases a spec writer can be tested on: "
                            "the ticket cases of the operations repo (pre-ticket, agent-ticket). Free.")
    c.add_argument("--all", action="store_true", help="every case, not only the ticket cases")
    c.set_defaults(run=spec_cases)

    c = commands.add_parser("write-spec", description="Have a spec writer answer one investigation case: it is told "
                            "the trigger and the question, reads the repo as it stood before the case's day, and "
                            "writes a ticket. A grader then marks the ticket against the case's answer. About a "
                            "dollar or two of Claude with the Claude writer; no GPU.")
    c.add_argument("case", help="a case's folder name, from spec-cases")
    c.add_argument("name", help="a name for this try; its records go in <runs>/specs/<case>/<name>/")
    c.add_argument("--writer", default="claude", help="which spec writer, by name (default: claude; open-weight "
                   "is the same writer with the pod's model answering)")
    c.add_argument("--no-grade", action="store_true", help="write the ticket and do not mark it")
    c.set_defaults(run=write_spec_)


def the_charts_command(commands) -> None:
    c = commands.add_parser("charts", description="Draw every run on this machine as one page that opens in a "
                            "browser: rounds by ticket and outcome, rounds in time, the same change judged more "
                            "than once, one round along its own clock, and the table. Free.")
    c.add_argument("--out", help="where to write the page (default: <runs>/charts/index.html)")
    the_objectives(c)
    c.set_defaults(run=charts)


def the_replay_command(commands) -> None:
    c = commands.add_parser("replay", description="Run a saved round again with the pod, the suite, CI and the "
                            "judge answered from its folder. Free.")
    c.add_argument("ticket", help="the ticket of the saved round")
    c.add_argument("rep", help="which run of it")
    c.add_argument("--keep-trace", help="a file to copy the replay's spans to; without it they are counted and "
                   "thrown away with the rest")
    c.set_defaults(run=replay)


def the_prepare_pod_command(commands) -> None:
    c = commands.add_parser("prepare-pod", description="Make a running pod ready for rounds: send the kit, run "
                            "its setup, start the model server, and check its suite run against docker. The pod "
                            "must already be rented and started.")
    c.add_argument("ip", help="the pod's direct ssh address (pod/addr.sh reads it)")
    c.add_argument("port", type=int, help="its ssh port")
    c.add_argument("tickets", nargs="+", help="the ticket to set up for; more tickets share the pod and must "
                   "share its factory snapshot and suite")
    c.add_argument("--version", required=True, help="a harness version: it names the model, the server and "
                   "their settings")
    c.add_argument("--record", help="the session's record folder (S40): the start of setup is stamped in its "
                   "clock")
    c.set_defaults(run=prepare_pod_)


def the_machine_commands(commands) -> None:
    def a_machine_command(name: str, run, description: str):
        c = commands.add_parser(name, description=description)
        c.add_argument("--provider", default="runpod", help="who to ask (default: runpod)")
        c.set_defaults(run=run)
        return c

    c = a_machine_command("quote-machine", quote_machine_, "Read the live price and stock of a machine. Free.")
    c.add_argument("--machine", default="rtx-pro-6000-96gb", help="a spec in harness/machines/ (default: the "
                   "lab's machine)")

    c = a_machine_command("machines", machines, "List the machines that cost money right now. Free.")
    c.add_argument("--all", action="store_true", help="the stopped ones too")

    c = a_machine_command("rent-machine", rent_machine_, "Rent a machine and wait until it answers over ssh. "
                          "THIS COSTS MONEY. Refused without an agreed price, above it, with no stock, or while "
                          "another machine is billing.")
    c.add_argument("name", help="a name for the machine, such as the session (s41)")
    c.add_argument("--approved-usd-per-hour", type=float, required=True, help="the hourly price that was agreed "
                   "to; a higher live price is refused")
    c.add_argument("--machine", default="rtx-pro-6000-96gb", help="a spec in harness/machines/")
    c.add_argument("--record", help="the session's record folder: the rent is stamped in its clock")
    c.add_argument("--self-stop-minutes", type=float, default=15, help="the machine stops itself after this long "
                   "without hearing from this laptop (default: 15)")
    c.add_argument("--on-battery", action="store_true", help="rent although this laptop is on battery")
    c.add_argument("--no-rounds", action="store_true", help="rent for work that runs no rounds: this laptop's docker "
                   "is not checked first")

    c = a_machine_command("stop-machine", stop_machine_, "Stop a machine and read back that it no longer bills.")
    c.add_argument("id", help="the provider's id for it")
    c.add_argument("--record", help="the session's record folder: the stop is stamped in its clock")


def the_capabilities_command(commands) -> None:
    c = commands.add_parser("capabilities", description="List every command, its arguments, what it returns "
                            "and the exit codes, as JSON.")
    c.set_defaults(run=capabilities)


# ======================================================================================================
# main
# ======================================================================================================


def main(argv=None) -> int:
    args = parser().parse_args(argv)                        # argparse exits 2 by itself on a bad command line
    try:
        if args.command in CHANGES_SOMETHING:
            code, result = run_with_its_own_trail(args)
        else:
            code, result = args.run(args)
    except FileNotFoundError as error:
        if error.filename in NEEDED_PROGRAMS:
            return fail(4, "not_ready", RuntimeError(NEEDED_PROGRAMS[error.filename]))
        return fail(3, "refused", error)
    except (Refused, NotRented, ValueError, KeyError) as error:
        return fail(3, "refused", error)
    except (PodError, DockerError, PodNotReady, ProviderError, StillBilling) as error:
        return fail(4, "not_ready", error)
    print(json.dumps(result))
    return code


def run_with_its_own_trail(args) -> tuple[int, dict]:
    """A command with no run folder: its trail goes to <runs>/traces/, and its result says where."""
    trail = bootstrap.command_trail(bootstrap.Places(), args.command)
    given = {key: value for key, value in vars(args).items()
             if isinstance(value, (str, int, bool)) and key != "command"}
    args.trail = trail                                  # so what the command calls can be a span under its own
    with trail.span(f"cli.{args.command}", **given):
        code, result = args.run(args)
    result.update(trace_id=trail.trace_id, trace=str(trail.path))
    return code, result


def fail(code: int, kind: str, error: Exception) -> int:
    print(json.dumps({"error": kind, "message": str(error)}), file=sys.stderr)
    return code
