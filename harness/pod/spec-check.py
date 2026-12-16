#!/usr/bin/env python3
"""spec-check.py LABEL [--ref LABEL]  (no --ref: "!" outside "!=" is counted; none of the prompts needs one): is a drafting server still producing the model's own output?

Speculative decoding is meant to be lossless; two public reports on SM12x say this port may not be (issue #4 on
Tencent/DSpine: greedy differs at near-ties on 2 of 6 prompts; stray token 0, "!", inside sampled answers).
This sends six code-shaped prompts twice: greedy (temperature 0) and sampled (0.7, as the builders run).
Saves /root/bench/check-LABEL.json. With --ref, compares greedy answers to the reference server's byte for byte
and reports "!" counts against the reference's (a code answer with extra "!" is the failure that matters).
Thinking is off per request so both servers answer the same way whatever their default.
"""
import argparse, json, os, urllib.request

PROMPTS = [
    "Write a Python function that merges overlapping intervals given as a list of [start, end] pairs. Code only.",
    "Write a pytest test file for a function parse_price(s: str) -> Decimal that accepts '$1,234.50' and '1234.5'. Code only.",
    "Write a SQL query that returns each customer's most recent order with its total, from tables customers(id, name) and orders(id, customer_id, created_at, total).",
    "Return a JSON array of five objects with keys title, author, year for well-known novels. JSON only.",
    "Refactor this into a dataclass with type hints:\nclass P:\n    def __init__(self, a, b, c=None):\n        self.a=a; self.b=b; self.c=c or []\n",
    "Write a Python function retry(fn, attempts=5) that retries with exponential backoff and re-raises the last error. Code only.",
]


def ask(prompt, temperature):
    body = json.dumps({"model": "qwen3.8-27b", "temperature": temperature, "max_tokens": 400, "seed": 7,
                       "chat_template_kwargs": {"enable_thinking": False},
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("http://127.0.0.1:9931/v1/chat/completions", body,
                                 {"Content-Type": "application/json", "Authorization": "Bearer lab-local"})
    return json.load(urllib.request.urlopen(req, timeout=600))["choices"][0]["message"]["content"] or ""


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("label"); ap.add_argument("--ref"); a = ap.parse_args()
    os.makedirs("/root/bench", exist_ok=True)
    res = {"greedy": [ask(p, 0) for p in PROMPTS], "sampled": [ask(p, 0.7) for p in PROMPTS]}
    json.dump(res, open(f"/root/bench/check-{a.label}.json", "w"), indent=1)
    bang = lambda t: t.count("!") - t.count("!=")
    out = {"label": a.label, "bang_greedy": sum(bang(t) for t in res["greedy"]), "bang_sampled": sum(bang(t) for t in res["sampled"]),
           "bang_where": [t[max(0, t.find("!") - 30):t.find("!") + 30] for t in res["sampled"] + res["greedy"] if bang(t) > 0][:6]}
    if a.ref:
        ref = json.load(open(f"/root/bench/check-{a.ref}.json"))
        out.update(ref=a.ref, greedy_identical=sum(x == y for x, y in zip(res["greedy"], ref["greedy"])), of=len(PROMPTS),
                   ref_bang_greedy=sum(bang(t) for t in ref["greedy"]), ref_bang_sampled=sum(bang(t) for t in ref["sampled"]))
    print(json.dumps(out))


if __name__ == "__main__":
    main()
