#!/usr/bin/env python3
"""loop-guard.py: a PreToolUse hook that stops a builder session from repeating itself (run B-3: 'head -80' on
five files, 53 to 108 times each, for 28 minutes; ledger S1c-B3).

Reads the hook's JSON on stdin. For Bash, Read, Grep and Glob it remembers each exact call. The same call seen
again with no Edit or Write since is refused (exit 2; the message on stderr goes back to the model). After
STOP_AT refusals in one session the hook ends the session and writes out/loop.json, so a loop costs minutes.
State lives in <run>/out/loop-state.json. An Edit or Write clears the memory: files changed, re-reading is fair.
"""
import hashlib, json, os, sys, time

ALLOW_REPEATS = 1        # a second identical call is let through once (a model may re-check); the third is refused
STOP_AT = 12             # refusals in one session before the session is ended


def main():
    try:
        h = json.load(sys.stdin)
    except ValueError:
        return 0
    tool, inp, cwd = h.get("tool_name", ""), h.get("tool_input", {}), h.get("cwd") or os.getcwd()
    out = os.path.join(os.path.dirname(cwd.rstrip("/")) if os.path.basename(cwd.rstrip("/")) == "work" else cwd, "out")
    if not os.path.isdir(out):
        return 0                                        # not a builder run folder: stay out of the way
    f = os.path.join(out, "loop-state.json")
    try:
        st = json.load(open(f))
    except (OSError, ValueError):
        st = {"seen": {}, "refused": 0, "calls": 0}
    st["calls"] += 1
    if tool in ("Edit", "Write", "NotebookEdit"):
        if not str(inp.get("file_path", "")).endswith("/TODO.md"):      # ticking the todo list is not progress on the code
            st["seen"] = {}
    elif tool in ("Bash", "Read", "Grep", "Glob") and not str(inp.get("command", "")).lstrip().startswith("run-tests"):
        key = hashlib.sha1(json.dumps([tool, inp], sort_keys=True).encode()).hexdigest()[:16]
        n = st["seen"].get(key, 0) + 1
        st["seen"][key] = n
        if n > 1 + ALLOW_REPEATS:
            st["refused"] += 1
            json.dump(st, open(f, "w"))
            if st["refused"] >= STOP_AT:
                json.dump({"stopped": True, "at": time.time(), "calls": st["calls"], "refused": st["refused"], "last": [tool, inp]},
                          open(os.path.join(out, "loop.json"), "w"))
                print(json.dumps({"continue": False, "stopReason": f"loop guard: {st['refused']} repeated calls refused"}))
                return 0
            print(f"Refused: you have already made this exact {tool} call {n - 1} times and nothing has changed since, "
                  "so the result is the same. Do not repeat it. Take the next open item on your todo list: make an edit, "
                  "write a test, or run a test file.", file=sys.stderr)
            return 2
    json.dump(st, open(f, "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
