"""Holdout checks: what a ticket's change is held to that its builder was never shown."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

# A line that opens a check: "#", "*", "-", "1." or "1)" and then the check's first words.
OPENS_A_CHECK = re.compile(r"^\s*(?:[#*\-]+|\d+[.)])\s+(?=\S)")


def split_checks(text: str) -> Tuple[Optional[str], List[str]]:
    """A holdout file's text -> (what comes before the first check, or None; the checks). A check is a list item
    with the lines under it. Text with no list in it is one check."""
    before, checks = [], []
    for line in text.splitlines():
        if OPENS_A_CHECK.match(line):
            checks.append([OPENS_A_CHECK.sub("", line, count=1)])
        elif checks:
            checks[-1].append(line)
        else:
            before.append(line)
    if not checks:
        return None, [text.strip()]
    return ("\n".join(before).strip() or None), ["\n".join(lines).strip() for lines in checks]
