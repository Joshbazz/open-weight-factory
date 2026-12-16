#!/usr/bin/env bash
# install-vllm.sh: vLLM as this session's model needs it, and the model's weights. Started in the background by
# session-up.sh right after the system packages, and by serve-vllm.sh itself when either is missing. Safe to run again.
# Everything it says goes to /root/vllm-install.log, which ends "PREFETCH DONE" whatever happened: the server's start
# is what finds a failed install. Which build and which weights are the model's facts (model.sh):
#   MODEL_INSTALL=lock      the release in the kit's lock file ($LAB_VLLM_LOCK, else the model's), with uv; plain pip
#                           of MODEL_PIP when uv fails (12-01: plain pip took about 4.5 minutes of S46's setup)
#   MODEL_INSTALL=nightly   the newest wheel on vLLM's nightly index, by its exact version (S33: --pre alone installs
#                           the release). The index keeps one wheel, so it cannot be pinned; the pod's record of its
#                           versions says which one a session got.
set -uo pipefail
. "$(dirname "$0")/model.sh"
LOG=/root/vllm-install.log
V=$MODEL_VENV
INDEXES=(); for index in ${MODEL_INDEXES[@]+"${MODEL_INDEXES[@]}"}; do INDEXES+=(--extra-index-url "$index"); done
weights() { [ -f "$MODEL_DIR/config.json" ] || HF_HOME=/root/hf-home "$V/bin/hf" download "$MODEL_REPO" --local-dir "$MODEL_DIR" >> $LOG 2>&1; }
case "$MODEL_INSTALL" in
lock)
  LOCK=${LAB_VLLM_LOCK:-$MODEL_LOCK}
  python3 -m venv "$V" && { { "$V/bin/pip" -q install uv && "$V/bin/uv" pip install -q --python "$V/bin/python" -r "$KIT/$LOCK" "${INDEXES[@]}" --index-strategy unsafe-best-match && echo "INSTALLED BY uv FROM $LOCK"; } > $LOG 2>&1 \
    || "$V/bin/pip" -q install -U "$MODEL_PIP" "huggingface_hub[hf_xet]" >> $LOG 2>&1; }
  weights ;;
nightly)
  W=$(curl -sL https://wheels.vllm.ai/nightly/vllm/ | grep -o ">vllm-[^\"<]*x86_64.whl" | sed "s/^>vllm-//; s/-cp.*//" | sort -u | tail -1)
  [ -x "$V/bin/uv" ] || { python3 -m venv "$V" && "$V/bin/pip" -q install -U uv "huggingface_hub[hf_xet]"; }
  weights
  "$V/bin/vllm" --version 2>/dev/null | grep -q dev || "$V/bin/uv" pip install --python "$V/bin/python" -U "vllm==$W" --pre "${INDEXES[@]}" --index-strategy unsafe-best-match >> $LOG 2>&1 ;;
*) echo "install-vllm.sh: MODEL_INSTALL=$MODEL_INSTALL is not a way this script installs vLLM (lock, nightly)" >> $LOG ;;
esac
# What the model needs beside the engine (Qwen4's tokenizer: tiktoken).
if [ -n "${MODEL_ALSO_INSTALL[*]-}" ]; then "$V/bin/pip" -q install "${MODEL_ALSO_INSTALL[@]}" >> $LOG 2>&1; fi
echo "PREFETCH DONE $(date -u +%FT%TZ)" >> $LOG
