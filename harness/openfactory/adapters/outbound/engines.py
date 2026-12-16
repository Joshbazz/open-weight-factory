"""The inference engines the pod can serve a model with, and what the harness needs to know about each.

An engine is whatever answers the agent program's requests: vLLM today, SGLang and llama.cpp before it. The
application does not name one. It is handed an `EngineOnPod` and reads from it where that engine's files are.

What every engine must do on the pod, whichever it is (this is the contract a new one has to meet):

    serve on 127.0.0.1:9931, to the pod itself and no one else
    speak the OpenAI chat-completions API at /v1/chat/completions
    answer GET /health with 200 once it can take requests
    answer to the model name in the packets ("qwen3.8-27b"), whichever model it serves
    write the command line it started with to its args file, and its output to its log

To add an engine:
    1. pod/serve-<name>.sh, meeting the contract above, and its name in pod_kit.SCRIPTS so the kit carries it
    2. an entry in ENGINES below
    3. a harness version file whose pod_env sets LAB_SERVER=<name>

An engine's scripts name no model. What they need to know about the session's model (its weights, the build of the
engine it needs, parsers, template, drafting) they read as MODEL_<FACT> from the file the laptop sends, through
pod/model.sh; each model's file in harness/models/ has a block of facts per engine (models_folder.py). So a new
engine also needs: a block under "serving" in each model it is to serve, and, if it installs in the background, a
pod/install-<name>.sh.

Nothing else changes: pod/session-up.sh starts whatever serve-<LAB_SERVER>.sh the kit has, pod/sampler.sh keeps
every metric the engine names its own, and pod/podstat.py is told which log to read (since 2026-11-27, harness
versions v2 on; not yet run on a pod). podstat.py reads throughput in vLLM's words and in llama.cpp's; an engine
whose words it does not know (SGLang: no log of a working server was kept) gives empty "server" figures.
llama.cpp is the one engine session-up.sh still builds and starts itself, as the default when a version names
none.
"""
from __future__ import annotations

from ...domain.records import EngineOnPod

VLLM = EngineOnPod(
    name="vllm",
    args_file="/root/vllm.args",
    log="/root/vllm.log",
    install_log="/root/vllm-install.log",
    versions=("/root/vllm/bin/pip freeze 2>/dev/null "
              "| grep -i -E '^(vllm|torch|transformers|flashinfer|xformers|numpy|tokenizers)='"),
    # torch.compile's cache (vLLM's docs: copy ~/.cache/vllm/torch_compile_cache to skip compiling) and Triton's.
    # S46: 58 s compiling, ~24 MB of artifacts. A start that compiled logs "Compiling a graph for compile range".
    cache_dirs=("root/.cache/vllm", "root/.triton"),
    compiled_afresh='grep -q "Compiling a graph" /root/vllm.log')

SGLANG = EngineOnPod(
    name="sglang",
    args_file="/root/sglang.args",
    log="/root/sglang.log",
    install_log="",                         # it installs inside its own start script
    versions="/root/sgl/bin/pip freeze 2>/dev/null | grep -i -E '^(sglang|torch|transformers|numpy|tokenizers)='")

LLAMA_CPP = EngineOnPod(
    name="llama",
    args_file="/root/llama-server.args",
    log="/root/llama-server.log",
    install_log="/root/llama-build.log",
    versions="cat $(cat /root/llama.path 2>/dev/null)/COMMIT 2>/dev/null")

ENGINES = {engine.name: engine for engine in (VLLM, SGLANG, LLAMA_CPP)}


def engine_named(name: str) -> EngineOnPod:
    if name not in ENGINES:
        raise ValueError(f"no inference engine called {name!r}: this harness knows {', '.join(sorted(ENGINES))}")
    return ENGINES[name]


def engine_of(version: dict) -> EngineOnPod:
    """The engine a harness version runs on: its pod_env's LAB_SERVER. The pod's setup defaults to llama.cpp."""
    return engine_named(version.get("pod_env", {}).get("LAB_SERVER", "llama"))
