"""Machine specs from disk: harness/machines/<name>.json. A harness version is never edited after a run has used
it, so the machine a round needs is kept beside the versions, not inside one."""
from __future__ import annotations

import json
from pathlib import Path

from ...domain.records import MachineSpec

MACHINES = Path(__file__).resolve().parents[3] / "machines"
DEFAULT = "rtx-pro-6000-96gb"


def machine_spec(name: str = DEFAULT, folder: Path = MACHINES) -> MachineSpec:
    raw = json.loads((Path(folder) / f"{name}.json").read_text())
    return MachineSpec(name=raw["name"],
                       gpu=raw["gpu"],
                       vram_gb=raw["vram_gb"],
                       gpu_count=raw.get("gpu_count", 1),
                       disk_gb=raw.get("disk_gb", 120),
                       image=raw.get("image", ""),
                       min_cuda=raw.get("min_cuda", ""),
                       secure=raw.get("secure", True),
                       ports=tuple(raw.get("ports", ["22/tcp"])))
