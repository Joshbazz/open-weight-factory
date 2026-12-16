#!/usr/bin/env python3
"""calibrate2.py [--ctx TOKENS] [--out TOKENS] [--streams 1,2,4,8] [--model qwen3.8-27b]

Throughput of whatever serves 127.0.0.1:9931 over /v1/chat/completions (llama-server or vLLM), for N requests at
once. Each request carries its own filler prompt of about --ctx tokens (different per stream, so nothing is shared
but the server) and asks for --out tokens. Prints one JSON line per N: per-stream time to first token, generation
tokens/s, and the aggregate tokens/s, which is what a pod full of builders gets. Run as root on the pod.
The question it answers (S0 calibration, llama.cpp: 2 streams = 0.14 of solo): do sessions share a GPU or queue?
"""
import argparse, http.client, json, threading, time

def one(i, ctx, out, model, res):
    words = " ".join(f"alpha{i}-{k} beta gamma delta" for k in range(ctx // 8))     # ~ctx tokens, unique per stream
    body = json.dumps({"model": model, "stream": True, "max_tokens": out, "temperature": 0.7, "stream_options": {"include_usage": True},
                       "messages": [{"role": "user", "content": words + "\n\nWrite a long, detailed essay about rivers. Do not stop early."}]})
    t0 = time.time(); first = None; n = 0; usage = {}
    c = http.client.HTTPConnection("127.0.0.1", 9931, timeout=3600)
    c.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json", "Authorization": "Bearer lab-local"})
    r = c.getresponse()
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data: ") or line == "data: [DONE]":
            continue
        try: d = json.loads(line[6:])
        except ValueError: continue
        if d.get("usage"): usage = d["usage"]
        for ch in d.get("choices", []):
            delta = ch.get("delta") or {}
            if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                first = first or time.time(); n += 1
    t1 = time.time()
    gen = usage.get("completion_tokens") or n
    res[i] = {"status": r.status, "ttft_s": round((first or t1) - t0, 1), "wall_s": round(t1 - t0, 1), "prompt_tokens": usage.get("prompt_tokens"),
              "gen_tokens": gen, "gen_tok_s": round(gen / max(t1 - (first or t0), 0.001), 1)}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--ctx", type=int, default=20000); ap.add_argument("--out", type=int, default=400)
    ap.add_argument("--streams", default="1,2,4,8"); ap.add_argument("--model", default="qwen3.8-27b"); a = ap.parse_args()
    solo = None
    for n in [int(x) for x in a.streams.split(",")]:
        res = {}; th = [threading.Thread(target=one, args=(i + 100 * n, a.ctx, a.out, a.model, res)) for i in range(n)]
        t0 = time.time(); [t.start() for t in th]; [t.join() for t in th]; wall = time.time() - t0
        agg = sum(r["gen_tokens"] for r in res.values()) / wall
        solo = solo or agg
        print(json.dumps({"streams": n, "ctx": a.ctx, "wall_s": round(wall, 1), "aggregate_gen_tok_s": round(agg, 1),
                          "aggregate_vs_solo": round(agg / solo, 2), "per_stream": list(res.values())}), flush=True)

if __name__ == "__main__":
    main()
