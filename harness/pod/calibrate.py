#!/usr/bin/env python3
"""calibrate.py [SRC_DIR] [PROMPT_TOKENS=80000] [GEN_TOKENS=400]

Session 0: does a slot keep its speed when its neighbours are busy? Sends a long prompt (repo source, about
PROMPT_TOKENS tokens) to llama-server on 1, then 2, then 3 slots at once and prints each request's own timings
(prompt tokens/s read, tokens/s generated), then each load's speed as a share of the solo speed. Every request
starts with a different line, so no slot can reuse another's cached prompt. Run on the pod; stdlib only.
"""
import json, os, sys, threading, time, urllib.request

SRC = sys.argv[1] if len(sys.argv) > 1 else "/home/builder/src/base"
PROMPT_TOK = int(sys.argv[2]) if len(sys.argv) > 2 else 80000
GEN = int(sys.argv[3]) if len(sys.argv) > 3 else 400
URL = "http://127.0.0.1:9931/v1/chat/completions"


def corpus(chars):
    out, n = [], 0
    for root, _d, files in sorted(os.walk(SRC)):
        for f in sorted(files):
            if f.endswith(".py"):
                t = open(os.path.join(root, f), errors="replace").read()
                out.append(f"# file: {f}\n{t}\n")
                n += len(t)
                if n >= chars:
                    return "".join(out)[:chars]
    return "".join(out)


def ask(tag, text, res):
    body = {"messages": [{"role": "user", "content": f"[{tag}] Below is source code. After it, list in plain words the "
                          f"ten functions you think are most important and why.\n\n{text}"}], "max_tokens": GEN,
            "cache_prompt": False}
    t0 = time.time()
    try:
        req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
        d = json.load(urllib.request.urlopen(req, timeout=3600))
        tm = d.get("timings", {})
        res[tag] = {"wall_s": round(time.time() - t0, 1), "prompt_n": tm.get("prompt_n"), "read_tok_s": round(tm.get("prompt_per_second", 0), 1),
                    "gen_n": tm.get("predicted_n"), "gen_tok_s": round(tm.get("predicted_per_second", 0), 2)}
    except Exception as e:                                  # noqa: BLE001 -- a failed request is a result too
        res[tag] = {"wall_s": round(time.time() - t0, 1), "error": f"{type(e).__name__}: {str(e)[:200]}"}


text = corpus(PROMPT_TOK * 4)                               # about 4 characters a token; the real count is printed
table = {}
for n in (1, 2, 3):
    res, th = {}, []
    for i in range(n):
        tag = f"load{n}-slot{i}-{int(time.time())}"
        th.append(threading.Thread(target=ask, args=(tag, text[i * 997:] if i else text, res)))
    t0 = time.time()
    [x.start() for x in th]; [x.join() for x in th]
    table[n] = {"wall_s": round(time.time() - t0, 1), "requests": res}
    print(json.dumps({"slots_busy": n, **table[n]}), flush=True)
ok = lambda n: [r for r in table[n]["requests"].values() if "error" not in r]
solo = ok(1)[0] if ok(1) else None
if solo:
    for n in (2, 3):
        rs = ok(n)
        if rs:
            print(json.dumps({"slots_busy": n, "gen_share_of_solo": round(min(r["gen_tok_s"] for r in rs) / solo["gen_tok_s"], 2),
                              "read_share_of_solo": round(min(r["read_tok_s"] for r in rs) / solo["read_tok_s"], 2),
                              "rule": "two runs at once only if gen_share_of_solo >= 0.80"}))
