"""The open-weight models the pod can serve: harness/models/<name>.json, one file per model.

A model is everything that is true of one set of weights and of nothing else: where it is downloaded from, which
build of each engine it needs, its parsers, its chat template, how it drafts tokens, which reasoning efforts it
takes. Until 2026-12-04 those facts were written into the pod's scripts, one `if` per model. Now the scripts name no
model: the laptop sends the model's facts for the session's engine as one file, /root/kit/model.env, and
pod/session-up.sh, pod/install-<engine>.sh and pod/serve-<engine>.sh read it.

To add a model:
    1. models/<name>.json: its name, its efforts, and under "serving" one block per engine that can serve it, with
       every fact that engine's scripts read (tests/adapters/test_models_folder.py lists them from the scripts and
       fails for a file that leaves one out)
    2. a harness version file, <name>.v1.json, whose pod_env sets LAB_MODEL=<name>

Nothing else changes. A chat template of the lab's own, or a lock file for the engine build, is one more file in
pod/ named in pod_kit.SCRIPTS, and only when the model needs one.

A model file is never edited after a run has used it, as a harness version is not: a change to how a model is served
is a new harness version, and if the model's own facts change, a new model file.
"""
from __future__ import annotations

import json
import shlex
from pathlib import Path

from ...domain.records import SERVED_AS, ModelOnPod

MODELS = Path(__file__).resolve().parents[3] / "models"
DEFAULT = SERVED_AS                 # a version that names no model is one from before there was a second


def every_model(folder: Path = MODELS) -> dict[str, ModelOnPod]:
    return {file.stem: load(file) for file in sorted(Path(folder).glob("*.json"))}


def load(file: Path) -> ModelOnPod:
    raw = json.loads(Path(file).read_text())
    return ModelOnPod(name=raw["name"], display=raw["display"], efforts=tuple(raw["efforts"]),
                      claude_effort=raw["claude_effort"], serving=raw["serving"], aka=tuple(raw.get("aka", ())))


def model_named(name: str, folder: Path = MODELS) -> ModelOnPod:
    known = every_model(folder)
    for model in known.values():
        if name == model.name or name in model.aka:
            return model
    raise ValueError(f"no model called {name!r}: this harness knows {', '.join(sorted(known))}")


def model_of(version: dict, folder: Path = MODELS) -> ModelOnPod:
    """The model a harness version builds with: its pod_env's LAB_MODEL."""
    return model_named(version.get("pod_env", {}).get("LAB_MODEL", DEFAULT), folder)


def pod_file(model: ModelOnPod, engine_name: str, pod_env: dict) -> str:
    """The model's facts for one engine as the pod's scripts read them: a file of shell assignments, MODEL_<FACT>,
    a list as an array. `{tokens}` in a fact is how many tokens to draft: the version's LAB_MTP_N, or the model's
    own number."""
    facts = model.served_by(engine_name)
    tokens = str(pod_env.get("LAB_MTP_N") or facts.get("draft_tokens", ""))
    said = {"name": model.name, "display": model.display, "engine": engine_name,
            "served_as": [SERVED_AS] + ([model.name] if model.name != SERVED_AS else []), **facts}
    lines = [f"# {model.name} on {engine_name}: written by the laptop from harness/models/{model.name}.json"]
    for fact, value in said.items():
        lines.append(f"MODEL_{fact.upper()}={shell_value(value, tokens)}")
    return "\n".join(lines) + "\n"


def shell_value(value, tokens: str) -> str:
    filled = lambda text: shlex.quote(str(text).replace("{tokens}", tokens))
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, tuple)):
        return "(" + " ".join(filled(item) for item in value) + ")"
    return filled(value)
