#!/usr/bin/env bash
# serve-sglang.sh [MAX_SEQS=8] [CTX=262144]: SGLang in place of vLLM, same port (9931), same served name, so the
# harness and pod/replay.py / pod/calibrate2.py need no change. Drafting: Tencent's DSpine (block 16) or none.
# DRAFT, NOT YET RUN (written 2026-11-19, ledger R-DSPINE).
#
# Sources (read 2026-11-19, primary unless marked):
#   model card  huggingface.co/tencent/Qwen3.8-27B-DSpine-b16 (Hopper command: fa3 everywhere, SGLang 0.5.22, BF16)
#   repo        github.com/Tencent/DSpine @ 6b2dcc3 (pyproject pins sglang==0.5.22, torch==2.14.1, flashinfer 0.7.1)
#   issue #2    maintainer, 2026-11-19: verified on an RTX PRO 6000 Blackwell (SM120) with Qwen3.8-27B-FP8 and
#               --attention-backend triton --speculative-draft-attention-backend fa4 --linear-attn-backend triton
#   issue #4    FA3 asserts on SM12x; FlashInfer as the DRAFT backend gives "!!!!" garbage; a GB10 user saw stray
#               token 0 ("!") in sampled (T>0) output on the generic sampling path. Not shown fixed. pod/spec-check.py
#               counts it; a run with stray "!" in code is a broken server, not a slow one.
#
# Knobs (all optional):
#   LAB_SGL_SPEC=dspine|none   none = plain decoding on the same engine (separates engine from drafting)
#   LAB_SGL_MODEL=fp8|bf16     fp8 = the model's FP8 file (for Qwen 3.8, the one vLLM serves: same weights both engines)
#   LAB_SGL_DRAFT_ATTN="fa4 triton"   draft attention backends tried in order; first that comes up is kept
#   LAB_SGL_MEM=0.85           --mem-fraction-static
#   LAB_VLLM_THINKING=off / LAB_VLLM_EFFORT=low   same meaning as serve-vllm.sh, applied through the chat template
#                              (SGLang takes the template's variables per request; the harness sends none)
set -euo pipefail
. "$(dirname "$0")/model.sh"      # which weights, the draft model, the parsers and the template: the model's facts
N=${1:-8}; C=${2:-262144}
DSPINE_COMMIT=${LAB_DSPINE_COMMIT:-6b2dcc37276dfa3046ef96603ab5a16586219e3e}
SPEC=${LAB_SGL_SPEC:-dspine}; MODEL=${LAB_SGL_MODEL:-fp8}
V=/root/sgl

# 1. install: SGLang through the DSpine plugin's own pins, in its own venv (vLLM keeps /root/vllm)
if [ ! -x $V/bin/sglang ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "!! python3 < 3.11; DSpine needs 3.11+"; exit 1; }
  python3 -m venv $V
  rm -rf /root/dspine && git clone -q https://github.com/Tencent/DSpine.git /root/dspine
  git -C /root/dspine checkout -q "$DSPINE_COMMIT"
  $V/bin/pip -q install -U pip "huggingface_hub[hf_xet]"
  $V/bin/pip -q install -e /root/dspine
fi
[ "$(git -C /root/dspine rev-parse HEAD)" = "$DSPINE_COMMIT" ] || { echo "!! /root/dspine is not at $DSPINE_COMMIT"; exit 1; }

# 2. weights: the target (shared with vLLM when fp8) and the draft
if [ "$MODEL" = bf16 ]; then MP=$MODEL_BF16_DIR; REPO=$MODEL_BF16_REPO; else MP=$MODEL_DIR; REPO=$MODEL_REPO; fi
[ -f $MP/config.json ] || HF_HOME=/root/hf-home $V/bin/hf download $REPO --local-dir $MP >/dev/null
[ -f "$MODEL_DRAFT_DIR/config.json" ] || HF_HOME=/root/hf-home $V/bin/hf download "$MODEL_DRAFT_REPO" --local-dir "$MODEL_DRAFT_DIR" >/dev/null

