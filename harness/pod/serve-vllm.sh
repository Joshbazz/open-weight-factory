#!/usr/bin/env bash
# serve-vllm.sh [MAX_SEQS=8] [CTX=262144]: vLLM, serving this session's model to sessions that run at once
# (continuous batching). The DeepSeek Harness talks to /v1/chat/completions, which vLLM serves natively; Claude
# Code's /v1/messages is not covered here.
# It names no model. Which weights, which build of vLLM, the parsers, the KV cache's type, the chat template and how
# tokens are drafted are the model's facts, MODEL_* (model.sh; harness/models/<name>.json on the laptop). What is
# here is what every model is served with: the port, the name it answers to, the slots, and the LAB_* settings of a
# harness version. Until 2026-12-04 the facts of Qwen 3.8 and of Inkling 2 Mini were two branches of this script;
# tests/pod/test_serve_vllm.py holds it to the command lines their sessions recorded.
# LAB_DRY_RUN=1: print the command it would start with and stop. Nothing is installed, stopped or started.
set -euo pipefail
N=${1:-8}; C=${2:-262144}
. "$(dirname "$0")/model.sh"
DRY=${LAB_DRY_RUN:-0}
VB=$MODEL_VENV/bin
if [ "$DRY" != 1 ]; then
  # The engine and the weights: session-up.sh starts their install in the background; a pod without either gets it here.
  { [ -x "$VB/vllm" ] && [ -f "$MODEL_DIR/config.json" ]; } || bash "$KIT/install-vllm.sh"
  { [ -x "$VB/vllm" ] && [ -f "$MODEL_DIR/config.json" ]; } || { echo "$MODEL_NAME: $VB/vllm or $MODEL_DIR is missing after its install"; tail -5 /root/vllm-install.log 2>/dev/null; exit 1; }
  pkill -f "llama-serve[r]" || true; pkill -f "vllm serv[e]" || true
  # 12-01: an earlier pod's torch.compile and Triton caches, when the laptop is sending one (it touches
  # /root/engine-cache.coming first). Waits three minutes at most; without it vLLM compiles as before (S46: 58 s).
  if [ -f /root/engine-cache.coming ]; then
    for i in $(seq 1 180); do [ -f /root/engine-cache.tgz ] && break; sleep 1; done
    if [ -f /root/engine-cache.tgz ] && tar -xzf /root/engine-cache.tgz -C / 2>/dev/null; then echo "engine cache: unpacked after ${i}s"
    else echo "engine cache: not unpacked; compiling"; fi
  fi
  # flashinfer builds a kernel at first start and needs ninja and the CUDA compiler on PATH (first try, S4: "No such
  # file or directory: 'ninja'").
  command -v ninja >/dev/null || { apt-get install -y -qq --no-install-recommends ninja-build build-essential >/dev/null; }
fi
export PATH=$VB:/usr/local/cuda/bin:$PATH CUDA_HOME=/usr/local/cuda
for setting in ${MODEL_ENV[@]+"${MODEL_ENV[@]}"}; do export "${setting?}"; done      # what the model's recipe sets for the server
# LAB_STREAM_TAP=1 (S48, 12-01): pod/stream-tap.py takes 9931 and passes every request on to vLLM on 9930, keeping
# each builder's thinking as it streams so a nudge can hand it back (see stream-tap.py). The builders' jail and fence
# allow 9931 only, so the tap sits on that port and nothing else changes. Unset: vLLM on 9931, as before.
VPORT=9931
if [ "${LAB_STREAM_TAP:-0}" = 1 ]; then
  VPORT=9930
  [ "$DRY" = 1 ] || pgrep -f "stream-ta[p].py" >/dev/null || setsid nohup python3 "$KIT/tools/stream-tap.py" --port 9931 \
    --upstream 127.0.0.1:9930 > /root/stream-tap.log 2>&1 < /dev/null &
fi
ARGS=("$MODEL_DIR" --served-model-name "${MODEL_SERVED_AS[@]}" --host 127.0.0.1 --port "$VPORT" --max-model-len "$C"
      ${MODEL_CACHE_ARGS[@]+"${MODEL_CACHE_ARGS[@]}"}
      --gpu-memory-utilization 0.92 --max-num-seqs "$N" --enable-prefix-caching
      ${MODEL_PARSER_ARGS[@]+"${MODEL_PARSER_ARGS[@]}"} ${MODEL_MORE_ARGS[@]+"${MODEL_MORE_ARGS[@]}"})
