"""A change across several repos as one diff (12-01).

A ticket that writes one repo keeps its plain diff: paths relative to that repo, byte for byte as before. A ticket
that writes more (`Ticket.also`) carries one diff in which every path starts with its repo's name, as the paths
read from the builder's work folder (work/<repo>/...). The production factory's builder sees the same layout.
"""
from __future__ import annotations

import re
from typing import Iterable

HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$")
# The lines after a header that name a path. "--- /dev/null" and "+++ /dev/null" name none and stay as they are.
PATH_LINES = ("--- a/", "+++ b/", "rename from ", "rename to ", "copy from ", "copy to ")


def prefixed(diff: str, repo: str) -> str:
    """Every path in a one-repo diff, with `<repo>/` in front."""
    return _rewrite(diff, lambda path: f"{repo}/{path}")


def unprefixed(diff: str, repo: str) -> str:
    """prefixed()'s inverse, for a diff whose every path starts with `<repo>/`."""
    return _rewrite(diff, lambda path: path[len(repo) + 1:] if path.startswith(repo + "/") else path)


def _rewrite(diff: str, change) -> str:
    """Paths are rewritten only in each file's header, from `diff --git` to its first hunk or binary patch: a
    removed line whose text is "-- a/x" reads "--- a/x" inside a hunk and must stay as it is."""
    out, in_header = [], False
    for line in diff.splitlines(keepends=True):
        found = HEADER.match(line.rstrip("\n"))
        if found:
            in_header = True
            line = f"diff --git a/{change(found.group(1))} b/{change(found.group(2))}\n"
        elif line.startswith(("@@", "GIT binary patch")):
            in_header = False
        elif in_header:
            for start in PATH_LINES:
                if line.startswith(start):
                    line = start + change(line[len(start):])
                    break
        out.append(line)
    return "".join(out)


def join_diffs(by_repo: dict[str, str]) -> str:
    """{repo: its own diff} -> one diff, the repos in the order given."""
    return "".join(prefixed(diff, repo) for repo, diff in by_repo.items() if diff)


def split_diff(diff: str, repos: Iterable[str]) -> dict[str, str]:
    """One prefixed diff -> {repo: its own diff}, "" for a repo it does not touch. A file under none of the repos
    is refused: it would otherwise be dropped without a word."""
    repos = list(repos)
    chunks: dict[str, list[str]] = {repo: [] for repo in repos}
    current = None
    for line in diff.splitlines(keepends=True):
        found = HEADER.match(line.rstrip("\n"))
        if found:
            current = owner(found.group(1), repos)
        if current is not None:
            chunks[current].append(line)
    return {repo: unprefixed("".join(lines), repo) for repo, lines in chunks.items()}


def owner(path: str, repos: list[str]) -> str:
    for repo in sorted(repos, key=len, reverse=True):
        if path.startswith(repo + "/"):
            return repo
    raise ValueError(f"{path} is under none of this ticket's repos ({', '.join(repos)})")


def files_by_repo(files: Iterable[str], repos: Iterable[str]) -> dict[str, list[str]]:
    """Prefixed paths -> {repo: its paths without the prefix}."""
    repos = list(repos)
    out: dict[str, list[str]] = {repo: [] for repo in repos}
    for path in files:
        repo = owner(path, repos)
        out[repo].append(path[len(repo) + 1:])
    return out
