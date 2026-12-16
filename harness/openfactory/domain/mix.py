"""Choosing which tickets to run, so the rounds cover the range of what tickets are like and not only the easy
or the handy ones. Pure: a pool of profiled tickets in, a chosen mix out, the same every time for the same pool.

A ticket is placed in a cell by two things read off its profile:

    size    small | medium | large, by the composite (files + hunks + lines/10), cut at the pool's own thirds
    risk    higher when any of these holds, lower otherwise:
              it touches a critical path
              its files were among the most-changed third of the pool in the year before
              the Claude-only factory itself needed more than one run on it, or merged it not verified

From each cell the mix takes up to `per_cell`, preferring a ticket that is ready to run (already set up in the
lab) and then spreading over apps, so one app does not fill a cell. A cell with too few tickets gives what it has;
the mix says so.

Goodput on a mix is comparable across setups because the mix is fixed; goodput per cell is where a setup's weak
spot shows.
"""
from __future__ import annotations

SIZES = ("small", "medium", "large")
RISKS = ("lower", "higher")


def thirds(values: list[float]) -> tuple[float, float]:
    """The two cut points that split the values into three groups as near equal as they go."""
    ordered = sorted(values)
    if not ordered:
        return (0, 0)
    return ordered[len(ordered) // 3], ordered[(2 * len(ordered)) // 3]


def placed(pool: list[dict]) -> list[dict]:
    """Each ticket with its `size`, its `risk`, and `risk_because`: the reasons it is higher, in words."""
    small_to, medium_to = thirds([ticket["composite"] for ticket in pool])
    _, busy_from = thirds([ticket.get("hist_commits") or 0 for ticket in pool])
    out = []
    for ticket in pool:
        size = "small" if ticket["composite"] < small_to else "medium" if ticket["composite"] < medium_to else "large"
        because = []
        if ticket.get("critical"):
            because.append(f"touches {ticket['critical']} critical file(s)")
        commits = ticket.get("hist_commits") or 0
        if commits > busy_from or (commits == busy_from and busy_from > 0):
            because.append(f"its files changed {ticket['hist_commits']} times in the year before")
        if (ticket.get("factory_tries") or 1) > 1:
            because.append(f"the factory needed {ticket['factory_tries']} runs")
        if ticket.get("factory") not in (None, "verified"):
            because.append(f"the factory merged it {ticket['factory']}")
        out.append({**ticket, "size": size, "risk": "higher" if because else "lower", "risk_because": because})
    return out


def pick_mix(pool: list[dict], per_cell: int = 2) -> dict:
    """-> {"chosen": the tickets picked, in cell order, "cells": for each cell how many it had and how many were
    taken, "short": the cells that had fewer than asked}"""
    tickets = placed(pool)
    chosen, cells, short = [], {}, []
    for size in SIZES:
        for risk in RISKS:
            cell = [ticket for ticket in tickets if (ticket["size"], ticket["risk"]) == (size, risk)]
            taken = spread(cell, per_cell)
            chosen += taken
            cells[f"{size} / {risk}"] = {"in_pool": len(cell), "taken": len(taken)}
            if len(taken) < per_cell:
                short.append(f"{size} / {risk}")
    return {"chosen": chosen, "cells": cells, "short": short}


def spread(cell: list[dict], how_many: int) -> list[dict]:
    """Up to `how_many` of a cell: ready tickets first, then the most recent, never two from one app while another
    app in the cell has none."""
    by_name = sorted(cell, key=lambda ticket: str(ticket.get("ticket")))                # ties are settled by name
    newest_first = sorted(by_name, key=lambda ticket: ticket.get("merged") or "", reverse=True)
    ordered = sorted(newest_first, key=lambda ticket: not ticket.get("ready"))         # a stable sort: ready first
    taken, apps = [], set()
    for want_new_app in (True, False):
        for ticket in ordered:
            app = (ticket.get("app_list") or ["?"])[0]
            if len(taken) < how_many and ticket not in taken and (not want_new_app or app not in apps):
                taken.append(ticket)
                apps.add(app)
    return taken
