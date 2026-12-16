"""The prompt texts, from the files in harness/prompts/."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ...domain.prompts import Prompts

# A field of the Prompts record -> the file its text is in.
FILES = {"part": "part.md",
         "outline": "part.outline.md",
         "restart": "part.restart.md",
         "decisions": "report.decisions.md",
         "plan_note": "plan-note.md",
         "repair": "repair.md",
         "ci_note": "repair.ci.md",
         "reviewer": "reviewer.md",
         "reviewer_share": "reviewer.share.md",
         "fix": "fix.md",
         "retry": "retry.md",
         "retry_again": "retry.again.md"}


PITFALLS_HEADING = "pitfalls.section.md"
RESTART_NOTES = "part.restart.notes.md"     # used only with LAB_KEEP_REASONING


def load_prompts(folder: Path = Path(__file__).resolve().parents[3] / "prompts",
                 pitfalls: Optional[str] = None) -> Prompts:
    """`pitfalls`: a pitfalls file in the folder (a version's LAB_PITFALLS), shown to builders under its heading.
    None or an empty file: no section, and every prompt is the same bytes as before pitfalls existed."""
    texts = {field: (Path(folder) / name).read_text() for field, name in FILES.items()}
    body = (Path(folder) / pitfalls).read_text().strip() if pitfalls else ""
    section = (Path(folder) / PITFALLS_HEADING).read_text() + body + "\n" if body else ""
    notes = Path(folder) / RESTART_NOTES
    return Prompts(**texts, pitfalls=section, restart_notes=notes.read_text() if notes.exists() else "")
