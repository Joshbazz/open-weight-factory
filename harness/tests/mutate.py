#!/usr/bin/env python3
"""mutate.py: do the tests notice when the code is wrong?

Coverage says which lines the tests run. It does not say whether a test would fail if a line were wrong. This
finds out: it makes one small wrong change to the code at a time (a "mutant"), runs the tests, and records
whether any test failed. A mutant no test notices is a line the tests run without checking.

    python3 check.py mutate                         the core: openfactory/domain and openfactory/application
    python3 check.py mutate openfactory/domain/rules.py [more files]
    python3 check.py mutate --sample 100            a random hundred, to get a figure quickly
    python3 check.py mutate --workers 8 --json report.json

The changes it makes: == to != and back, < to <= and the like, `and` to `or` and back, `in` to `not in`, a
`not` removed, True to False and back, and a whole number raised by one.

Your files are never touched. Each worker has a copy of openfactory/ in a temporary folder and changes the copy.
A mutant is run against the quick tests first (domain, application, architecture), then the adapters and the command line, then
the saved rounds replayed, then the ledger audit; it stops at the first test that fails. So a mutant that survives survived everything.

Reading the result: some survivors are harmless (a change that cannot alter what the code does, such as raising a
default nobody reaches). The rest are gaps: each is one line and one wrong change that nothing checks.
"""
import argparse
import ast
import concurrent.futures
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
ROOT = HARNESS.parent
STAGES = [("the quick tests", ["domain", "application", "architecture"]), ("the adapters and the command line", ["adapters", "cli"]), ("the saved rounds", ["replay"]),
          ("the ledger audit", ["repo"])]
COMPARE = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
           ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
SIGN = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.In: "in", ast.NotIn: "not in",
        ast.Is: "is", ast.IsNot: "is not", ast.And: "and", ast.Or: "or"}


