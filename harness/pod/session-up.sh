#!/usr/bin/env bash
# session-up.sh: everything a GPU session needs, in one script, so no session is set up by hand.
# Run as root on the pod after `lab.py send-kit TICKET` has filled /root/kit. Safe to run again.
# Prints one line per step and a final JSON line of versions; its whole output goes in the session log.
set -euo pipefail
asb() { runuser -u builder -- env HOME=/home/builder USER=builder LOGNAME=builder "$@"; }   # runuser keeps root's HOME otherwise
exec > >(tee -a /root/session-up.log) 2>&1
KIT=/root/kit; B=/home/builder
# The model: its facts for this session's engine, MODEL_*, from the file the laptop wrote beside the kit. This script
# names no model (12-04); LAB_SIM's stand-in pod serves none and needs no file.
if [ -f "$KIT/model.env" ] || [ -z "${LAB_SIM:-}" ]; then . "$KIT/model.sh"; echo "== model: $MODEL_NAME on $MODEL_ENGINE"; fi
CC=2.1.312                                   # the factory builder's Claude Code at the base commit
BASE=$(python3 -c "import json;print(json.load(open('$KIT/kit.json'))['base'])")
REPO=$(python3 -c "import json;print(json.load(open('$KIT/kit.json'))['repo'])")     # the repo this kit's ticket is built in
echo "== $(date -u +%FT%TZ) start; base $BASE; $(nproc) cpus; $(free -g | awk '/Mem/{print $2}') GB"

# 1. system packages (apt is wiped on every stop)
export DEBIAN_FRONTEND=noninteractive
# LAB_SERVER_EARLY=1 (v7): the engine starts in the background below, while the steps after it still use apt; its
# own ninja install would wait on their lock, so it comes here.
EARLY_APT=""; [ "${LAB_SERVER_EARLY:-0}" = 1 ] && [ "${LAB_SERVER:-llama}" != llama ] && EARLY_APT="ninja-build build-essential"
apt-get update -qq && apt-get install -y -qq --no-install-recommends git ripgrep curl ca-certificates iptables util-linux $EARLY_APT >/dev/null
echo "== packages ok"

# An engine other than llama.cpp installs itself and downloads the model in the background from here, with the kit's
# install-<engine>.sh (decision 20: vLLM and the model's FP8 file in place of llama-server and a GGUF); the server
# starts at the end of this script, or as soon as the install is done (LAB_SERVER_EARLY). Which build and which
# weights are the model's facts. Skipped where an earlier setup of this pod already started one.
ENGINE=${LAB_SERVER:-llama}
if [ "$ENGINE" != llama ] && [ -f "$KIT/install-$ENGINE.sh" ] && [ ! -f "/root/$ENGINE-install.log" ]; then
  touch "/root/$ENGINE-install.log"
  (setsid nohup bash "$KIT/install-$ENGINE.sh" > /dev/null 2>&1 < /dev/null &)
