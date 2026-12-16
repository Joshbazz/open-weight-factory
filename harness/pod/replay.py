#!/usr/bin/env python3
"""replay.py EVENTS.jsonl[.gz] [...] [--points 6] [--out 600]: a speed test on real builder context.

The calibration prompt is filler text; a builder session is file contents and edits, which is where drafting
(MTP, prompt lookup) should differ most. For each recorded session (the harness's own event stream) this rebuilds
the conversation up to a cut point as plain chat turns (the packet prompt is not in the events, so the first turn
is a short stand-in; tool calls and results are written out as text), and asks the server for the next turn.
Cut points are the steps just before the session's own edits (the model is about to write code it has just read)
and, for contrast, before reads. One request per session at a time; sessions run together, as in a build.
Prints one JSON line per request and a summary. It is a proxy, not an exact replay: no tool schema, no system prompt.
"""
import argparse, gzip, json, sys, threading, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("events", nargs="+"); ap.add_argument("--points", type=int, default=6); ap.add_argument("--out", type=int, default=600)
ap.add_argument("--url", default="http://127.0.0.1:9931/v1/chat/completions"); ap.add_argument("--max-result", type=int, default=6000)
a = ap.parse_args()


def turns(path):
    """[(kind, text)] in order: 'call:<tool>' for the model's tool calls and words, 'result' for what came back."""
    out = []
    for line in (gzip.open(path, "rt", errors="replace") if path.endswith(".gz") else open(path, errors="replace")):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = e.get("type")
        if t == "tool_call":
            out.append((f"call:{e['tool']}", f"<tool_call>{json.dumps({'name': e['tool'], 'arguments': e.get('input')})}</tool_call>"))
        elif t == "tool_result":
            out.append(("result", str(e.get("result"))[:a.max_result]))
        elif t == "text" and e.get("text", "").strip():
            out.append(("say", e["text"]))
    return out


def messages(ts, upto):
    msgs = [{"role": "user", "content": "You are building one part of a ticket in a Python repository. Use your tools: read, grep, edit, write, bash. "
                                        "To change a file, call edit with file_path, old_string and new_string, or write with file_path and content."}]
    for kind, text in ts[:upto]:
        role = "user" if kind == "result" else "assistant"
        text = ("Tool result:\n" + text) if kind == "result" else text
        if msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": role, "content": text})
    if msgs[-1]["role"] == "assistant":
        msgs.append({"role": "user", "content": "Continue."})
    return msgs


def ask(msgs):
    body = {"model": "qwen3.8-27b", "messages": msgs, "max_tokens": a.out, "stream": True, "stream_options": {"include_usage": True}, "temperature": 0.7, "top_p": 0.8}
    req = urllib.request.Request(a.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0, first, usage = time.time(), None, {}
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            if not line.startswith(b"data: {"):
                continue
            c = json.loads(line[6:])
            if c.get("usage"):
                usage = c["usage"]
            for ch in c.get("choices", []):
                d = ch.get("delta", {})
                if (d.get("content") or d.get("reasoning_content") or d.get("reasoning") or d.get("tool_calls")) and first is None:
                    first = time.time()
    end = time.time()
    n = usage.get("completion_tokens", 0)
    return {"prompt_tokens": usage.get("prompt_tokens"), "gen_tokens": n, "ttft_s": round((first or end) - t0, 2),
            "gen_tok_s": round(n / max(end - (first or t0), 1e-6), 1)}


rows, lock = [], threading.Lock()


def session(path):
    ts = turns(path)
    edits = [i for i, (k, _) in enumerate(ts) if k in ("call:edit", "call:write")]
    reads = [i for i, (k, _) in enumerate(ts) if k == "call:read" and i > 10]
    half = a.points // 2
    cuts = [(i, "before_edit") for i in edits[:: max(1, len(edits) // max(half, 1))][:half]] + \
           [(i, "before_read") for i in reads[:: max(1, len(reads) // max(a.points - half, 1))][: a.points - half]]
    for i, kind in sorted(cuts):
        try:
            r = ask(messages(ts, i))
        except Exception as ex:                       # a context too long or a refused request must not end the test
            r = {"error": str(ex)[:200]}
        r.update(session=path.split("/")[-1], cut=i, kind=kind)
        with lock:
            rows.append(r); print(json.dumps(r), flush=True)


th = [threading.Thread(target=session, args=(p,)) for p in a.events]
t0 = time.time()
[t.start() for t in th]; [t.join() for t in th]
ok = [r for r in rows if "error" not in r and r["gen_tokens"]]
for kind in ("before_edit", "before_read"):
    k = [r for r in ok if r["kind"] == kind]
    if k:
        print(json.dumps({"summary": kind, "requests": len(k), "gen_tokens": sum(r["gen_tokens"] for r in k),
                          "mean_gen_tok_s": round(sum(r["gen_tok_s"] for r in k) / len(k), 1),
                          "token_weighted_gen_tok_s": round(sum(r["gen_tokens"] for r in k) / sum(r["gen_tokens"] / r["gen_tok_s"] for r in k), 1)}))
print(json.dumps({"summary": "all", "requests": len(ok), "errors": len(rows) - len(ok), "wall_s": round(time.time() - t0, 1), "sessions_at_once": len(a.events)}))
