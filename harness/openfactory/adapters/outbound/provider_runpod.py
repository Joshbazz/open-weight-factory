"""The Provider port on Runpod, through its own command line (`runpodctl`, which holds the API key).

Every call here is one `runpodctl` command and one reading of the JSON it prints. Only `rent` costs money; the
rules about when it may be called are not here (application/machine.py holds them for every provider).

    quote      runpodctl gpu list
    machines   runpodctl pod list --all
    machine    runpodctl pod get ID
    rent       runpodctl pod create ...
    stop       runpodctl pod stop ID

A stopped pod here keeps no volume (the lab's specs ask for none), so it costs nothing.
"""
from __future__ import annotations

import json
import subprocess
from typing import Callable, Optional

from ...domain.records import Machine, MachineSpec, Quote

NAME = "runpod"
OUT_OF_STOCK = (None, "", "None", "Unavailable")
Run = Callable[[list], subprocess.CompletedProcess]


class ProviderError(RuntimeError):
    """Runpod refused a command, or answered with something that could not be read."""


def runpodctl(arguments: list) -> subprocess.CompletedProcess:
    return subprocess.run(["runpodctl", *arguments, "--output", "json"], text=True, capture_output=True, timeout=120)


class RunpodProvider:
    name = NAME

    def __init__(self, run: Run = runpodctl):
        self.run = run

    def quote(self, spec: MachineSpec) -> Quote:
        """The live price of the spec's GPU in the cloud the spec asks for, and whether there is stock."""
        gpu = self.gpu_type(spec)
        if gpu is None:
            return Quote(NAME, spec, 0.0, available=False, note=f"it lists no {spec.gpu} with {spec.vram_gb} GB")

        each = gpu.get("securePricePerHr") if spec.secure else gpu.get("communityPricePerHr")
        offered = gpu.get("secureCloud") if spec.secure else gpu.get("communityCloud")
        in_stock = gpu.get("stockStatus") not in OUT_OF_STOCK
        places = ", ".join(place["dataCenterId"] for place in gpu.get("dataCenterAvailability") or [])
        note = f"stock {gpu.get('stockStatus') or 'none'}" + (f"; in {places}" if places else "")
        return Quote(NAME, spec,
                     usd_per_hour=round((each or 0.0) * spec.gpu_count, 2),
                     available=bool(offered and each and in_stock and gpu.get("available")),
                     note=note)

    def machines(self) -> list[Machine]:
        """Every pod of the account, the stopped ones too."""
        return [as_machine(pod) for pod in self.ask(["pod", "list", "--all"])]

    def machine(self, machine_id: str) -> Machine:
        done = self.run(["pod", "get", machine_id])
        if done.returncode != 0 and "not_found" in done.stderr:
            return Machine(machine_id, NAME, "gone")
        return as_machine(read(done, f"pod get {machine_id}"))

    def rent(self, spec: MachineSpec, name: str) -> Machine:
        gpu = self.gpu_type(spec)
        if gpu is None:
            raise ProviderError(f"runpod lists no {spec.gpu} with {spec.vram_gb} GB")
        create = ["pod", "create",
                  "--name", name,
                  "--gpu-id", gpu["gpuId"],
                  "--gpu-count", str(spec.gpu_count),
                  "--image", spec.image,
                  "--container-disk-in-gb", str(spec.disk_gb),
                  "--volume-in-gb", "0",
                  "--cloud-type", "SECURE" if spec.secure else "COMMUNITY",
                  "--ports", ",".join(spec.ports)]
        if spec.min_cuda:
            create += ["--min-cuda-version", spec.min_cuda]
        return as_machine(self.ask(create))

    def stop(self, machine_id: str) -> None:
        self.ask(["pod", "stop", machine_id])

    def stop_from_inside(self, machine_id: str) -> str:
        """Runpod's images carry `runpodctl` (1.14 on the image in use: `stop pod`, not `pod stop`) and give the
        pod a key of its own, but only in the environment of the container's first process: a script started
        over ssh does not have it (S43: the self-stop fired on time and its stop failed with "API key not
        found"). So the key is read from that process first. The same command, run by hand on S43's machine,
        stopped it."""
        key = "export RUNPOD_API_KEY=$(tr '\\0' '\\n' < /proc/1/environ | sed -n 's/^RUNPOD_API_KEY=//p')"
        return f"{key}; runpodctl stop pod {machine_id} || runpodctl pod stop {machine_id}"

    # ------------------------------------------------------------------------------------------------- helpers

    def gpu_type(self, spec: MachineSpec) -> Optional[dict]:
        """Runpod's own entry for the spec's GPU: the one people call by that name, with that much memory."""
        for gpu in self.ask(["gpu", "list"]):
            if gpu.get("displayName") == spec.gpu and gpu.get("memoryInGb") == spec.vram_gb:
                return gpu
        return None

    def ask(self, arguments: list):
        return read(self.run(arguments), " ".join(arguments[:2]))


def read(done: subprocess.CompletedProcess, what: str):
    """The JSON a command printed. A failed command, or one that printed something else, is an error."""
    if done.returncode != 0:
        raise ProviderError(f"runpodctl {what} failed: {(done.stderr or done.stdout).strip()[:300]}")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise ProviderError(f"runpodctl {what} did not print JSON: {done.stdout.strip()[:300]}") from None


def as_machine(pod: dict) -> Machine:
    """A pod as Runpod reports it, as a Machine. The ssh address is there only once the pod answers on port 22."""
    ssh = pod.get("ssh") or {}
    answers = bool(ssh.get("ip")) and not ssh.get("error")
    return Machine(id=pod["id"],
                   provider=NAME,
                   state=state_of(pod),
                   name=pod.get("name") or "",
                   ip=ssh["ip"] if answers else "",
                   port=int(ssh.get("port") or 0) if answers else 0,
                   usd_per_hour=float(pod.get("costPerHr") or 0.0))


def state_of(pod: dict) -> str:
    """Runpod says two things: what the pod is doing (runtimeStatus) and what it was told to be (desiredStatus).
    When the first is no help ("unknown", "error", or missing), a pod that was told to run is counted as
    starting: that bills, and a machine wrongly called stopped is the costly mistake."""
    doing = {"running": "running", "initializing": "starting", "stopped": "stopped", "terminated": "gone"}
    if pod.get("runtimeStatus") in doing:
        return doing[pod["runtimeStatus"]]
    return "starting" if pod.get("desiredStatus") == "RUNNING" else "stopped"
