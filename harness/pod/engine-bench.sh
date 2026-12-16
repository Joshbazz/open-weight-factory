#!/usr/bin/env bash
# engine-bench.sh: session 17. SGLang + DSpine only, on an RTX PRO 6000 96 GB, measured exactly as S10 measured
# vLLM 0.33 + MTP-3 on the same card type (Josh 11-19: no plain-SGLang arm, no vLLM re-run; S10 is the reference):
#   S10: serve-vllm.sh 8 262144, LAB_VLLM_EFFORT=low; replay.py <S10's three build sessions> --points 6 --out 500
#        -> records/S10/replay-mtp3.jsonl; calibrate2.py --ctx 8000 --streams 1,3 --out 1500 -> fence-and-speed.txt
# Run as root on the pod after `lab.py send-bench`, detached:
#   setsid nohup bash /root/kit/engine-bench.sh > /root/bench/engine-bench.log 2>&1 < /dev/null &
set -uo pipefail
mkdir -p /root/bench; cd /root/bench
export LAB_VLLM_EFFORT=low            # S10's server setting (serve-sglang.sh applies it through the chat template)
EV=$(ls /root/kit/events/*.jsonl.gz)
L=sgl-dspine

echo "== $(date -u +%FT%TZ) start; $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader)"
apt-get update -qq && apt-get install -y -qq --no-install-recommends git curl ca-certificates >/dev/null
if ! LAB_SGL_SPEC=dspine bash /root/kit/serve-sglang.sh 8 262144; then
  echo "!! $L did not start"; gzip -c /root/sglang.log > $L.server.log.gz; ls /root/sglang-draft-*-failed.log 2>/dev/null
  echo "== $(date -u +%FT%TZ) BENCH FAILED"; exit 1
fi
cp /root/sglang.args $L.args
echo "== $(date -u +%T) replay (S10 settings)"
python3 /root/kit/replay.py $EV --points 6 --out 500 > $L-replay.jsonl 2>&1; grep summary $L-replay.jsonl
echo "== $(date -u +%T) filler 8K x 1,3, 1500 out (S10 settings)"
python3 /root/kit/calibrate2.py --ctx 8000 --streams 1,3 --out 1500 > $L-cal8k.jsonl 2>&1; cut -c1-200 $L-cal8k.jsonl
echo "== $(date -u +%T) filler 150K x 1,3 (no S10 reference; long-context check)"
python3 /root/kit/calibrate2.py --ctx 150000 --streams 1,3 --out 1000 > $L-cal150k.jsonl 2>&1; cut -c1-200 $L-cal150k.jsonl
echo "== $(date -u +%T) output check"
python3 /root/kit/spec-check.py $L
grep -iE "accept" /root/sglang.log | tail -5
gzip -c /root/sglang.log > $L.server.log.gz
pkill -f "sglang serv[e]" || true
echo "== $(date -u +%FT%TZ) BENCH DONE"
