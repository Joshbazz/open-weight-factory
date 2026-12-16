"""What the charts page draws, worked out from the rounds table and a round's trace. Pure: rows and spans in,
plain lists and counts out. The page only draws what is here, so every figure on it can be checked here.

    outcomes_by_ticket   for each ticket, how many of its rounds were PASS, FAIL, or have no outcome recorded
    rounds_in_time       each round as a point: when it started, how long it took, how it ended
    same_change_judged   each change that was judged more than once, with every judge's every answer on it:
                         how often a judge agrees with itself, and (once there are two) with another judge
    round_in_time        one round along its own clock: the stages, and the builder's tokens as they added up
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from .goodput import Objectives, goodput, goodput_by

NO_OUTCOME = "no outcome recorded"
NO_CHANGE = "empty"                 # what a revision with an empty diff has for its hash


def chart_data(rows: list[dict], traces: dict[str, list[dict]], made_utc: str = "",
               wanted: Objectives = Objectives(), serving: Optional[dict] = None) -> dict:
    """`rows` are marked good or not (domain/goodput.py). `traces` is the spans of each run that has any, by its
    folder, and `serving` the model server in steps of time while it ran (domain/serving.py), for those that
    have samples."""
    in_time = {folder: round_in_time(spans) for folder, spans in traces.items()}
    for folder, steps in (serving or {}).items():
        if folder in in_time and steps:
            in_time[folder]["serving"] = steps
    return {"counts": counts(rows),
            "goodput": goodput(rows, wanted),
            "goodput_by_ticket": goodput_by(rows, "ticket", wanted),
            "goodput_by_version": goodput_by(rows, "version", wanted),
            "goodput_by_files_band": goodput_by(rows, "ticket_files_band", wanted),
            "goodput_by_lines_band": goodput_by(rows, "ticket_lines_band", wanted),
            "tickets": tickets_table(rows, wanted),
            "outcomes_by_ticket": outcomes_by_ticket(rows),
            "rounds_in_time": rounds_in_time(rows),
            "same_change_judged": same_change_judged(rows),
            "round_in_time": {folder: drawn for folder, drawn in in_time.items() if drawn["steps"]},
            "made_utc": made_utc,
            "rows": rows}


def counts(rows: list[dict]) -> dict:
    rounds = [row for row in rows if row["kind"] == "round"]
    decided = [row for row in rounds if row["result"]]
    verdicts = sum(len(row["seat_verdicts"].replace("→", "|").split("|")) for row in rows if row.get("seat_verdicts"))
    return {"runs": len(rows),
            "rounds": len(rounds),
            "rounds_with_an_outcome": len(decided),
            "rounds_passed": sum(row["result"] == "PASS" for row in decided),
            "controls": sum(row["kind"] == "control" for row in rows),
            "verdicts": verdicts}


TICKET_COLUMNS = ("ticket_files", "ticket_dirs", "ticket_hunks", "ticket_lines_changed", "ticket_lines_source",
                  "ticket_lines_tests", "ticket_entropy", "ticket_critical", "ticket_composite", "ticket_criteria",
                  "ticket_holdouts", "ticket_hist_commits", "ticket_hist_fixes", "ticket_usually_with_missing",
                  "factory_minutes", "factory_usd")


def tickets_table(rows: list[dict], wanted: Objectives) -> list[dict]:
    """One line per ticket that has a profile: what it is up against, beside how its rounds went. The biggest
    composite first."""
    lines = {}
    for row in rows:
        if row.get("ticket_files") is not None and row["ticket"] not in lines:
            lines[row["ticket"]] = {"ticket": row["ticket"], **{name: row.get(name) for name in TICKET_COLUMNS}}
    for ticket, line in lines.items():
        went = goodput([row for row in rows if row["ticket"] == ticket], wanted)
        line.update(rounds=went["rounds"], good=went["good"], goodput=went["goodput"])
    return sorted(lines.values(), key=lambda line: -(line["ticket_composite"] or 0))


def outcomes_by_ticket(rows: list[dict]) -> list[dict]:
    """One line per ticket that has rounds, the ticket with the most rounds first."""
    found = {}
    for row in rows:
        if row["kind"] != "round":
            continue
        ticket = found.setdefault(row["ticket"], {"ticket": row["ticket"], "PASS": 0, "FAIL": 0, NO_OUTCOME: 0})
        ticket[row["result"] or NO_OUTCOME] += 1
    total = lambda ticket: ticket["PASS"] + ticket["FAIL"] + ticket[NO_OUTCOME]
    return sorted(found.values(), key=lambda ticket: (-total(ticket), ticket["ticket"]))


def rounds_in_time(rows: list[dict]) -> list[dict]:
    """Rounds that say when they started and how long they took."""
    points = [{"ticket": row["ticket"], "run": row["run"], "folder": row["folder"], "started_utc": row["started_utc"],
               "minutes": round(row["round_s"] / 60, 1), "result": row["result"] or NO_OUTCOME,
               "good": row.get("good"), "missed_because": row.get("missed_because"),
               "verdicts": row["verdicts"], "version": row["version"]}
              for row in rows if row["kind"] == "round" and row["started_utc"] and row["round_s"]]
    return sorted(points, key=lambda point: point["started_utc"])


def answers_in(row: dict) -> list[tuple[str, str]]:
    """Every (change, answer) a run's judges gave: each revision's change with each seat's answer on it."""
    if not row.get("seat_verdicts") or not row.get("changes"):
        return []
    revisions = zip(row["changes"].split("→"), row["seat_verdicts"].split("→"))
    return [(change, answer) for change, seats in revisions for answer in seats.split("|") if change != NO_CHANGE]


