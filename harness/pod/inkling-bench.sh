#!/usr/bin/env bash
# inkling-bench.sh: session 33. Can vLLM nightly serve thinkingmachines/Inkling-2-Mini on an RTX PRO 6000 96 GB, and
# how fast, measured with the same calibrate2.py runs as the Qwen3.8-27B references (S10: 8K x 1,3, 1500 out;
# S8: 11K x 3,6,8). Serve flags from recipes.vllm.ai/thinkingmachines/Inkling-2-Mini (read 2026-11-23): nightly
# cu130 wheel, --reasoning-parser inkling, --tool-call-parser inkling, DSpark 7 drafted tokens.
# Run as root on the pod, detached: setsid nohup bash /root/kit/inkling-bench.sh > /root/bench/inkling-bench.log 2>&1 < /dev/null &
set -uo pipefail
mkdir -p /root/bench; cd /root/bench
M=inkling-2-mini; P=9931
echo "== $(date -u +%FT%TZ) start; $(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)"
apt-get update -qq && apt-get install -y -qq --no-install-recommends git curl ca-certificates ninja-build build-essential >/dev/null
# The nightly is versioned 0.34.0rc1.devN, which sorts below the 0.34.0 release, so "-U vllm --pre" installs the
# release (first try, S33: "model type `inkling2_loop` ... Transformers does not recognize"). Pin the nightly version read from the index.
W=$(curl -sL https://wheels.vllm.ai/nightly/vllm/ | grep -o '>vllm-[^"<]*x86_64.whl' | sed 's/^>vllm-//; s/-cp.*//' | sort -u | tail -1)   # the version, e.g. 0.34.0rc1.dev156+g4e3463c87
t0=$(date +%s)
[ -x /root/vn/bin/uv ] || { python3 -m venv /root/vn && /root/vn/bin/pip -q install -U uv "huggingface_hub[hf_xet]"; }
[ -f /root/inkling/config.json ] || HF_HOME=/root/hf-home /root/vn/bin/hf download thinkingmachines/Inkling-2-Mini --local-dir /root/inkling > /root/bench/download.log 2>&1
/root/vn/bin/uv pip install --python /root/vn/bin/python -U "vllm==$W" --pre \
  --extra-index-url https://wheels.vllm.ai/nightly --extra-index-url https://download.pytorch.org/whl/cu130 \
  --index-strategy unsafe-best-match > /root/bench/install-nightly.log 2>&1 || { echo "!! install failed"; tail -20 /root/bench/install-nightly.log; echo "== BENCH FAILED"; exit 1; }
echo "== $(date -u +%T) nightly $W installed in $(( $(date +%s) - t0 ))s; $(/root/vn/bin/vllm --version 2>&1 | tail -1); $(du -sh /root/inkling | cut -f1) model"
export PATH=/root/vn/bin:/usr/local/cuda/bin:$PATH CUDA_HOME=/usr/local/cuda
SPEC='{"method":"dspark","num_speculative_tokens":7,"draft_sample_method":"probabilistic"}'
start() {  # start TAG CTX SEQS [extra...]
  local tag=$1 ctx=$2 seqs=$3; shift 3
  pkill -f "vllm serv[e]" 2>/dev/null; sleep 3
  local A=(/root/inkling --served-model-name $M --host 127.0.0.1 --port $P --max-model-len "$ctx" --max-num-seqs "$seqs"
           --gpu-memory-utilization 0.92 --enable-prefix-caching --reasoning-parser inkling --enable-auto-tool-choice --tool-call-parser inkling "$@")
  echo "vllm serve ${A[*]}" | tee $tag.args
  setsid nohup /root/vn/bin/vllm serve "${A[@]}" > /root/bench/$tag.server.log 2>&1 < /dev/null &
  for i in $(seq 1 1500); do
    curl -sf http://127.0.0.1:$P/health >/dev/null && { echo "== $(date -u +%T) $tag up after ${i}s; gpu $(nvidia-smi --query-gpu=memory.used --format=csv,noheader)"; return 0; }
    pgrep -f "vllm serv[e]" >/dev/null || { echo "!! $tag exited during start"; grep -E "Error|error|Traceback" $tag.server.log | tail -8; tail -5 $tag.server.log; return 1; }
    sleep 1
  done
  echo "!! $tag did not come up in 1500s"; tail -20 $tag.server.log; return 1
}
TAG=ds7
if ! start ds7 262144 8 --speculative-config "$SPEC"; then
  echo "== DSpark start failed; trying without drafting"; TAG=plain
  start plain 262144 8 || { echo "== $(date -u +%FT%TZ) BENCH FAILED"; exit 1; }
fi
grep -iE "kv cache|maximum concurrency|max_model_len|GiB" $TAG.server.log | tail -8
echo "== $(date -u +%T) warm-up + tool call check"
python3 /root/kit/inkling-check.py $M > $TAG-check.json 2>&1; cat $TAG-check.json | cut -c1-1500
echo "== $(date -u +%T) filler 8K x 1,3, 1500 out (S10 Qwen reference: 79.4 one, 73.0-76.6 each for three)"
python3 /root/kit/calibrate2.py --model $M --ctx 8000 --streams 1,3 --out 1500 > $TAG-cal8k.jsonl 2>&1; cut -c1-700 $TAG-cal8k.jsonl
echo "== $(date -u +%T) filler 11K x 3,6,8, 1500 out (S8 Qwen reference per stream: 76-81, 64-75, 56-70)"
python3 /root/kit/calibrate2.py --model $M --ctx 11000 --streams 3,6,8 --out 1500 > $TAG-cal11k.jsonl 2>&1; cut -c1-1200 $TAG-cal11k.jsonl
echo "== $(date -u +%T) filler 150K x 1,3, 1000 out (long prompt)"
python3 /root/kit/calibrate2.py --model $M --ctx 150000 --streams 1,3 --out 1000 > $TAG-cal150k.jsonl 2>&1; cut -c1-700 $TAG-cal150k.jsonl
grep -iE "accept|draft" $TAG.server.log | tail -5
if [ $TAG = ds7 ]; then
  echo "== $(date -u +%T) same server without drafting, 8K x 1,3"
  if start plain 262144 8; then python3 /root/kit/calibrate2.py --model $M --ctx 8000 --streams 1,3 --out 1500 > plain-cal8k.jsonl 2>&1; cut -c1-700 plain-cal8k.jsonl; fi
fi
echo "== $(date -u +%T) does the full 1,048,576 context start on this card (2 seqs)?"
if start ctx1m 1048576 2 --speculative-config "$SPEC"; then
  grep -iE "kv cache|maximum concurrency|GiB" ctx1m.server.log | tail -6
  python3 /root/kit/calibrate2.py --model $M --ctx 500000 --streams 1 --out 500 > ctx1m-cal500k.jsonl 2>&1; cut -c1-500 ctx1m-cal500k.jsonl
fi
pkill -f "vllm serv[e]" 2>/dev/null
for f in *.server.log; do gzip -f "$f"; done
echo "== $(date -u +%FT%TZ) BENCH DONE"