# 3. thinking default through a copy of the chat template (the kit's, used by every earlier session)
T=/root/sgl-chat-template.jinja
if [ "${LAB_VLLM_THINKING:-}" = off ]; then HEAD='{%- if enable_thinking is undefined %}{%- set enable_thinking = false %}{%- endif %}'
else HEAD="{%- if reasoning_effort is undefined %}{%- set reasoning_effort = '${LAB_VLLM_EFFORT:-low}' %}{%- endif %}"; fi
{ echo "$HEAD"; cat "/root/kit/$MODEL_TEMPLATE"; } > $T

pkill -f "llama-serve[r]" || true; pkill -f "vllm serv[e]" || true; pkill -f "sglang serv[e]" || true; sleep 3
# S17: SGLang's DeepGEMM JIT asserts "NVCC version must be at least 12.9"; the runpod image ships 12.8. The image's
# NVIDIA apt source has 12.9; install the compiler and headers beside 12.8 and point SGLang at it.
# S17 try 2: FlashInfer's sampling JIT then wanted curand.h; cuda-libraries-dev-12-9 brings every library header.
if [ ! -f /usr/local/cuda-12.9/include/curand.h ]; then
  apt-get install -y -qq --no-install-recommends cuda-nvcc-12-9 cuda-libraries-dev-12-9 cuda-cccl-12-9 >/dev/null
fi
CU=/usr/local/cuda-12.9
export PATH=$V/bin:$CU/bin:$PATH CUDA_HOME=$CU CUDA_PATH=$CU
command -v ninja >/dev/null || apt-get install -y -qq --no-install-recommends ninja-build build-essential >/dev/null

ARGS=(--model-path $MP --served-model-name "${MODEL_SERVED_AS[@]}" --host 127.0.0.1 --port 9931
      --context-length "$C" --max-running-requests "$N" --mem-fraction-static "${LAB_SGL_MEM:-0.85}"
      --attention-backend triton --linear-attn-backend triton
      --mamba-ssm-dtype float32 --sampling-backend flashinfer
      --chat-template $T "${MODEL_PARSER_ARGS[@]}")
[ "$MODEL" = bf16 ] && ARGS+=(--dtype bfloat16)
SPEC_ARGS=(--speculative-algorithm DSPINE --speculative-draft-model-path "$MODEL_DRAFT_DIR" --speculative-num-draft-tokens 16
           --enable-linear-replayssm-spec --mamba-radix-cache-strategy extra_buffer --max-mamba-cache-size 64
           --cuda-graph-max-bs-decode "$N" --min-free-slots-delay 1)

start() {   # start "$@" extra args; 0 = healthy, 1 = exited or never came up
  echo "sglang serve ${ARGS[*]} $*" | tee /root/sglang.args
  echo "dspine $DSPINE_COMMIT; $($V/bin/pip show sglang 2>/dev/null | grep ^Version); nvcc $($CU/bin/nvcc --version | grep -o "release [0-9.]*"); spec=$SPEC model=$MODEL template_head=$HEAD" | tee -a /root/sglang.args
  setsid nohup $V/bin/sglang serve "${ARGS[@]}" "$@" > /root/sglang.log 2>&1 < /dev/null &
  for i in $(seq 1 1500); do
    curl -sf http://127.0.0.1:9931/health >/dev/null && { echo "sglang up after ${i}s"; nvidia-smi --query-gpu=memory.used --format=csv,noheader; grep -iE "max_total_num_tokens|KV Cache is allocated|mamba" /root/sglang.log | tail -3; return 0; }
    pgrep -f "sglang serv[e]" >/dev/null || { echo "sglang exited during start"; grep -E "Error|error|Assertion" /root/sglang.log | tail -5; return 1; }
    sleep 1
  done
  echo "sglang did not come up"; tail -40 /root/sglang.log; return 1
}

if [ "$SPEC" = none ]; then start; exit $?; fi
for be in ${LAB_SGL_DRAFT_ATTN:-fa4 triton}; do
  start "${SPEC_ARGS[@]}" --speculative-draft-attention-backend "$be" && { echo "draft attention $be" | tee -a /root/sglang.args; exit 0; }
  cp /root/sglang.log "/root/sglang-draft-$be-failed.log"; pkill -f "sglang serv[e]" || true; sleep 5
  echo "draft attention $be refused" | tee -a /root/sglang.args
done
echo "!! no draft attention backend came up"; exit 1