fi
# LAB_SERVER_EARLY=1 (v7): start the engine as soon as its install and download are done, not after the agent program,
# CI and dsh. S47's start began 3 min 17 s into setup and took 108 s after it; the steps it waited behind need no GPU.
# Its output goes to /root/<engine>-start.out and its exit code to /root/<engine>-start.rc; the engine step reads both.
if [ "${LAB_SERVER_EARLY:-0}" = 1 ] && [ "$ENGINE" != llama ] && [ -f "$KIT/serve-$ENGINE.sh" ]; then
  rm -f "/root/$ENGINE-start.rc" "/root/$ENGINE-start.out"
  (setsid nohup bash -c 'E=$1; K=$2
    if [ -f "/root/$E-install.log" ]; then
      for i in $(seq 1 240); do grep -q "PREFETCH DONE" "/root/$E-install.log" 2>/dev/null && break; sleep 5; done
    fi
    echo "started $(date -u +%FT%TZ)" > "/root/$E-start.out"
    bash "$K/serve-$E.sh" "${LAB_SLOTS:-4}" "${LAB_CTX:-262144}" >> "/root/$E-start.out" 2>&1; rc=$?
    echo "ended $(date -u +%FT%TZ)" >> "/root/$E-start.out"; echo $rc > "/root/$E-start.rc"' _ "$ENGINE" "$KIT" > /dev/null 2>&1 < /dev/null &)
  echo "== $ENGINE: starting in the background, once its install is done"
fi
if [ -z "${LAB_SIM:-}" ] && [ "${LAB_SERVER:-llama}" = llama ]; then   # LAB_SIM=1: the laptop's stand-in pod has no GPU, model or server
# 2. the model, on container disk (the volume reads at ~12 MB/s on a fresh host)
mkdir -p /root/model
F=$MODEL_FILE; SHA=$MODEL_SHA256; DRAFT=$(basename "$MODEL_DRAFT_FILE")
if ! echo "$SHA  /root/model/$F" | sha256sum -c - >/dev/null 2>&1; then
  [ -x /root/hfv/bin/hf ] || { python3 -m venv /root/hfv && /root/hfv/bin/pip -q install -U "huggingface_hub[hf_xet]"; }
  HF_HOME=/root/hf-home /root/hfv/bin/hf download "$MODEL_REPO" "$F" --local-dir /root/model >/dev/null
fi
echo "$SHA  /root/model/$F" | sha256sum -c -
echo "== model ok"
if [ "${LAB_MTP:-0}" = 1 ] && [ -n "$MODEL_DRAFT_FILE" ] && [ ! -f "/root/model/$DRAFT" ]; then
  HF_HOME=/root/hf-home /root/hfv/bin/hf download "$MODEL_REPO" "$MODEL_DRAFT_FILE" --local-dir /root/model >/dev/null \
    && mv "/root/model/$MODEL_DRAFT_FILE" /root/model/ && sha256sum "/root/model/$DRAFT"
fi

# 3. the server. Three sources, in this order, so the pod need not be in the volume's data center (US-KS-2):
#    the volume's build; a copy of an earlier build sent in the kit; a fresh build of the same commit with
#    the same flags as 002's pod/prep.sh.
LLAMA_COMMIT=5676dfbe01e7ebe0387913680eee0ed39bf4a363
cp "$KIT/$MODEL_TEMPLATE" /root/chat-template.jinja      # the model's template as llama-server is given it
if [ -x /workspace/bin/llama.cpp/llama-server ]; then LL=/workspace/bin/llama.cpp; echo "== llama-server: the volume's build"
elif [ -f "$KIT/llama-server" ]; then mkdir -p /root/llama-bin && install -m 0755 "$KIT/llama-server" /root/llama-bin/ && cp "$KIT/llama-server.COMMIT" /root/llama-bin/COMMIT; LL=/root/llama-bin; echo "== llama-server: the kit's copy"
else
  echo "== llama-server: building $LLAMA_COMMIT ($(date -u +%T))"
  apt-get install -y -qq --no-install-recommends cmake build-essential >/dev/null
  export PATH=/usr/local/cuda/bin:$PATH CUDACXX=/usr/local/cuda/bin/nvcc   # a detached shell has no CUDA on PATH
  rm -rf /root/llama.cpp && mkdir /root/llama.cpp && cd /root/llama.cpp && git init -q && git remote add origin https://github.com/ggml-org/llama.cpp
  git fetch -q --depth 1 origin $LLAMA_COMMIT && git checkout -q FETCH_HEAD
  cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=80 -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF -DCMAKE_BUILD_TYPE=Release >/root/llama-build.log 2>&1
  cmake --build build -j 32 --target llama-server >>/root/llama-build.log 2>&1 || { tail -20 /root/llama-build.log; exit 1; }
  mkdir -p /root/llama-bin && cp build/bin/llama-server /root/llama-bin/ && git rev-parse HEAD > /root/llama-bin/COMMIT
  LL=/root/llama-bin; cd /root; echo "== llama-server: built ($(date -u +%T))"
fi
[ "$(cat $LL/COMMIT)" = "$LLAMA_COMMIT" ] || { echo "!! llama.cpp commit is $(cat $LL/COMMIT), not $LLAMA_COMMIT"; exit 1; }
echo $LL > /root/llama.path
sha256sum /root/chat-template.jinja $LL/llama-server
cat $LL/COMMIT
bash "$KIT/serve.sh" "/root/model/$F" "${LAB_SLOTS:-3}" "${LAB_CTX:-131072}" "${LAB_THINKING:-off}"
# Claude Code caps the window it will use for a model it does not know at 200,000 tokens, so a 262,144 slot gets
# 200,000; a 131,072 slot gets 100,000 (decision 11). agent.sh reads this file.
mkdir -p /root/lab-env && echo "LAB_COMPACT_WINDOW=$([ "${LAB_CTX:-131072}" -ge 262144 ] && echo 200000 || echo 100000)" > /root/lab-env/lab.env
echo "LAB_THINKING=${LAB_THINKING:-off}" >> /root/lab-env/lab.env

fi

# 4. the builder user (uid 64010, the factory's loop uid), its tools, the repo, Claude Code
id builder >/dev/null 2>&1 || useradd -m -u 64010 -s /bin/bash builder
install -d -o builder -g builder $B/tools $B/runs $B/src $B/deps
cd $B                                        # builder commands must not start in /root, which builder cannot read
install -o builder -g builder -m 0755 "$KIT/tools/run-tests" "$KIT/tools/remove-file" "$KIT/agent.sh" $B/tools/
install -o root -g root -m 0644 "$KIT/repos.sh" $B/tools/repos.sh      # 12-01: the run's repos, for the agent scripts
install -o builder -g builder -m 0644 "$KIT/tools/profiles.json" $B/tools/
install -o root -g root -m 0644 "$KIT/tools/qwen-system.md" $B/tools/qwen-system.md
install -o root -g root -m 0755 "$KIT/tools/loop-guard.py" $B/tools/loop-guard.py     # root-owned: the builder cannot edit its guard
[ -f "$KIT/tools/repeat-guard.py" ] && install -o root -g root -m 0755 "$KIT/tools/repeat-guard.py" $B/tools/repeat-guard.py   # S24 prep: the repeat-loop check agent-dsh.sh's watcher runs
install -d -o root -g root -m 0755 $B/tools/pyplug                                 # whole-suite refusal (lab_narrow.py): root-owned too
install -o root -g root -m 0644 "$KIT/tools/pyplug/lab_narrow.py" $B/tools/pyplug/lab_narrow.py
[ -f /root/lab-env/lab.env ] && install -o root -g root -m 0644 /root/lab-env/lab.env $B/tools/lab.env
install -D -o root -g root -m 0755 "$KIT/jail.py" /usr/local/lib/lab/jail.py     # root-owned: the builder cannot edit its own fence
if [ ! -d $B/src/$REPO.git ]; then tar -xzf "$KIT/$REPO.git.tgz" -C $B/src && chown -R builder:builder $B/src; fi
asb git -C $B/src/$REPO.git rev-parse base
echo "$REPO" > $B/tools/repo-name && chmod 0644 $B/tools/repo-name       # the one repo of a one-repo run, for repos.sh
if [ -n "${LAB_SIM:-}" ]; then install -d -o builder -g builder $B/.local $B/.local/bin && install -o builder -g builder -m 0755 /root/claude-stub $B/.local/bin/claude; fi
if ! asb bash -lc "$B/.local/bin/claude --version" 2>/dev/null | grep -q "$CC"; then
  asb bash -lc "curl -fsSL https://claude.ai/install.sh | bash -s $CC" >/dev/null
fi
echo "== claude code: $(asb bash -lc "$B/.local/bin/claude --version")"

# 5. Python 3.13 and one venv per suite, as the factory's prep-deps makes them (real pip, the profile's arguments)
if [ ! -x $B/.local/bin/uv ]; then asb bash -lc "curl -LsSf https://astral.sh/uv/install.sh | sh" 2>&1 | tail -2; fi
asb bash -lc "$B/.local/bin/uv python install 3.13 2>&1 | tail -1; $B/.local/bin/uv python find 3.13"
if [ ! -d $B/src/base ]; then asb git clone -q $B/src/$REPO.git $B/src/base && asb git -C $B/src/base checkout -q --detach "$BASE"; fi
asb python3 - "$B" "$REPO" <<'PY'
import json, os, subprocess, sys
b, repo = sys.argv[1], sys.argv[2]
prof = json.load(open(f"{b}/tools/profiles.json"))[repo]["suites"]
py = subprocess.check_output([f"{b}/.local/bin/uv", "python", "find", "3.13"], text=True).strip()
for s in prof:
    venv, cwd = f"{b}/deps/{repo}/{s['name']}", f"{b}/src/base/{s['cwd']}"
    if not os.path.isdir(cwd):
        print(f"== deps {s['name']}: skipped, no {s['cwd']} at this base"); continue
    if not os.path.exists(f"{venv}/bin/python"):
        subprocess.check_call([py, "-m", "venv", venv])
        subprocess.check_call([f"{venv}/bin/pip", "install", "-q", "--disable-pip-version-check"] + s["install"], cwd=cwd)
    fr = subprocess.check_output([f"{venv}/bin/pip", "freeze"], text=True)
    open(f"{b}/deps/{s['name']}.freeze.txt", "w").write(fr)
    print(f"== deps {s['name']}: {len(fr.splitlines())} packages, {subprocess.check_output([venv + '/bin/python', '-V'], text=True).strip()}")
PY
# The builder, its tools, the repo and the suites' venvs are in place: the laptop may add bases and run its
# suite-on-pod checks now, while the model server is still installing and starting (12-01; S46 ran them after).
echo "== suites ready"

# 5a. the repo's pull-request CI on this pod's CPU, without Docker (LAB_CI_POD=1): Postgres 16, Python 3.9, warm venvs
if [ "${LAB_CI_POD:-}" = 1 ]; then KIT=$KIT bash "$KIT/ci-up.sh"; fi

# 5b. the DeepSeek Harness (LAB_HARNESS=dsh; decision 17): Node and the pinned package in the builder's home, and
#     a provider entry pointing at this pod's llama-server. Installed before the fence, as everything else is.
if [ "${LAB_HARNESS:-claude}" = dsh ]; then
  NODE_V=v22.23.5; DSH_V=${LAB_DSH_VERSION:-0.2.2-rc.1}
  install -o root -g root -m 0755 "$KIT/agent-dsh.sh" $B/tools/agent-dsh.sh
  if [ ! -x $B/node/bin/node ]; then
    asb bash -c "mkdir -p $B/node && curl -fsSL https://nodejs.org/dist/$NODE_V/node-$NODE_V-linux-x64.tar.gz | tar -xz -C $B/node --strip-components=1"
  fi
  if [ ! -x $B/dsh/node_modules/.bin/dsh ]; then
    asb bash -c "mkdir -p $B/dsh && cd $B/dsh && PATH=$B/node/bin:\$PATH npm init -y >/dev/null && PATH=$B/node/bin:\$PATH npm i --no-audit --no-fund @deepseek-ai/dsh@$DSH_V 2>&1 | tail -2"
  fi
  asb mkdir -p $B/.dsh
  mkdir -p /root/lab-env
  cat > /root/lab-env/dsh.patch.yml <<YML
# written by session-up.sh: the pod's own model as the only provider, and the default for a new session
- id: llm-pi-ai
  config:
    providers:
      lab:
        displayName: Lab llama-server
        apiKeyEnv: LAB_API_KEY
        api: openai-completions
        baseURL: http://127.0.0.1:9931/v1
        models:
          - id: ${MODEL_SERVED_AS[0]:-builder}
            name: ${MODEL_DISPLAY:-builder}
            contextWindow: ${LAB_DSH_CTX:-${LAB_CTX:-131072}}
            maxTokens: ${LAB_DSH_MAX_OUT:-32000}
- id: agent-default-model
  config:
    provider: lab
    model: ${MODEL_SERVED_AS[0]:-builder}
YML
  install -o builder -g builder -m 0644 /root/lab-env/dsh.patch.yml $B/.dsh/cordis.patch.yml
  echo "== dsh: $(asb env PATH=$B/node/bin:$B/dsh/node_modules/.bin:/usr/bin:/bin DSH_HOME=$B/.dsh dsh --version 2>&1 | tail -1), node $($B/node/bin/node --version)"
fi

# 5c. any other agent program (LAB_HARNESS=<name>): its run script from the kit, root-owned as dsh's is, and its own
#     setup when the kit has one. run-packet.sh starts tools/agent-<name>.sh for a packet that names it.
AGENT_NAME=${LAB_HARNESS:-claude}
if [ "$AGENT_NAME" != dsh ] && [ -f "$KIT/agent-$AGENT_NAME.sh" ]; then
  install -o root -g root -m 0755 "$KIT/agent-$AGENT_NAME.sh" "$B/tools/agent-$AGENT_NAME.sh"
  if [ -f "$KIT/install-agent-$AGENT_NAME.sh" ]; then bash "$KIT/install-agent-$AGENT_NAME.sh" || { echo "!! $AGENT_NAME did not install"; exit 1; }; fi
  echo "== agent program: $AGENT_NAME"
fi

# The inference engine, when it is not llama.cpp (which the steps above build and start): the kit's serve-<engine>.sh.
# A new engine is one more serve-<name>.sh in the kit, started the same way; nothing here names it.
# What that script must do: serve the OpenAI chat API on 127.0.0.1:9931 under the model name the packets use, return
# once GET /health answers, write its command line to /root/<name>.args and its output to /root/<name>.log. An
# install that was started in the background earlier leaves /root/<name>-install.log and ends it "PREFETCH DONE".
SERVER=${LAB_SERVER:-llama}
if [ "$SERVER" != llama ]; then
  [ -f "$KIT/serve-$SERVER.sh" ] || { echo "!! no serve-$SERVER.sh in the kit: LAB_SERVER=$SERVER names an engine this kit does not have"; exit 1; }
  if [ "${LAB_SERVER_EARLY:-0}" = 1 ]; then
    # Started in the background after step 1: wait for its exit code (its install, 20 min at most, then its own
    # start, which polls /health for 20 min at most), then show what it said.
    for i in $(seq 1 540); do [ -f "/root/$SERVER-start.rc" ] && break; sleep 5; done
    cat "/root/$SERVER-start.out" 2>/dev/null
    [ "$(cat "/root/$SERVER-start.rc" 2>/dev/null)" = 0 ] || { echo "!! $SERVER did not start"; exit 1; }
  else
    if [ -f "/root/$SERVER-install.log" ]; then
      for i in $(seq 1 240); do grep -q "PREFETCH DONE" "/root/$SERVER-install.log" 2>/dev/null && break; sleep 5; done
    fi
    bash "$KIT/serve-$SERVER.sh" "${LAB_SLOTS:-4}" "${LAB_CTX:-262144}" || { echo "!! $SERVER did not start"; exit 1; }
  fi
  echo "== $SERVER: $(tail -1 "/root/$SERVER.args"), $(du -sh "${MODEL_DIR:-/root/model}" 2>/dev/null | cut -f1 | tr "\n" " ") model"
fi

# 6. nothing of Anthropic's on this box
if env | grep -qi '^ANTHROPIC\|CLAUDE_CODE_OAUTH'; then echo "!! an Anthropic variable is set in root's environment"; exit 1; fi
if ls $B/.claude/.credentials.json /root/.claude/.credentials.json 2>/dev/null; then echo "!! a Claude credential file exists"; exit 1; fi
echo "== no Anthropic credential on the pod"

python3 - <<PY
import json, subprocess
o = lambda c: subprocess.run(c, shell=True, text=True, capture_output=True).stdout.strip()
print("VERSIONS " + json.dumps({"claude_code": o("runuser -u builder -- env HOME=$B $B/.local/bin/claude --version"),
    "python_tests": o("for p in $B/deps/$REPO/*/bin/python; do \$p -V; done | sort -u"), "git": o("git --version"), "rg": o("rg --version | head -1"),
    "server": "${LAB_SERVER:-llama}", "server_args": o("cat /root/${LAB_SERVER:-llama}.args /root/llama-server.args 2>/dev/null | head -1"), "llama_commit": o("cat $(cat /root/llama.path 2>/dev/null)/COMMIT 2>/dev/null"),
    "gpu": o("nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader"), "cpus": o("nproc"),
    "base": "$BASE", "kernel": o("uname -r")}))
PY
# the laptop-gone watchdog (off unless LAB_WATCHDOG_S is set: whether a pod may stop itself with its own key is
# proven at the end of a session, not assumed)
if [ -n "${LAB_WATCHDOG_S:-}" ]; then
  pgrep -f "^bash /root/kit/watchdog" >/dev/null || setsid nohup bash /root/kit/watchdog.sh "$LAB_WATCHDOG_S" > /dev/null 2>&1 < /dev/null &
  echo "== watchdog: stops the pod after $LAB_WATCHDOG_S s without a heartbeat"
fi
echo "== $(date -u +%FT%TZ) SESSION UP"
