#!/usr/bin/env bash
# think-check.sh: is thinking really off? Run as root on the pod after session-up.sh and fence.sh, before a round.
# One short Claude Code request as the builder, through the jail, with the same environment a builder session
# gets. Counts thinking in what came back and shows what the server was asked. Exit 0 = no thinking seen.
set -uo pipefail
B=/home/builder; D=$B/think-check; rm -rf $D; install -d -o builder -g builder $D
L0=$(wc -l < /root/llama-server.log)
runuser -u builder -- env HOME=$B USER=builder LOGNAME=builder python3 /usr/local/lib/lab/jail.py 9931 -- bash -c '
  B='$B'; R='$D'; . '$B'/tools/lab.env; eval "$(grep "^export \|MAX_THINKING" '$B'/tools/agent.sh)"; cd '$D' &&
  timeout 300 claude -p "A farmer has 17 sheep. All but 9 run away. How many are left? Answer with the number, then one sentence saying why." \
    --model qwen3.8-27b --output-format stream-json --verbose < /dev/null > '$D'/out.jsonl 2> '$D'/err.txt'
THINK_MODE=$(. $B/tools/lab.env 2>/dev/null; echo ${LAB_THINKING:-off}) python3 - $D/out.jsonl <<'PY'
import json, sys
est = blocks = out = 0; text = ""
for l in open(sys.argv[1]):
    try: e = json.loads(l)
    except ValueError: continue
    if e.get("type") == "system" and e.get("subtype") == "thinking_tokens": est += e.get("estimated_tokens_delta", 0)
    if e.get("type") == "assistant":
        for c in e["message"]["content"]:
            if c["type"] in ("thinking", "redacted_thinking"): blocks += 1
            if c["type"] == "text": text += c["text"]
    if e.get("type") == "result": out = (e.get("usage") or {}).get("output_tokens", 0); print("result:", str(e.get("result"))[:200])
print(json.dumps({"thinking_blocks": blocks, "thinking_tokens_estimate": est, "output_tokens": out, "answer": text[:200]}))
import os
mode = os.environ.get("THINK_MODE", "off")
if mode == "off": sys.exit(0 if blocks == 0 and est == 0 else 4)
sys.exit(0 if 0 < est <= 400 else 5)     # low: some thinking, and little of it, on a one-line question
PY
RC=$?
echo "== server log since the request (sampling, reasoning, template lines)"
tail -n +$((L0+1)) /root/llama-server.log | grep -i -E "temp|top_p|reasoning|thinking|enable_thinking|n_gen|eval time" | head -12 | cut -c1-220
[ $RC = 0 ] && echo "THINK CHECK OK ($(grep LAB_THINKING $B/tools/lab.env))" || echo "THINK CHECK FAILED (rc $RC; 4 = thinking seen with thinking off, 5 = none or over 400 tokens with a low setting)"
exit $RC
