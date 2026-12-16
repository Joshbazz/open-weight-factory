"""The machine specs in harness/machines/."""
import json
import unittest

from openfactory.adapters.outbound.machines_folder import DEFAULT, MACHINES, machine_spec
from openfactory.domain.records import MachineSpec


class TheMachineSpecs(unittest.TestCase):
    def test_the_labs_machine_is_the_one_every_session_since_s29_ran_on(self):
        self.assertEqual(machine_spec(), MachineSpec(name="rtx-pro-6000-96gb", gpu="RTX PRO 6000", vram_gb=96, gpu_count=1, disk_gb=120,
                                                     image="runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404", min_cuda="12.8", secure=True,
                                                     ports=("22/tcp",)))

    def test_every_spec_file_loads_under_its_own_name(self):
        files = sorted(MACHINES.glob("*.json"))
        self.assertIn(DEFAULT, [file.stem for file in files])
        for file in files:
            self.assertEqual((machine_spec(file.stem).name, json.loads(file.read_text())["name"]), (file.stem, file.stem))