# Reasoning effort for every request that does not set its own (the harness sets none): the chat template's own
# variable. Which efforts there are is the model's fact, checked on the laptop before a pod is rented.
# LAB_VLLM_THINKING=off (decision 29): no reasoning at all for requests that set nothing themselves, in place of an effort.
if [ "${LAB_VLLM_THINKING:-}" = off ]; then ARGS+=(--default-chat-template-kwargs '{"enable_thinking": false}')
elif [ -n "${LAB_VLLM_EFFORT:-low}" ]; then ARGS+=(--default-chat-template-kwargs "{\"reasoning_effort\": \"${LAB_VLLM_EFFORT:-low}\"}"); fi
# S20: a chat template of the lab's own, for a model that has one (MODEL_TEMPLATE, a file in the kit): the model's
# template plus one block, so "LAB-REASONING: <effort>" in a user message turns reasoning on for that request. vLLM
# otherwise uses the template inside the checkpoint. LAB_VLLM_TEMPLATE=model: the checkpoint's, whatever the kit has.
[ -n "$MODEL_TEMPLATE" ] && [ -f "$KIT/$MODEL_TEMPLATE" ] && [ "${LAB_VLLM_TEMPLATE:-lab}" != model ] && ARGS+=(--chat-template "/root/kit/$MODEL_TEMPLATE")
# LAB_VLLM_TEXT_ONLY=1 (v6): --language-model-only, vLLM's text-only mode: the vision encoder is not loaded or warmed
# up (S46: ~25 s of its start) and its memory goes to the KV cache. The harness sends no images.
[ "${LAB_VLLM_TEXT_ONLY:-0}" = 1 ] && ARGS+=(--language-model-only)
start() {   # start "$@" extra args; 0 = healthy, 1 = exited or never came up
  if [ "$DRY" = 1 ]; then echo "vllm serve ${ARGS[*]} $*"; return 0; fi
  echo "vllm serve ${ARGS[*]} $*" | tee /root/vllm.args; "$VB/vllm" --version | tee -a /root/vllm.args
  setsid nohup "$VB/vllm" serve "${ARGS[@]}" "$@" > /root/vllm.log 2>&1 < /dev/null &
  for i in $(seq 1 1200); do
    curl -sf http://127.0.0.1:9931/health >/dev/null && { echo "vllm up after ${i}s"; nvidia-smi --query-gpu=memory.used --format=csv,noheader; return 0; }
    pgrep -f "vllm serv[e]" >/dev/null || { echo "vllm exited during start"; grep -E "Error|error" /root/vllm.log | tail -5; return 1; }   # do not wait on a dead server
    sleep 1
  done
  echo "vllm did not come up"; tail -40 /root/vllm.log; return 1
}
said() { if [ "$DRY" = 1 ]; then echo "$1"; else echo "$1" | tee -a /root/vllm.args; fi; }
# LAB_SPEC_JSON: a drafting method other than the model's own, as vLLM's --speculative-config JSON (lab IDEAS.md,
# prompt lookup). Takes the place of the model's; no fallback, so a refusal is seen.
if [ -n "${LAB_SPEC_JSON:-}" ]; then
  start --speculative-config "$LAB_SPEC_JSON" && { said "speculative-config $LAB_SPEC_JSON"; exit 0; }
  said "speculative-config refused: $LAB_SPEC_JSON"; exit 1
fi
# LAB_MTP=1: the model's own way of drafting tokens (MODEL_DRAFT_ARGS: Qwen's multi-token prediction head, Inkling's
# DSpark). A model whose drafting stock vLLM may refuse (MODEL_DRAFT_MAY_BE_REFUSED=1: Qwen 3.8's, whose one public
# recipe ran a special image) is then started without it; any other model's refusal is a failed start.
if [ "${LAB_MTP:-0}" = 1 ] && [ -n "${MODEL_DRAFT_ARGS[*]-}" ]; then
  start "${MODEL_DRAFT_ARGS[@]}" && { said "drafting on: ${MODEL_DRAFT_ARGS[*]}"; exit 0; }
  [ "$MODEL_DRAFT_MAY_BE_REFUSED" = 1 ] || { said "drafting refused: ${MODEL_DRAFT_ARGS[*]}"; exit 1; }
  cp /root/vllm.log /root/vllm-mtp-failed.log; pkill -f "vllm serv[e]" || true; sleep 3
  # A refusal of a newer flag must not pass for a refusal of drafting and quietly start the server without it.
  [ "${LAB_VLLM_TEXT_ONLY:-0}" = 1 ] && { said "refused with --language-model-only and drafting; not falling back"; exit 1; }
  said "drafting refused; starting without it"
fi
start
