"""The kit: what a fresh pod needs before it can run a ticket, built on this machine under <runs>/pod-kit/<base>.

    tools/          the factory's own run-tests and remove-file, with their three fixed container paths read from
                    the environment instead; its test profiles; the guards and the system prompt
    *.sh, *.py      the scripts in ../../../pod/: session setup, the model server, the session runner, the jail
    <repo>.git.tgz  the repo: source only, the last 200 commits, one branch named `base` at the ticket's base commit
    kit.json        which ticket, repo, base, suite and factory snapshot this kit is for

pod/session-up.sh does the rest on the pod.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ...domain.records import Kit, OtherRepo, Ticket
from . import factory_code
from .suites import private_deps
from .engines import LLAMA_CPP

HISTORY_DEPTH = 200             # commits of history the pod's copy of the repo carries

# The factory's two scripts name three container paths. On the pod each is read from the environment instead.
PROFILES_PATH = ('PROFILES = "/loop/profiles.json"', 'PROFILES = os.environ.get("LAB_PROFILES", "/loop/profiles.json")')
DEPS_PATH = ('DEPS = "/deps"', 'DEPS = os.environ.get("LAB_DEPS", "/deps")')
WORK_PATH = ('WORK = "/work"', 'WORK = os.environ.get("LAB_WORK", "/work")')
ENV_PATHS = {"run-tests": [PROFILES_PATH, DEPS_PATH, WORK_PATH],
             "remove-file": [PROFILES_PATH, WORK_PATH]}

# A file of this harness -> its name under the kit's tools/ folder.
TOOLS = {"prompts/qwen-system.md": "qwen-system.md",
         "pod/loop-guard.py": "loop-guard.py",
         "pod/repeat-guard.py": "repeat-guard.py",
         "pod/stream-tap.py": "stream-tap.py",
         "pod/lab_narrow.py": "pyplug/lab_narrow.py"}
SCRIPTS = ("agent.sh", "run-packet.sh", "session-up.sh", "model.sh", "install-vllm.sh", "serve.sh", "fence.sh",
           "jail.py", "think-check.sh", "agent-dsh.sh", "resume-packet.sh", "watchdog.sh", "serve-vllm.sh",
           "serve-sglang.sh", "spec-check.py",
           "calibrate2.py", "replay.py", "calibrate.py", "qwen-chat-template.jinja", "vllm-chat-template.jinja",
           "sampler.sh", "vllm-0.33.0.lock.txt", "vllm-0.33.0-fi.lock.txt",
           "repos.sh", "repo-up.sh")
# A copy of an earlier pod's build of llama.cpp, sent when this machine has one, so any data center will do.
LLAMA_BUILD = ("llama-server", "llama-server.COMMIT")


def copy_with_settable_paths(snapshot: Path, tools: Path) -> None:
    """The snapshot's run-tests and remove-file into `tools`, each fixed path now read from the environment."""
    for name, swaps in ENV_PATHS.items():
        source = (snapshot / "image" / "bin" / name).read_text()
        for fixed, from_env in swaps:
            if source.count(fixed) != 1:
                raise ValueError(f"{name} at this base does not have exactly one `{fixed}`: the patch needs a look")
            source = source.replace(fixed, from_env)
        (tools / name).write_text(source)
        (tools / name).chmod(0o755)