def same_change_judged(rows: list[dict]) -> list[dict]:
    """Each change with two verdicts or more, the most-judged first. `by_judge` counts each judge's answers."""
    found = {}
    for row in rows:
        for change, answer in answers_in(row):
            entry = found.setdefault(change, {"change": change, "ticket": row["ticket"], "runs": [], "by_judge": {}})
            if row["run"] not in entry["runs"]:
                entry["runs"].append(row["run"])
            of_this_judge = entry["by_judge"].setdefault(row["judge"] or "unknown", {})
            of_this_judge[answer] = of_this_judge.get(answer, 0) + 1
    for entry in found.values():
        answers = [answer for counted in entry["by_judge"].values() for answer, n in counted.items() for _ in range(n)]
        entry["verdicts"] = len(answers)
        entry["all_agree"] = len(set(answers)) == 1
    several = [entry for entry in found.values() if entry["verdicts"] >= 2]
    return sorted(several, key=lambda entry: (-entry["verdicts"], entry["ticket"], entry["change"]))


def round_in_time(spans: list[dict]) -> dict:
    """One round along its own clock, in seconds from its start: each stage as (name, from, to), and after each
    model step the builder's tokens written so far, all sessions together."""
    whole = next((span for span in spans if span.get("name") == "round"), None)
    zero = at(whole["started_at"]) if whole else None
    if zero is None:
        return {"stages": [], "steps": [], "seconds": 0}
    since = lambda stamp: round(at(stamp) - zero, 1)

    stages = [{"name": span["name"].removeprefix("stage."), "from": since(span["started_at"]),
               "to": since(span["ended_at"])}
              for span in spans if span.get("name", "").startswith("stage.") and span.get("ended_at")]
    written, steps = 0, []
    ended = [span for span in spans if span.get("name") == "agent.step" and span.get("ended_at")]
    for span in sorted(ended, key=lambda span: span["ended_at"]):
        written += span["attributes"].get("output_tokens") or 0
        steps.append({"at": since(span["ended_at"]), "tokens": written})
    stages.sort(key=lambda stage: (stage["from"], stage["from"] - stage["to"]))       # the longer of two first
    for number, stage in enumerate(stages):
        # A stage that runs inside another (making the fix green, inside the fix) is drawn a lane below it.
        around = [other for other in stages[:number]
                  if other["from"] <= stage["from"] and stage["to"] <= other["to"]]
        stage["lane"] = len(around)
    return {"stages": sorted(stages, key=lambda stage: stage["from"]), "steps": steps,
            "seconds": round((whole.get("duration_ms") or 0) / 1000, 1)}


def at(stamp: Optional[str]) -> Optional[float]:
    """An ISO time as seconds; None for none."""
    return dt.datetime.fromisoformat(stamp).timestamp() if stamp else None
