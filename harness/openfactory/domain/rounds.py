"""One row per run, with what it ran with beside what came of it: the table experiments are read from.

`summary` prints the columns the lab has always printed. This is wider and flat, for setting any two runs beside
each other by what differed between them: who planned, who built, on what, who judged, how many judges; and then
the verdicts, the times, the work and the judge's cost. Pure: saved records in, one flat row out.

A run from before a record existed has None in that column. Nothing is guessed, with two exceptions that are
facts about the lab's history and are said in COLUMNS: before a plan recorded who made it, and before a version
could name a judge, there was one planner and one judge.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from .failures import why_not_passed
from .profile import change_profile, foreseen
from .serving import serving_summary
from .summary import times_from

KINDS = {"D": "round", "K": "control", "X": "reviewers only"}
THE_ONLY_ONE_THERE_WAS = "claude"

COLUMNS = {
    "ticket": "the ticket",
    "run": "the run's folder name: D-5, K-panel3-d5",
    "kind": "round (plan, build, judge) | control (a saved change examined) | reviewers only",
    "started_utc": "when it started",
    "version": "the harness version it ran with; None before versions were recorded in the run",
    "model": "the builder's model, from that version",
    "engine": "the inference engine that served it",
    "agent_program": "the program the builder's sessions ran in",
    "planner": "who made the plan; `claude` for a plan from before plans recorded it",
    "planner_model": "the planner's model, when the plan records it",
    "plan": "the plan's name",
    "judge": "who judged; `claude` for a run from before a version could name one",
    "judge_model": "the judge's model, when it is not Claude's",
    "judges": "how many judges gave each verdict",
    "reviewers_each": "reviewers on each share",
    "review_split": "per-part | whole",
    "max_retries": "retries allowed",
    "good": "goodput: True when the round ended PASS within every objective, False when it missed, None when it "
            "is not counted (not a round, or no outcome recorded). Set by domain/goodput.py.",
    "missed_because": "why a round that is counted was not good",
    "result": "PASS | FAIL for a round that reached its outcome",
    "verdicts": "each revision's verdict in order: fix→pass",
    "first_verdict": "the first revision's",
    "last_verdict": "the last revision's",
    "revisions": "how many revisions were judged",
    "panel_passes": "of a panel on the last revision, how many passed it",
    "seat_verdicts": "every judge's own answer: seats apart by |, revisions by →. fix|fix|pass→pass",
    "changes": "a short hash of each revision's diff, in order: the same change judged twice has the same hash",
    "holdouts_passed": "holdout checks the last verdict found passing",
    "holdouts_total": "holdout checks there were",
    "suite_ok": "the suite on the last revision",
    "ci_green": "CI on the deciding change, when it ran",
    "round_s": "the whole run, start to end",
    "build_s": "the build",
    "wall_to_green_s": "from the start until the change was first green",
    "judge_s": "every verdict's time, summed (a panel's judges one after another)",
    "sessions": "sessions on the pod",
    "builder_steps": "model steps in those sessions",
    "builder_tokens_in": "tokens read by the builder's model",
    "builder_tokens_out": "tokens written by it",
    "peak_context": "the largest context any one step read",
    "judge_usd": "the verdicts' imputed Claude cost, summed; 0 for a judge on the pod. Never GPU cash.",
    "usd_per_hour": "the rented machine's price, when the session recorded it",
    "gpu_usd": "GPU cash for the round's own time at that price, without pod setup. Never summed with judge_usd.",
    "server_tokens_per_s": "the model server while the round ran: tokens written per second, all sessions together",
    "server_requests": "requests the server finished",
    "requests_per_min": "the same, per minute",
    "ttft_s": "mean time to the first token of a request",
    "itl_ms": "mean gap between tokens",
    "e2e_request_s": "mean time for one whole request",
    "queue_s": "mean time a request waited before it was served",
    "cache_hit_share": "of the tokens the server read, the share it already had",
    "peak_running": "the most requests it served at once",
    "waiting_share": "the share of samples with any request queued",
    "lab_commit": "the lab's commit it ran at",
    "trace_id": "its trace",
    "folder": "where its records are",
}


# What is counted about a change, the same for the ticket's reference change and for a run's own.
OF_A_CHANGE = {
    "files": "files touched",
    "dirs": "directories touched",
    "apps": "apps (apps/<name>, or a top folder) touched",
    "hunks": "separate hunks",
    "lines_added": "lines added",
    "lines_deleted": "lines deleted",
    "lines_changed": "lines added and deleted",
    "files_source": "source files",
    "files_tests": "test files",
    "lines_source": "changed lines in source files",
    "lines_tests": "changed lines in test files",
    "files_new": "files it adds",
    "entropy": "how evenly it is spread over its files, 0 (one file) to 1 (every file the same share)",
    "largest_file_share": "the share of its lines in its biggest file",
    "critical": "files matching the lab's critical paths",
    "composite": "files + hunks + lines/10 (the composite one benchmark orders tasks by)",
    "files_band": "1 file | 2 files | 3 to 6 files | 7 files or more",
    "lines_band": "up to 10 lines | 11 to 100 lines | over 100 lines",
}
OF_THE_TICKET = {
    "ticket_words": "words in the ticket's text",
    "ticket_criteria": "acceptance criteria it lists",
    "ticket_holdouts": "holdout checks it has (the count)",
    "ticket_hist_commits": "commits to the reference change's files in the year before the base",
    "ticket_hist_authors": "people who made them",
    "ticket_hist_fixes": "of those commits, the ones that were fixes",
    "ticket_hist_lines_at_base": "lines in those files at the base",
    "ticket_usually_with_missing": "files that usually change with them and are not in the reference change",
    "plan_parts": "parts in the plan the round was built from",
    "plan_files": "files that plan gave to its parts",
    "plan_file_recall": "of the reference change's files, the share the plan foresaw",
    "plan_file_precision": "of the files the plan named, the share the reference change touched",
    "plan_source_recall": "of the reference change's source and config files that already existed, the share the "
                          "plan gave to a part (a new file can fairly be named differently, so it is not counted)",
    "change_file_recall": "of the reference change's files, the share this run's change touched",
    "change_lines_ratio": "this run's changed lines over the reference change's",
}
COLUMNS.update({
    "fail_reasons": "why the last change was not passed, from the records: suite red, hard gate, holdout failed, "
                    "criteria not met, criteria unproven, blocker finding, should-fix finding, incomplete, CI red, retry did "
                    "not fix",
    "criteria_met": "acceptance criteria the last verdict marked met",
    "criteria_not_met": "marked not met",
    "criteria_unproven": "marked unproven",
    "findings_blocker": "the last verdict's findings that block the merge",
    "findings_should_fix": "its should-fix findings",
    "findings_note": "its notes",
    "holdouts_failed": "holdout checks it found failing",
    "finding_files": "the files its blocking and should-fix findings are in",
    "ci_failed_jobs": "CI jobs that failed on the deciding change",
    "spec_sha": "a hash of the ticket's text as the round was given it: two rounds on two wordings differ here",
    "spec_is_current": "whether that is the ticket's text as it stands now",
    "factory_merged": "whether the Claude-only factory's own change for this ticket was merged",
    "factory_verdict": "that run's verdict, as recorded",
    "factory_minutes": "that run's time, ticket to PR",
    "factory_usd": "that run's imputed Claude cost",
    "same_verdict": "parity, the north star: this round's outcome is the factory's (PASS where it merged). None "
                    "when either is unknown.",
    "minutes_vs_factory": "this round's minutes over the factory's",
})
COLUMNS.update({f"ticket_{name}": f"the ticket's reference change (the factory's own merged one): {what}"
                for name, what in OF_A_CHANGE.items()})
COLUMNS.update(OF_THE_TICKET)
COLUMNS.update({f"change_{name}": f"this run's own last change: {what}" for name, what in OF_A_CHANGE.items()})


def round_row(ticket: str, run: str, folder: str, records: dict) -> dict:
    """`records` holds what the run's folder has, each None or empty when it is not there: meta, env, version
    (the harness version file the env names), plan, scores (one per revision judged), change_hashes (one per
    revision), ready, timeline, spans, measures, server_samples (domain/serving.py's, taken while it ran),
    usd_per_hour, ticket_profile (the ticket's kept profile), last_diff (the run's last change) and critical (the
    repo's critical path patterns)."""
    env, meta = records.get("env") or {}, records.get("meta") or {}
    row = dict.fromkeys(COLUMNS)
    row.update(ticket=ticket, run=run, folder=folder, kind=KINDS.get(run.partition("-")[0], "old arm"))
    row.update(ran_with(ticket, env, records.get("version") or {}, records.get("plan") or {}, meta))
    row.update(came_of_it(records.get("scores") or [], records.get("ready")))
    row["changes"] = "→".join(records.get("change_hashes") or []) or None
    if not records.get("scores"):
        row["judge"] = None                         # nobody judged
    row.update(took(records.get("spans") or [], records.get("timeline") or [], meta))
    row.update(the_builders_work(records.get("spans") or [], records.get("measures") or {}, meta))
    price = records.get("usd_per_hour")
    if price is not None and row["round_s"]:
        row.update(usd_per_hour=price, gpu_usd=round(row["round_s"] * price / 3600, 2))
    row.update(serving_summary(records.get("server_samples") or []))
    row.update(profiled(records.get("ticket_profile") or {}, records.get("last_diff"), row["plan"],
                        tuple(records.get("critical") or ())))
    row.update(why_not_passed(records.get("scores") or [], records.get("ready")))
    row.update(beside_the_factory(row, env, records.get("ticket_profile") or {}))
    row.update(lab_commit=(env.get("lab_commit") or "")[:12] or None,
               trace_id=(records.get("measures") or {}).get("trace_id"))
    return row


def beside_the_factory(row: dict, env: dict, ticket_profile: dict) -> dict:
    """The round set beside the Claude-only factory's own run of the same ticket, and which wording of the ticket
    the round was given."""
    factory, text = ticket_profile.get("factory") or {}, ticket_profile.get("text") or {}
    given = (env.get("files") or {}).get(f"tickets/{row['ticket']}/ticket.md")
    told = {"spec_sha": given, "spec_is_current": (given == text.get("sha")) if given and text.get("sha") else None,
            "factory_merged": factory.get("merged"), "factory_verdict": factory.get("verdict"),
            "factory_minutes": factory.get("minutes"), "factory_usd": factory.get("usd")}
    if row["kind"] == "round" and row["result"] and factory.get("merged") is not None:
        told["same_verdict"] = (row["result"] == "PASS") == bool(factory["merged"])
    if row["round_s"] and factory.get("minutes"):
        told["minutes_vs_factory"] = round(row["round_s"] / 60 / factory["minutes"], 2)
    return told


def profiled(ticket_profile: dict, last_diff: Optional[str], plan_name: Optional[str], critical: tuple) -> dict:
    """The ticket's columns from its kept profile, and the run's own change set beside the reference change."""
    told = {}
    reference, text = ticket_profile.get("reference") or {}, ticket_profile.get("text") or {}
    past, plan = ticket_profile.get("history") or {}, (ticket_profile.get("plans") or {}).get(plan_name) or {}
    told.update({f"ticket_{name}": reference.get(name) for name in OF_A_CHANGE})
    told.update(ticket_words=text.get("words"), ticket_criteria=text.get("criteria"),
                ticket_holdouts=text.get("holdouts"), ticket_hist_commits=past.get("commits"),
                ticket_hist_authors=past.get("authors"), ticket_hist_fixes=past.get("fixes"),
                ticket_hist_lines_at_base=past.get("lines_at_base"),
                ticket_usually_with_missing=len(past["usually_with_missing"]) if past else None,
                plan_parts=plan.get("parts"), plan_files=plan.get("files"),
                plan_file_recall=plan.get("file_recall"), plan_file_precision=plan.get("file_precision"),
                plan_source_recall=plan.get("source_recall"))
    if not last_diff or not last_diff.strip():
        return told
    mine = change_profile(last_diff, critical)
    told.update({f"change_{name}": mine.get(name) for name in OF_A_CHANGE})
    if reference:
        touched = [file["path"] for file in mine["file_list"]]
        wanted = [file["path"] for file in reference["file_list"]]
        told["change_file_recall"] = foreseen(touched, wanted)["file_recall"]
        if reference.get("lines_changed"):
            told["change_lines_ratio"] = round(mine["lines_changed"] / reference["lines_changed"], 2)
    return told


def ran_with(ticket: str, env: dict, version: dict, plan: dict, meta: dict) -> dict:
    """A round of the old harness wrote its switches under their LAB_ names and no version: what it says is read,
    and the rest is None."""
    settings, pod, switches = env.get("settings") or {}, env.get("pod_env") or {}, env.get("env") or {}
    made_by = plan.get("planned_by") or {}
    plan_file = (env.get("plan") or "").rsplit("/", 1)[-1].removesuffix(".json")
    retries = settings.get("max_retries", switches.get("LAB_MAX_RETRIES"))
    return {"version": env.get("harness_version"),
            "model": version.get("model"),
            "engine": pod.get("LAB_SERVER"),
            "agent_program": pod.get("LAB_HARNESS") or switches.get("LAB_HARNESS") or meta.get("harness"),
            "planner": (made_by.get("planner") or THE_ONLY_ONE_THERE_WAS) if plan else None,
            "planner_model": made_by.get("model"),
            "plan": plan_file.removeprefix(ticket + ".") or None,
            "judge": settings.get("judge") or THE_ONLY_ONE_THERE_WAS,
            "judges": settings.get("judges"),
            "reviewers_each": settings.get("reviewers_each"),
            "review_split": settings.get("review_split"),
            "max_retries": int(retries) if retries is not None else None}


def came_of_it(scores: list[dict], ready: Optional[dict]) -> dict:
    """The verdicts, and for a round that got there, its outcome."""
    if not scores:
        return {"result": outcome_word(ready), "revisions": 0}
    first, last = scores[0], scores[-1]
    holdouts = last.get("holdouts") or {}
    panel = last.get("panel") or []
    told = {"result": outcome_word(ready),
            "verdicts": "→".join(str(score.get("verdict")) for score in scores),
            "first_verdict": first.get("verdict"),
            "last_verdict": last.get("verdict"),
            "revisions": len(scores),
            "panel_passes": last.get("panel_passes"),
            "seat_verdicts": "→".join("|".join(seats_of(score)) for score in scores),
            "holdouts_passed": holdouts.get("passed"),
            "holdouts_total": holdouts.get("count"),
            "suite_ok": last.get("suite_ok"),
            "ci_green": ((ready or {}).get("ci") or {}).get("green"),
            "judge_s": round(sum(score.get("verifier_s") or 0 for score in scores), 1),
            "judge_usd": round(sum(score.get("verifier_usd") or 0 for score in scores), 4)}
    if last.get("judge"):
        told.update(judge=last["judge"], judge_model=last.get("judge_model"))
    if panel:
        told["judges"] = len(panel)
    return told


def seats_of(score: dict) -> list[str]:
    """Each judge's own answer on one revision: the panel's seats, or the one judge's verdict."""
    panel = score.get("panel") or []
    return [str(seat.get("answer")) for seat in panel] or [str(score.get("verdict"))]


def outcome_word(ready: Optional[dict]) -> Optional[str]:
    if ready is None:
        return None
    return "PASS" if ready.get("ready_for_merge") else "FAIL"


def took(spans: list[dict], timeline: list[dict], meta: dict) -> dict:
    """The run's own span gives its start and length; an older run has them in meta.json or on its timeline."""
    whole = next((span for span in spans if span.get("name") in ("round", "examine")), None)
    times = {**times_from(timeline), **{key: meta[key] for key in ("build_s", "wall_to_green_s") if key in meta}}
    started, seconds = None, None
    if whole:
        started = whole.get("started_at")
        seconds = round((whole.get("duration_ms") or 0) / 1000, 1) or None
    elif timeline:
        started = utc(timeline[0]["t"])
        seconds = round(timeline[-1]["t"] - timeline[0]["t"], 1)
    elif meta.get("start"):
        started = utc(meta["start"])
    return {"started_utc": started, "round_s": seconds, **times}


def the_builders_work(spans: list[dict], measures: dict, meta: dict) -> dict:
    """Counted from the agent program's steps in the trace. A run from before those were spans is counted from
    the measures' sessions that are not the judge's; one that has neither says only how many sessions it ran."""
    steps = [span["attributes"] for span in spans if span.get("name") == "agent.step"]
    on_the_pod = [span for span in spans if span.get("name") == "session"]
    if steps:
        return {"sessions": len(on_the_pod) or None,
                "builder_steps": len(steps),
                "builder_tokens_in": sum(step.get("input_tokens") or 0 for step in steps),
                "builder_tokens_out": sum(step.get("output_tokens") or 0 for step in steps),
                "peak_context": max(step.get("input_tokens") or 0 for step in steps)}
    built = [session for session in measures.get("sessions", [])
             if not str(session.get("model", "")).startswith("claude")]
    if not built:
        return {"sessions": len(on_the_pod) or len(meta.get("sessions") or {}) or None}
    tokens = [session.get("tokens") or {} for session in built]
    return {"sessions": len(built),
            "builder_steps": sum(session.get("num_turns") or 0 for session in built),
            "builder_tokens_in": sum(count.get("input_tokens") or 0 for count in tokens),
            "builder_tokens_out": sum(count.get("output_tokens") or 0 for count in tokens),
            "peak_context": max(session.get("peak_context_tokens") or 0 for session in built)}


def utc(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()


SHOWN = ("ticket", "run", "kind", "version", "planner", "judge", "judges", "verdicts", "result", "good", "round_s",
         "builder_tokens_out", "server_tokens_per_s", "judge_usd")


def rounds_table(rows: list[dict], columns: tuple = SHOWN) -> str:
    """Some of the columns as a markdown table, for reading at a terminal. Every column is in the rows."""
    said = lambda value: "—" if value is None else str(value)
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    return "\n".join(lines + ["| " + " | ".join(said(row[c]) for c in columns) + " |" for row in rows])
