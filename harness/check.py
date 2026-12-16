#!/usr/bin/env python3
"""check.py: every check this harness has, behind one command. Run it from harness/.

    python3 check.py fast       about 3 seconds: the rules, the stages, the adapters, the import rule
    python3 check.py full       about a minute: fast, plus the command line, the pod's scripts, saved rounds replayed
                                from tests/fixtures, and the evidence ledger's audit            (the default)
    python3 check.py archive    the replay again, over every round saved on this machine, with the real checkout
    python3 check.py live       the real suite runner in docker: a minute or two, no GPU
    python3 check.py mutate     change the code in small ways and list the changes no test noticed (slow; see mutate.py)
    python3 check.py coverage   full, with the share of lines the tests run, by ring (needs `pip install coverage`)
    python3 check.py install-hook    make git run `fast` before every commit, and `full` when the harness changed

Exit 0 when everything passed. A test that was skipped counts as a failure: a check that did not run proved nothing.
What each folder of tests is for: tests/README.md.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parent
FAST = ["domain", "application", "adapters", "architecture"]
FULL = FAST + ["cli", "pod", "replay"]


def runs_folder() -> Path:
    """Where this machine keeps its rounds: LAB_RUNS, else places.json beside this file, else the default
    (as openfactory.bootstrap.placed; said again here because this file imports nothing of the harness)."""
    file = HARNESS / "places.json"
    kept = json.loads(file.read_text()) if file.exists() else {}
    default = Path.home() / "open-weight-factory-work" / "runs"
    return Path(os.path.expanduser(str(os.environ.get("LAB_RUNS") or kept.get("runs") or default)))


ARCHIVE = runs_folder()
HOOK = """#!/bin/sh
# Installed by harness/check.py install-hook. Runs the harness's checks before a commit; a red check stops it.
# To commit anyway, once: git commit --no-verify
changed=$(git diff --cached --name-only)
echo "$changed" | grep -q '^harness/' || exit 0
tier=fast
echo "$changed" | grep -qE '^harness/(openfactory|tests|pod|prompts|versions|check\\.py)' && tier=full
cd "$(git rev-parse --show-toplevel)/harness" && exec python3 check.py $tier
"""


def run_folder(folder: str, pattern: str = "test_*.py", env: dict = None, python: list = None) -> tuple[int, float, str]:
    """One folder of tests in a process of its own. -> (how many ran, seconds, "" or what went wrong)"""
    started = time.time()
    ran = subprocess.run([*(python or [sys.executable]), "-m", "unittest", "discover", "-s", f"tests/{folder}", "-t", ".", "-p", pattern],
                         cwd=HARNESS, capture_output=True, text=True, env={**outside_git(), **(env or {})})
    count = re.search(r"^Ran (\d+) tests? in", ran.stderr, re.M)
    last = ran.stderr.strip().splitlines()[-1] if ran.stderr.strip() else ""
    wrong = ""
    if ran.returncode or not count:
        wrong = ran.stderr
    elif "skipped" in last:
        wrong = f"{last}: a skipped test is a failure here\n"
    elif count.group(1) == "0":
        wrong = "no tests were found\n"
    return int(count.group(1)) if count else 0, time.time() - started, wrong


def outside_git() -> dict:
    """The environment without git's own variables. Inside a commit hook git sets GIT_DIR and GIT_INDEX_FILE, and a
    test that makes a scratch repo would then write to this repo's index."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run(folders: list, pattern: str = "test_*.py", env: dict = None, python: list = None) -> int:
    failed, total, started = 0, 0, time.time()
    for folder in folders:
        count, seconds, wrong = run_folder(folder, pattern, env, python)
        total += count
        print(f"  {'FAIL' if wrong else 'ok  '}  {folder:<13}{count:>4} tests  {seconds:6.1f} s", flush=True)
        if wrong:
            failed += 1
            print("\n".join("        " + line for line in wrong.rstrip().splitlines()[-60:]))
    print(f"{'FAILED' if failed else 'PASSED'}: {total} tests in {time.time() - started:.0f} s" + (f", {failed} folder(s) red" if failed else ""))
    return 1 if failed else 0


def coverage() -> int:
    try:
        import coverage as _  # noqa: F401
    except ImportError:
        print("coverage is not installed for this python: python3 -m pip install coverage")
        return 2
    data = HARNESS / ".coverage"
    for stale in HARNESS.glob(".coverage*"):
        stale.unlink()
    code = run(FULL, env={"COVERAGE_FILE": str(data)}, python=[sys.executable, "-m", "coverage", "run", "-p", "--source=openfactory"])
    subprocess.run([sys.executable, "-m", "coverage", "combine", "-q"], cwd=HARNESS, env={**os.environ, "COVERAGE_FILE": str(data)})
    report = subprocess.run([sys.executable, "-m", "coverage", "report"], cwd=HARNESS, env={**os.environ, "COVERAGE_FILE": str(data)}, capture_output=True, text=True).stdout
    rings: dict = {}
    for line in report.splitlines():
        row = re.match(r"openfactory/(\S+)\s+(\d+)\s+(\d+)", line)
        if row:
            parts = row.group(1).split("/")
            ring = "/".join(parts[:2]) if parts[0] == "adapters" else parts[0] if len(parts) > 1 else "(wiring: bootstrap, settings, ports)"
            have = rings.setdefault(ring, [0, 0])
            have[0] += int(row.group(2))
            have[1] += int(row.group(3))
    print("\n  lines the tests run, by ring")
    for ring, (statements, missed) in sorted((r, v) for r, v in rings.items() if v[0]):
        print(f"    {ring:<40}{100 * (statements - missed) / statements:5.0f}%   {statements - missed} of {statements}")
    print("  " + report.strip().splitlines()[-1])
    print("  the lines not run, file by file: python3 -m coverage report -m")
    return code


def install_hook() -> int:
    hooks = Path(subprocess.run(["git", "rev-parse", "--git-path", "hooks"], cwd=HARNESS, capture_output=True, text=True, check=True).stdout.strip())
    hooks = hooks if hooks.is_absolute() else HARNESS / hooks
    hook = (hooks / "pre-commit").resolve()
    if hook.exists() and "harness/check.py" not in hook.read_text():
        print(f"{hook} is already there and is not this one; nothing was changed")
        return 1
    hook.write_text(HOOK)
    hook.chmod(0o755)
    print(f"installed {hook}: `fast` before a commit that touches harness/, `full` when the code, tests, pod scripts or prompts changed")
    return 0


def main(argv: list) -> int:
    tier = argv[0] if argv else "full"
    if tier == "fast":
        return run(FAST)
    if tier == "full":
        return run(FULL)
    if tier == "archive":
        if not ARCHIVE.exists():
            print(f"no archive of saved runs at {ARCHIVE} (set LAB_RUNS)")
            return 1
        return run(["replay"], env={"OPENFACTORY_ARCHIVE": str(ARCHIVE)})
    if tier == "live":
        return run(["live"], pattern="live_*.py")
    if tier == "coverage":
        return coverage()
    if tier == "mutate":
        return subprocess.run([sys.executable, str(HARNESS / "tests" / "mutate.py"), *argv[1:]], cwd=HARNESS).returncode
    if tier == "install-hook":
        return install_hook()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
