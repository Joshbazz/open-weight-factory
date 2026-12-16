"""The texts sessions are told, as one record. The application fills them in; it never reads a file.

Each is a template with `{placeholders}`. They live as files in ../../prompts/, where they can be read and edited
as prose, and are loaded once by an adapter (adapters/outbound/prompt_files.py).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Prompts:
    part: str               # what a builder is told about its part                        part.md
    outline: str            # a map of the larger files it works in                        part.outline.md
    restart: str            # added when a part is started a second time                   part.restart.md
    decisions: str          # the extra report field every builder is asked for            report.decisions.md
    plan_note: str          # the plan in a few lines, for a session on the whole change   plan-note.md
    repair: str             # what a repair session is told                                repair.md
    ci_note: str            # added when the failures came from CI                         repair.ci.md
    reviewer: str           # the whole reviewer prompt                                    reviewer.md
    reviewer_share: str     # which part this reviewer owns, set into it                   reviewer.share.md
    fix: str                # what a fix session is told                                   fix.md
    retry: str              # what a retry session is told                                 retry.md
    retry_again: str        # added for the fresh second attempt                           retry.again.md
    pitfalls: str = ""      # what the judge keeps sending back, for builders; "" = none   pitfalls.*.md (LAB_PITFALLS)
    restart_notes: str = "" # a stopped part's own reasoning, for its restart              part.restart.notes.md
