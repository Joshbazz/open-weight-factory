#!/usr/bin/env python3
"""replay_think.py EVENTS.jsonl [...]: what does thinking buy at a decision point? (lab IDEAS / Josh, 11-15)

For each recorded builder session this rebuilds the conversation up to a cut point (as replay.py does: plain chat
turns, tool calls written as text) and asks the server for the next action twice: with the server's default thinking
(effort low) and with thinking off for that request (chat_template_kwargs enable_thinking false). Generation stops at
the end of the first tool call. Cut points: "early" = after the 15th and 30th tool call while the real session had
not yet edited (would it start editing?), and "before_edit" = just before the session's first three edits.
Reported per mode and kind: how often the next action is an edit or write, tokens and seconds to that action, and
how much of the output was reasoning. A proxy: no tool schema and no system prompt, one sample per point.
"""
import argparse, gzip, json, re, sys, threading, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("events", nargs="+"); ap.add_argument("--out", type=int, default=6000)
ap.add_argument("--url", default="http://127.0.0.1:9931/v1/chat/completions"); ap.add_argument("--max-result", type=int, default=6000)
a = ap.parse_args()


def turns(path):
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
             "Call a tool by writing <tool_call>{\"name\": ..., \"arguments\": {...}}</tool_call>. To change a file, call edit with file_path, "
             "old_string and new_string, or write with file_path and content."}]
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


def ask(msgs, mode):
    body = {"model": "qwen3.8-27b", "messages": msgs, "max_tokens": a.out, "stream": True, "stream_options": {"include_usage": True},
            "temperature": 0.7, "top_p": 0.8, "stop": ["</tool_call>"]}
    if mode == "off":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(a.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0, usage, reasoning, content = time.time(), {}, "", ""
    with urllib.request.urlopen(req, timeout=900) as r:
        for line in r:
            if not line.startswith(b"data: {"):
                continue
            c = json.loads(line[6:])
            if c.get("usage"):
                usage = c["usage"]
            for ch in c.get("choices", []):
                d = ch.get("delta", {})
                reasoning += d.get("reasoning_content") or d.get("reasoning") or ""
                content += d.get("content") or ""
                for tc in d.get("tool_calls") or []:          # the server may lift a tool call out of the text
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        content += '<tool_call>{"name": "%s", "arguments": ' % fn["name"]
                    content += fn.get("arguments") or ""
    m = re.search(r'<tool_call>\s*\{\s*"name"\s*:\s*"(\w+)"', content)
    cmd = re.search(r'"command"\s*:\s*"([^"]{0,80})', content)
    return {"action": m.group(1) if m else "none", "bash": cmd.group(1) if (m and m.group(1) == "bash" and cmd) else None,
            "tokens": usage.get("completion_tokens", 0), "prompt_tokens": usage.get("prompt_tokens"), "seconds": round(time.time() - t0, 1),
            "reasoning_chars": len(reasoning), "content_chars": len(content), "head": content[:160]}


rows, lock = [], threading.Lock()


def session(path):
    ts = turns(path)
    calls = [i for i, (k, _) in enumerate(ts) if k.startswith("call:")]
    edits = [i for i, (k, _) in enumerate(ts) if k in ("call:edit", "call:write")]
    first = edits[0] if edits else len(ts)
    cuts = [(calls[n], "early") for n in (15, 30) if n < len(calls) and calls[n] < first] + [(i, "before_edit") for i in edits[:3]]
    for i, kind in cuts:
        m = messages(ts, i)
        for mode in ("low", "off"):
            try:
                r = ask(m, mode)
            except Exception as ex:
                r = {"error": str(ex)[:200]}
            r.update(session=path.split("/")[-3] if "/out/" in path else path.split("/")[-1], cut=i, kind=kind, mode=mode, real_next=ts[i][0])
            with lock:
                rows.append(r); print(json.dumps(r), flush=True)


th = [threading.Thread(target=session, args=(p,)) for p in a.events]
[t.start() for t in th]; [t.join() for t in th]
ok = [r for r in rows if "error" not in r]
for kind in ("early", "before_edit"):
    for mode in ("low", "off"):
        k = [r for r in ok if r["kind"] == kind and r["mode"] == mode]
        if k:
            n = len(k)
            print(json.dumps({"summary": f"{kind} / thinking {mode}", "points": n,
                              "next_action_is_edit_or_write": sum(r["action"] in ("edit", "write") for r in k),
                              "actions": {x: sum(r["action"] == x for r in k) for x in sorted({r["action"] for r in k})},
                              "mean_tokens_to_action": round(sum(r["tokens"] for r in k) / n), "mean_seconds_to_action": round(sum(r["seconds"] for r in k) / n, 1),
                              "mean_reasoning_chars": round(sum(r["reasoning_chars"] for r in k) / n), "mean_content_chars": round(sum(r["content_chars"] for r in k) / n)}))
print(json.dumps({"summary": "all", "requests": len(ok), "errors": len(rows) - len(ok)}))