class KitBuilder:
    def __init__(self, runs: Path, repo: Path, harness: Path = factory_code.HARNESS_DIR):
        self.runs, self.repo, self.harness = Path(runs), Path(repo), Path(harness)

    def build(self, ticket: Ticket) -> Kit:
        kit = self.runs / "pod-kit" / ticket.base[:12]
        snapshot = factory_code.snapshot(ticket, self.harness)
        (kit / "tools" / "pyplug").mkdir(parents=True, exist_ok=True)

        self.copy_the_tools(kit, snapshot)
        for name in SCRIPTS:
            shutil.copy(self.harness / "pod" / name, kit / name)
        for name in LLAMA_BUILD:
            if (self.runs / "llama-bin" / name).exists():
                shutil.copy(self.runs / "llama-bin" / name, kit / name)
        archive = self.pack_the_repo(kit, ticket)

        facts = {"ticket": ticket.id, "repo": ticket.repo, "base": ticket.base, "suite": ticket.suite,
                 "factory": (snapshot / "SOURCE").read_text().strip(), "history_depth": HISTORY_DEPTH}
        (kit / "kit.json").write_text(json.dumps(facts, indent=1))

        # Everything in the kit goes to the pod except the unpacked repo: that goes as its one archive.
        to_send = tuple(str(file) for file in sorted(kit.iterdir()) if file.name != f"{ticket.repo}.git")
        llama_only = tuple((str(kit / name), LLAMA_CPP.name) for name in LLAMA_BUILD if (kit / name).exists())
        others = tuple(self.other_repo(ticket, r.repo) for r in ticket.also)
        return Kit(folder=str(kit), to_send=to_send, repo_archive=str(archive), factory=facts["factory"],
                   megabytes=round(archive.stat().st_size / 1e6, 1), one_engine_only=llama_only, others=others)

    def other_repo(self, ticket: Ticket, repo: str) -> OtherRepo:
        """A multi-repo ticket's other repo: its archive at its own base, from the sibling checkout, and its private
        dependencies cloned at the ref its pyproject pins at that base."""
        view = ticket.only(repo)
        kit = self.runs / "pod-kit" / f"{view.base[:12]}-{repo}"
        kit.mkdir(parents=True, exist_ok=True)
        source = self.repo.parent / repo
        archive = self.pack_the_repo(kit, view, source)
        tree = kit / "base-files"                   # the pyprojects at the base, which name the pinned refs
        profile = json.loads((factory_code.snapshot(ticket, self.harness) / "profiles.json").read_text())[repo]
        for suite in profile["suites"]:
            shown = subprocess.run(["git", "-C", str(source), "show", f"{view.base}:{suite['cwd']}/pyproject.toml"],
                                   capture_output=True)
            if shown.returncode == 0:
                (tree / suite["cwd"]).mkdir(parents=True, exist_ok=True)
                (tree / suite["cwd"] / "pyproject.toml").write_bytes(shown.stdout)
        packed = []
        for dep, clone in private_deps(view, tree, self.runs, self.repo.parent):
            dest = kit / f"pydeps-{dep}.tgz"
            if not dest.exists():
                self._run("tar", "--no-xattrs", "--no-mac-metadata", "-czf", str(dest), "-C", str(clone.parent),
                          "-s", f",^{clone.name},{dep},", clone.name)
            packed.append(str(dest))
        return OtherRepo(repo, view.base, str(archive), tuple(packed))

    def copy_the_tools(self, kit: Path, snapshot: Path) -> None:
        """The factory's run-tests and remove-file with their fixed paths made settable, its test profiles, and
        this harness's guards and system prompt."""
        copy_with_settable_paths(snapshot, kit / "tools")
        shutil.copy(snapshot / "profiles.json", kit / "tools" / "profiles.json")
        for source, dest in TOOLS.items():
            shutil.copy(self.harness / source, kit / "tools" / dest)

    def pack_the_repo(self, kit: Path, ticket: Ticket, source: Optional[Path] = None) -> Path:
        """The repo as one archive: source only, the last 200 commits, one branch named `base` at the ticket's
        base commit. Made once per base and kept. `source`: the checkout to pack, when not this kit's own repo."""
        bare = kit / f"{ticket.repo}.git"
        archive = kit / f"{ticket.repo}.git.tgz"
        if not bare.exists():
            self._run("git", "init", "-q", "--bare", str(bare))
            self._run("git", "-C", str(bare), "fetch", "-q", f"--depth={HISTORY_DEPTH}",
                      "--upload-pack", "git -c uploadpack.allowAnySHA1InWant=true upload-pack",
                      f"file://{source or self.repo}", f"{ticket.base}:refs/heads/base")
        if not archive.exists():
            self._run("tar", "--no-xattrs", "--no-mac-metadata", "-czf", str(archive), "-C", str(kit), bare.name)
        return archive

    @staticmethod
    def _run(*command: str) -> None:
        subprocess.run(command, check=True, text=True, capture_output=True)
