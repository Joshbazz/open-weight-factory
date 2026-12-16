#!/usr/bin/env python3
"""repeat-guard.py EVENTS [--all]: has this session fallen into a repeat loop the tree-change check cannot see?

S23 part b alternated "Check the c8 test with debug" / "Remove all debug prints" on its own test file, 43 of its
last 51 calls. Each one changed the tree, so the stall nudge (no file change for N tokens) never fired and the
exact-call guard (loop-guard.py) never matched: the commands differed by a line.

Rule: among the last WINDOW tool calls, the same shell call (same description, or the same first 80 characters of
the command when there is none) made REPEAT times or more. Edit, write and read calls are not counted: six edits
to one file is ordinary work. Test runs (run-tests, pytest) are counted like any other shell call only when their
description repeats, which a normal edit-test cycle does too, so they are left out as well.

Prints one JSON line: {"loop": true, "what": "...", "times": n, "call": k} or {"loop": false}. With --all it
prints the first call number at which the rule would have fired (for replays on saved events). `--after N` looks
only at calls after the Nth (the watcher passes the call count at its nudge, so a second hit means the loop went
on after the nudge). `--plain` prints `CALLS|TIMES|what` with the text cut to letters, digits and spaces, or
nothing: safe to paste into a shell-built JSON line."""
import collections, gzip, json, re, sys

WINDOW, REPEAT = 20, 6
TESTS = re.compile(r"^\s*(cd \S+ && )?(run-tests|python3? -m pytest|pytest)\b")


def calls(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "tool_call":
                yield e


def key(e):
    if e.get("tool") != "bash":
        return None
    i = e.get("input") or {}
    cmd = str(i.get("command", ""))
    if TESTS.match(cmd):
        return None
    return " ".join(str(i.get("description") or cmd[:80]).lower().split()) or None


def check(keys):
    c = collections.Counter(k for k in keys[-WINDOW:] if k)
    if c:
        what, n = c.most_common(1)[0]
        if n >= REPEAT:
            return what, n
    return None


def main():
    path, every, plain = sys.argv[1], "--all" in sys.argv, "--plain" in sys.argv
    after = int(sys.argv[sys.argv.index("--after") + 1] or 0) if "--after" in sys.argv else 0
    keys, total = [], 0
    try:
        for e in calls(path):
            total += 1
            if total <= after:
                continue
            keys.append(key(e))
            if every and (hit := check(keys)):
                print(json.dumps({"loop": True, "what": hit[0], "times": hit[1], "call": len(keys), "ts": e.get("ts")}))
                return
    except OSError:
        pass
    hit = None if every else check(keys)
    if plain:
        if hit:
            print(f"{total}|{hit[1]}|" + re.sub(r"[^A-Za-z0-9 _.-]", "", hit[0])[:80])
        return
    print(json.dumps({"loop": True, "what": hit[0], "times": hit[1], "call": len(keys)} if hit else {"loop": False}))


if __name__ == "__main__":
    main()
