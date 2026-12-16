"""One row per run, for setting runs beside each other and beside the factory's own. Pure: saved records in,
figures out. The columns are the ones the lab has always printed, so old and new runs read alike."""
from __future__ import annotations

from typing import Optional

COLUMNS = ("ticket", "run", "valid", "parts", "build s", "wall to green s", "slot-s", "Qwen out tok", "peak ctx",
           "test s", "gate", "verdict", "holdouts", "suite", "out of scope", "compactions", "verifier $")
NOT_RECORDED = "—"


def summary_row(meta: dict, measures: dict, score: dict, score2: dict | None, builder_model: str) -> dict:
    """`builder_model` picks the builder's sessions out of the measures (the judge's are Claude's).
    `score` is the first verdict's record and `score2` the one after a retry, when there was one."""
    built = [s for s in measures.get("sessions", []) if s.get("model") == builder_model]
    last_score = score2 or score
    assembly, validity = meta.get("assemble", {}), meta.get("validity", {})
    parts = assembly.get("parts", {})
    holdouts = last_score.get("holdouts", {})

    seconds_in_tests = sum(tool["seconds"] for session in built for name, tool in session.get("tools", {}).items()
                           if "run-tests" in name)
    verdicts = score.get("verdict", NOT_RECORDED) + (f"→{score2.get('verdict')}" if score2 else "")
    verifier_usd = score.get("verifier_usd", 0) + (score2 or {}).get("verifier_usd", 0)

    return {"ticket": meta["ticket"],
            "run": f"{meta['arm']}-{meta['rep']}",
            "valid": validity.get("valid"),
            "parts": len(parts),
            "build s": meta.get("build_s", NOT_RECORDED),
            "wall to green s": meta.get("wall_to_green_s", NOT_RECORDED),
            "slot-s": round(sum(session["wall_s"] for session in built)),
            "Qwen out tok": f"{sum(session['tokens']['output_tokens'] for session in built):,}",
            "peak ctx": f"{max([session['peak_context_tokens'] for session in built] or [0]):,}",
            "test s": round(seconds_in_tests),
            "gate": "repair" if (meta.get("gate") or {}).get("repaired") else "green",
            "verdict": verdicts,
            "holdouts": f"{holdouts.get('passed', NOT_RECORDED)}/{holdouts.get('count', NOT_RECORDED)}",
            "suite": last_score.get("suite_ok", NOT_RECORDED),
            "out of scope": sum(len(part["out_of_scope"]) for part in parts.values()),
            "compactions": validity.get("compactions", NOT_RECORDED),
            "verifier $": f"${verifier_usd:.2f}"}


def times_from(timeline: list[dict]) -> dict:
    """The two times the old harness wrote into meta.json, read off a round's timeline: how long the build took,
    and how long from the round's start until the change was first green. A time the timeline does not show is
    left out."""
    def moment(stage: str, phase: str, **must) -> Optional[float]:
        for line in timeline:
            is_it = line.get("stage") == stage and line.get("phase") == phase
            if is_it and all(line.get(key) == value for key, value in must.items()):
                return line["t"]
        return None

    times = {}
    build_start, build_end = moment("stage.build", "start"), moment("stage.build", "end")
    first_green = moment("stage.make_green", "end", green=True)
    if build_start is not None and build_end is not None:
        times["build_s"] = round(build_end - build_start)
    if build_start is not None and first_green is not None:
        times["wall_to_green_s"] = round(first_green - build_start)
    return times


def summary_table(rows: list[dict]) -> str:
    """The rows as a markdown table."""
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    return "\n".join(lines + ["| " + " | ".join(str(row[c]) for c in COLUMNS) + " |" for row in rows])