def sites(tree: ast.AST) -> list:
    """Every place a change can be made, in a fixed order: (node, which operator of it, what the change is)."""
    noted = set()
    for node in ast.walk(tree):                         # type notes are not behaviour: leave them alone
        for field in ("annotation", "returns"):
            note = getattr(node, field, None)
            if note is not None:
                noted.update(id(n) for n in ast.walk(note))
    found = []
    for node in ast.walk(tree):
        if id(node) in noted:
            continue
        if isinstance(node, ast.Compare):
            found += [(node, i, f"{SIGN[type(op)]} to {SIGN[COMPARE[type(op)]]}") for i, op in enumerate(node.ops) if type(op) in COMPARE]
        elif isinstance(node, ast.BoolOp):
            found.append((node, 0, "and to or" if isinstance(node.op, ast.And) else "or to and"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append((node, 0, "`not` removed"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            found.append((node, 0, f"{node.value} to {not node.value}"))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            found.append((node, 0, f"{node.value} to {node.value + 1}"))
    return found


def mutant(source: str, n: int) -> tuple[int, str, str]:
    """The source with its n-th site changed. -> (line, what was changed, the changed source)"""
    tree = ast.parse(source)
    node, i, what = sites(tree)[n]
    if isinstance(node, ast.Compare):
        node.ops[i] = COMPARE[type(node.ops[i])]()
    elif isinstance(node, ast.BoolOp):
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
    elif isinstance(node, ast.UnaryOp):
        swap = copy.copy(node.operand)
        node.__class__, node.__dict__ = swap.__class__, swap.__dict__
    elif isinstance(node.value, bool):
        node.value = not node.value
    else:
        node.value += 1
    return node.lineno, what, ast.unparse(tree)


def overlay(home: Path) -> Path:
    """A copy of openfactory/ that can be changed, with everything else it and the tests look for linked beside it."""
    harness = home / "software-factory" / "harness"
    harness.mkdir(parents=True)
    shutil.copytree(HARNESS / "openfactory", harness / "openfactory", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("tests", "prompts", "factory", "pod", "versions", "machines"):
        (harness / name).symlink_to(HARNESS / name)
    for name in ("tickets", "runs", "evals"):
        (harness.parent / name).symlink_to(ROOT / name)
    return harness


def tests_fail(harness: Path, folders: list) -> bool:
    for folder in folders:
        try:
            ran = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", f"tests/{folder}", "-t", ".", "-f"], cwd=harness, capture_output=True,
                                 timeout=300, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except subprocess.TimeoutExpired:
            return True                                 # a change that hangs the tests was noticed
        if ran.returncode:
            return True
    return False


def try_one(harness: Path, file: str, n: int) -> dict:
    original = (HARNESS / file).read_text()
    line, what, changed = mutant(original, n)
    target = harness / file
    target.write_text(changed)
    try:
        for stage, (name, folders) in enumerate(STAGES, 1):
            if tests_fail(harness, folders):
                return {"file": file, "line": line, "change": what, "noticed_by": name}
        return {"file": file, "line": line, "change": what, "noticed_by": None, "code": original.splitlines()[line - 1].strip()}
    finally:
        target.write_text(original)


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("files", nargs="*", help="files under harness/ (default: the domain and the application)")
    args.add_argument("--sample", type=int, help="try this many, picked at random, in place of all of them")
    args.add_argument("--seed", type=int, default=1, help="which random sample (default 1, so a run can be repeated)")
    args.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    args.add_argument("--json", help="also write every result to this file")
    args = args.parse_args()
    files = args.files or [str(p.relative_to(HARNESS)) for ring in ("domain", "application") for p in sorted((HARNESS / "openfactory" / ring).glob("*.py"))]
    todo = [(file, n) for file in files for n in range(len(sites(ast.parse((HARNESS / file).read_text()))))]
    total = len(todo)
    if args.sample and args.sample < total:
        todo = sorted(random.Random(args.seed).sample(todo, args.sample))
    print(f"{total} possible changes in {len(files)} files; trying {len(todo)} with {args.workers} workers", flush=True)

    home = Path(tempfile.mkdtemp(prefix="openfactory-mutate-"))
    try:
        workers = [overlay(home / f"w{i}") for i in range(args.workers)]
        for stage, (name, folders) in enumerate(STAGES):     # the unchanged copy must pass, or every mutant would look noticed
            if tests_fail(workers[0], folders):
                print(f"{name} do not pass on an unchanged copy of the code, so nothing can be measured. Run: python3 check.py full")
                return 2
        free, results, started = list(workers), [], time.time()

        def work(job):
            harness = free.pop()
            try:
                return try_one(harness, *job)
            finally:
                free.append(harness)

        with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
            for done, result in enumerate(pool.map(work, todo), 1):
                results.append(result)
                if done % 25 == 0 or done == len(todo):
                    missed = sum(r["noticed_by"] is None for r in results)
                    print(f"  {done}/{len(todo)} tried, {missed} not noticed, {time.time() - started:.0f} s", flush=True)
    finally:
        shutil.rmtree(home, ignore_errors=True)

    survived = [r for r in results if r["noticed_by"] is None]
    print(f"\n{len(results) - len(survived)} of {len(results)} changes were noticed by a test ({100 * (len(results) - len(survived)) / max(len(results), 1):.0f}%)")
    for name, _ in STAGES:
        print(f"  {sum(r['noticed_by'] == name for r in results):>5}  first noticed by {name}")
    print(f"  {len(survived):>5}  noticed by nothing")
    by_file: dict = {}
    for r in results:
        have = by_file.setdefault(r["file"], [0, 0])
        have[0] += 1
        have[1] += r["noticed_by"] is None
    print("\n  by file (changes tried, not noticed)")
    for file, (tried, missed) in sorted(by_file.items(), key=lambda kv: -kv[1][1]):
        print(f"    {file:<48}{tried:>5}{missed:>5}")
    if survived:
        print("\n  not noticed: each is a line the tests run without checking, or a change that makes no difference")
        for r in survived:
            print(f"    {r['file']}:{r['line']}  {r['change']:<18} {r['code'][:110]}")
    if args.json:
        Path(args.json).write_text(json.dumps({"tried": len(results), "possible": total, "survived": survived, "results": results}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
