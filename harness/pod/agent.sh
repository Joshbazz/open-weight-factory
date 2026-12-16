#!/usr/bin/env bash
# agent.sh RUN_DIR: one headless Claude Code session as the builder user, served by the model on this pod.
# The flags are the factory's own (image/bin/agent at the base commit) minus --effort, which is a Claude setting.
set -uo pipefail
R=$1; B=/home/builder
BASE=$(python3 -c "import json;print(json.load(open('$R/meta.json'))['base'])")
T=$(python3 -c "import json;print(json.load(open('$R/meta.json'))['timeout_s'])")
export PATH=$B/tools:$B/.local/bin:/usr/local/bin:/usr/bin:/bin HOME=$B
export LAB_WORK=$R/work LAB_DEPS=$B/deps LAB_PROFILES=$B/tools/profiles.json
export ANTHROPIC_BASE_URL=http://127.0.0.1:9931 ANTHROPIC_AUTH_TOKEN=lab-local ANTHROPIC_API_KEY=
export ANTHROPIC_MODEL=qwen3.8-27b ANTHROPIC_DEFAULT_SONNET_MODEL=qwen3.8-27b ANTHROPIC_DEFAULT_OPUS_MODEL=qwen3.8-27b
export ANTHROPIC_DEFAULT_HAIKU_MODEL=qwen3.8-27b ANTHROPIC_SMALL_FAST_MODEL=qwen3.8-27b ENABLE_TOOL_SEARCH=false
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 DISABLE_ERROR_REPORTING=1
export DISABLE_AUTOUPDATER=1 USE_BUILTIN_RIPGREP=0 PYTHONDONTWRITEBYTECODE=1
# The model's real window. Claude Code assumes 200,000 tokens for a model it does not know and so never compacts
# before llama-server's 131,072 per slot (session 1, ledger S1). With this it compacts and keeps working (Josh,
# 11-13). 100,000 leaves room for one turn of tool results on top of the point where compaction starts.
[ -f /home/builder/tools/lab.env ] && . /home/builder/tools/lab.env   # written by session-up.sh from the slot size
export CLAUDE_CODE_AUTO_COMPACT_WINDOW=${LAB_COMPACT_WINDOW:-100000}
# Thinking is set on the server (serve.sh). When it is off, this also stops Claude Code asking for a thinking
# budget. Checked each session by think-check.sh.
[ "${LAB_THINKING:-off}" = off ] && export MAX_THINKING_TOKENS=0   # LAB_THINKING comes from lab.env; low keeps Claude Code's default
cd "$R/work" || exit 1
START=$(date +%s.%N)
# Profile "qwen" (decision 15): Qwen's own short system prompt in place of Claude Code's, the seven tools it can
# use here (Grep and Glob among them), no skills or slash commands. Profile "factory": the factory's flags.
PROFILE=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('profile') or 'factory')")
EXTRA=()
if [ "$PROFILE" = qwen ]; then
  EXTRA=(--system-prompt-file "$B/tools/qwen-system.md" --disable-slash-commands
         --tools $(python3 -c "import json;print(' '.join(json.load(open('$R/meta.json'))['tools']))"))
fi
timeout "$T" claude -p "$(cat "$R/prompt.md")" --model qwen3.8-27b --permission-mode dontAsk \
  --settings "$R/settings.json" --strict-mcp-config --output-format stream-json --verbose "${EXTRA[@]}" \
  < /dev/null > "$R/out/builder.jsonl" 2> "$R/out/builder.stderr"
RC=$?
END=$(date +%s.%N)
. "$(dirname "$0")/repos.sh"
collect_change "$R/meta.json" "$R/work" "$R/out"      # 12-01: every repo; also writes delta.diff
claude --version > "$R/out/claude-version.txt" 2>&1
python3 - "$R" "$RC" "$START" "$END" <<'PY'
import json, sys
r, rc, s, e = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
json.dump({"rc": rc, "timed_out": rc == 124, "start": s, "end": e, "s": round(e - s, 1)}, open(f"{r}/out/done.json", "w"))
PY
