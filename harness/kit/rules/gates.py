"""What is checked about a change before a judge sees it. Text in, an answer out: no model, no files, no network.

`evaluate` puts the answers together as the gate record. Something in its `hard` list stops the change; something
in `fix` is sent back to be repaired; the rest is given to the judge as facts.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
from typing import Dict, Iterable, List, Set, Tuple

# A builder ends its work with a report of these five lines.
REPORT_FIELDS = ("STATUS", "CHANGED", "TESTS", "ACCEPTANCE", "BLOCKERS")
# A change larger than this is not reviewed: it is split. Lines of test files are counted apart and never count here.
MAX_CHANGED_LINES = 1500
# The CI folder runs with the repo's secrets. No change made here touches it.
FORBIDDEN_PREFIX = ".github/"
# The first characters of real credentials. Each is a shape nobody writes by accident, so a hit is never a guess.
CREDENTIAL_SHAPES = (
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github token", re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}")),
    ("slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)


def report(text: str) -> Tuple[str, List[str]]:
    """A builder's report -> (what it gave as STATUS, in lower case; the fields it left out)."""
    text = text or ""
    missing = [field for field in REPORT_FIELDS if not re.search(rf"^\W*{field}\W*:", text, re.M)]
    status = re.search(r"^\W*STATUS\W*:\s*\**\s*([a-z]+)", text, re.M | re.I)
    return (status.group(1).lower() if status else ""), missing


def is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    in_a_tests_folder = "/tests/" in f"/{path}"
    return in_a_tests_folder or name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def changed_lines(numstat: str, *, tests: bool = False) -> int:
    """`git diff --numstat` -> lines added plus lines removed, in code files, or with tests=True in test files.
    A binary file ("-" for both counts) counts as none."""
    total = 0
    for line in (numstat or "").splitlines():
        added, _, rest = line.partition("\t")
        removed, _, path = rest.partition("\t")
        if is_test_file(path) == tests:
            total += sum(int(count) for count in (added, removed) if count.isdigit())
    return total


def test_edits(name_status: str) -> List[str]:
    """`git diff --name-status` -> the test files that were there before and were changed, removed or renamed,
    as "M path". A new test file is not an edit."""
    edits = []
    for line in (name_status or "").splitlines():
        code, _, paths = line.partition("\t")
        path = paths.split("\t")[0]
        if path and code[:1] in ("M", "D", "R") and is_test_file(path):
            edits.append(f"{code[:1]} {path}")
    return edits


def forbidden_paths(name_status: str) -> List[str]:
    """`git diff --name-status` -> every path in it under the CI folder (both names of a rename are looked at)."""
    return [path for line in (name_status or "").splitlines() for path in line.split("\t")[1:]
            if path.startswith(FORBIDDEN_PREFIX)]


def secrets_in(diff: str) -> List[str]:
    """The kinds of credential on the lines a diff adds, each named once."""
    added = [line for line in (diff or "").splitlines() if line.startswith("+") and not line.startswith("+++")]
    return sorted({name for name, shape in CREDENTIAL_SHAPES for line in added if shape.search(line)})


def junit_failures(xml_text: str) -> Tuple[Set[str], int]:
    """A junit report -> (the tests that failed or errored, as "classname::name"; how many tests ran)."""
    if not (xml_text or "").strip():
        return set(), 0
    cases = list(ElementTree.fromstring(xml_text).iter("testcase"))
    went_wrong = lambda case: case.find("failure") is not None or case.find("error") is not None
    return {f"{case.get('classname', '')}::{case.get('name', '')}" for case in cases if went_wrong(case)}, len(cases)


def new_failures(base: Iterable[str], after: Iterable[str]) -> List[str]:
    """The tests that fail with the change and did not fail without it. A test the base already fails is the
    base's, whatever the change did."""
    return sorted(set(after) - set(base))


def evaluate(*, status: str, missing_fields: List[str], per_repo: Dict[str, dict], crash: str = "") -> dict:
    """The gate record for a change. per_repo[repo] holds that repo's facts: changed_lines, test_lines, forbidden,
    secrets, test_edits, new_failures, suites. `crash`, when a builder died without a report, is said in place
    of the missing-fields line, which would only be its symptom."""
    hard, fix = [], []
    if missing_fields:
        hard.append(crash or f"the builder's report has no {', '.join(missing_fields)}")
    if status == "blocked":
        hard.append("the builder reported STATUS: blocked")
    touched = 0
    for repo, facts in per_repo.items():
        code, tests = facts.get("changed_lines", 0), facts.get("test_lines", 0)
        touched += code + tests
        if code > MAX_CHANGED_LINES:
            hard.append(f"{repo}: {code} changed lines of code, and the most a change may have is {MAX_CHANGED_LINES}")
        if facts.get("forbidden"):
            hard.append(f"{repo}: the change touches {', '.join(facts['forbidden'])}, and {FORBIDDEN_PREFIX} is never changed")
        if facts.get("secrets"):
            hard.append(f"{repo}: the diff adds what looks like a credential ({', '.join(facts['secrets'])})")
        failing = facts.get("new_failures") or []
        if failing:
            named = ", ".join(failing[:10]) + (f" and {len(failing) - 10} more" if len(failing) > 10 else "")
            fix.append(f"{repo}: {len(failing)} test(s) fail that pass without the change: {named}")
    if touched == 0 and status != "blocked":
        hard.append("the builder changed nothing")
    return {"ok": not hard and not fix, "hard": hard, "fix": fix, "status": status, "repos": per_repo}
