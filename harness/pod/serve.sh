#!/usr/bin/env bash
# Start llama-server on the pod. 127.0.0.1 only, no --slot-save-path (no prompt persistence), log on /root.
# Usage: serve.sh MODEL.gguf [PARALLEL=3] [CTX_PER_SLOT=131072] [THINK=off]
# /root/chat-template.jinja = the model's template in the kit (MODEL_TEMPLATE; for Qwen 3.8, qwen-chat-template.jinja:
# the GGUF's own Unsloth template with one change, a later system message renders in place instead of raising.
# Without it every Claude Code request returned 500, 2026-11-12).
# The name it answers to, its draft file and its sampling for thinking on and off are the model's facts (model.sh).
set -euo pipefail
. "$(dirname "$0")/model.sh"
OFF=(${MODEL_SAMPLING_THINKING_OFF[@]+"${MODEL_SAMPLING_THINKING_OFF[@]}"}); ON=(${MODEL_SAMPLING_THINKING_ON[@]+"${MODEL_SAMPLING_THINKING_ON[@]}"})
DRAFT=/root/model/$(basename "${MODEL_DRAFT_FILE:-none}")
M=${1:?model path}; P=${2:-3}; C=${3:-131072}
THINK=${4:-off}   # off (decision 12): `--reasoning off` and the model's non-thinking sampling.
                  # on: the model's default, which is reasoning effort xhigh, with the thinking-mode sampling.
if [ "$THINK" = off ]; then TK=(--reasoning off "${OFF[@]}")   # this build: kwargs enable_thinking is deprecated for --reasoning
elif [ "$THINK" = low ] || [ "$THINK" = medium ]; then TK=(--reasoning on --reasoning-effort "$THINK" "${ON[@]}")   # decision 16
else TK=("${ON[@]}"); fi
[ -f "$M" ] || { echo "serve.sh: no model at $M"; exit 1; }
[ -f /root/chat-template.jinja ] || { echo "serve.sh: /root/chat-template.jinja is missing; refusing to start without the patched chat template"; exit 1; }
pkill -f llama-server || true
ARGS="-m $M --host 127.0.0.1 --port 9931 --parallel $P -c $((P*C)) --alias ${MODEL_SERVED_AS[0]} --chat-template-file /root/chat-template.jinja -ngl 999 -fa on --cache-type-k q8_0 --cache-type-v q8_0 --jinja --metrics --no-webui"
# Multi-token prediction (LAB_MTP=1): the model's own draft head, from the MTP file beside the model, verified by
# the main model, so the output distribution is the model's but not byte-identical to serial decoding. Untested
# here until the calibration session; flag names are this build's (strings on the binary), not yet run.
if [ "${LAB_MTP:-0}" = 1 ] && [ -f "$DRAFT" ]; then
  TK+=(--spec-type draft-mtp --spec-draft-model "$DRAFT" --spec-draft-n-max "${LAB_MTP_N:-$MODEL_DRAFT_TOKENS}")
fi
echo "llama-server $ARGS ${TK[*]}" | tee /root/llama-server.args
# shellcheck disable=SC2086
setsid nohup "$(cat /root/llama.path 2>/dev/null || echo /workspace/bin/llama.cpp)/llama-server" $ARGS "${TK[@]}" > /root/llama-server.log 2>&1 < /dev/null &
for i in $(seq 1 180); do curl -sf http://127.0.0.1:9931/health >/dev/null && { echo "server up after ${i}s"; exit 0; }; sleep 1; done
echo "server did not come up"; tail -30 /root/llama-server.log; exit 1
