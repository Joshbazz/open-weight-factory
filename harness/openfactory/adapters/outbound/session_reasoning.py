"""What a stopped session had worked out: the reasoning and text of every answer it finished, in order.

dsh keeps each session as zstd-compressed JSON lines in DSH_HOME/sessions/, one folder per working directory
(`--home-builder-runs-<session id>-work--`), and agent-dsh.sh copies that folder into the session's out/. The
pods share one DSH_HOME, so every session's out/ holds the folders of the sessions before it: only the one named
after this session is read. An answer cut off by a nudge or a stop is not in the file (dsh saves an answer when it
ends). With the stream tap on, agent-dsh.sh saves the answer the first-edit stop cut short as out/partial-stop.txt,
and it is added last.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def reasoning_of(out: Path, session_id: str) -> str:
    """"" when the session left no file, or the laptop has no zstd."""
    files = sorted(Path(out).glob(f"dsh-sessions/*-runs-{session_id}-work--/session-*/session.v4.jsonl.zstd"))
    cut = Path(out) / "partial-stop.txt"
    answers = []
    if shutil.which("zstd") is None:
        files = []
    for file in files:
        try:
            raw = subprocess.run(["zstd", "-dc", "--", str(file)], capture_output=True, check=True, timeout=120)
        except (subprocess.SubprocessError, OSError):
            continue
        answers += answers_in(raw.stdout.decode(errors="replace").splitlines())
    if cut.exists():
        answers.append(cut.read_text(errors="replace").strip())
    return "\n\n".join(a for a in answers if a).strip()


def answers_in(lines) -> list[str]:
    """Each finished answer's reasoning and text, joined. Tool calls are left out: the restart re-reads files."""
    answers = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("type") != "assistant/message":
            continue
        content = ((record.get("data") or {}).get("message") or {}).get("content") or []
        said = [item.get("text", "") for item in content
                if isinstance(item, dict) and item.get("type") in ("reasoning", "text")]
        text = "\n".join(s.strip() for s in said if s and s.strip())
        if text:
            answers.append(text)
    return answers
