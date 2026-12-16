"""The charts page: one file that opens in a browser, with the figures inside it and nothing fetched.

What it draws is worked out in domain/charts.py; charts_page.html only draws. To change a figure, change the
rule and its test; to change how it looks, change the page.
"""
from __future__ import annotations

import json
from pathlib import Path

PAGE = Path(__file__).with_name("charts_page.html")
WHERE_THE_FIGURES_GO = "/*DATA*/null"


def write_page(figures: dict, out: Path) -> Path:
    """The page with these figures in it, written to `out`."""
    # "</" inside a script block would end it: a ticket's text could hold one.
    inside = json.dumps(figures, default=str).replace("</", "<\\/")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.read_text().replace(WHERE_THE_FIGURES_GO, inside, 1))
    return out
