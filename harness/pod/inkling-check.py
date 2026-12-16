#!/usr/bin/env python3
"""inkling-check.py MODEL: two requests to 127.0.0.1:9931. (1) a short coding question: is reasoning split from
content? (2) one tool offered and needed: does a parsed tool call come back? Prints one JSON object."""
import http.client, json, sys, time
def post(body):
    c = http.client.HTTPConnection("127.0.0.1", 9931, timeout=600); t = time.time()
    c.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
    r = c.getresponse(); d = json.loads(r.read()); return r.status, round(time.time() - t, 1), d
m = sys.argv[1]; out = {}
s, w, d = post({"model": m, "max_tokens": 2000, "messages": [{"role": "user", "content": "Write a Python function that returns the n-th Fibonacci number iteratively. Code only."}]})
msg = (d.get("choices") or [{}])[0].get("message", {})
out["plain"] = {"status": s, "wall_s": w, "usage": d.get("usage"), "reasoning_chars": len(msg.get("reasoning_content") or msg.get("reasoning") or ""),
                "content": (msg.get("content") or "")[:300], "error": d.get("error") or d.get("message")}
tools = [{"type": "function", "function": {"name": "run_bash", "description": "Run a shell command and return its output",
          "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}]
s, w, d = post({"model": m, "max_tokens": 2000, "tools": tools, "messages": [{"role": "user", "content": "List the files in /root/kit using the tool."}]})
ch = (d.get("choices") or [{}])[0]; msg = ch.get("message", {})
out["tool"] = {"status": s, "wall_s": w, "finish": ch.get("finish_reason"), "tool_calls": msg.get("tool_calls"), "content": (msg.get("content") or "")[:300],
               "usage": d.get("usage"), "error": d.get("error") or d.get("message")}
print(json.dumps(out, indent=1))
