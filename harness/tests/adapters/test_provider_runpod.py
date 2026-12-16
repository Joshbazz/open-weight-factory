"""The Runpod provider, against what `runpodctl` really printed for this account on 2026-11-27 (ids changed). No
command here reaches Runpod: the adapter is handed a stand-in for the command line."""
import json
import subprocess
import unittest
from dataclasses import replace

from openfactory.adapters.outbound.provider_runpod import ProviderError, RunpodProvider, as_machine, state_of
from openfactory.domain.records import Machine, MachineSpec

SPEC = MachineSpec("rtx-pro-6000-96gb", "RTX PRO 6000", 96, image="runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404", min_cuda="12.8")
GPUS = [{"available": True, "communityCloud": True, "communityPricePerHr": 1.69, "displayName": "RTX PRO 6000",
         "dataCenterAvailability": [{"dataCenterId": "US-NC-2", "stockStatus": "Low"}, {"dataCenterId": "US-PA-1", "stockStatus": "Low"}],
         "gpuId": "NVIDIA RTX PRO 6000 Blackwell Server Edition", "memoryInGb": 96, "secureCloud": True, "securePricePerHr": 2.69,
         "stockStatus": "Medium"},
        {"available": True, "communityCloud": False, "communityPricePerHr": None, "displayName": "PRO 6000 MIG 48GB",
         "gpuId": "NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 2g.48gb", "memoryInGb": 48, "secureCloud": True,
         "securePricePerHr": 1.39, "stockStatus": "Low"}]
STOPPED = {"containerDiskInGb": 120, "costPerHr": 2.69, "desiredStatus": "EXITED", "gpuCount": 1, "id": "abc123", "name": "s40",
           "runtimeStatus": "stopped", "volumeInGb": 0,
           "ssh": {"error": "pod not ready: pod is stopped; start it with 'runpodctl pod start abc123'", "id": "abc123", "status": "EXITED"}}
# The shape of a pod that answers, from runpodctl's own reference (ssh info); to be checked against a real one.
ANSWERING = {**STOPPED, "desiredStatus": "RUNNING", "runtimeStatus": "running",
             "ssh": {"id": "abc123", "name": "s40", "ip": "203.0.113.7", "port": 40022, "ssh_command": "ssh root@203.0.113.7 -p 40022"}}


class Cli:
    """In place of runpodctl: canned output per command, and a list of what was run."""

    def __init__(self, **answers):
        self.answers, self.ran = answers, []

    def __call__(self, arguments):
        self.ran.append(arguments)
        code, out, err = self.answers.get(" ".join(arguments[:2]).replace(" ", "_"), (0, "{}", ""))
        return subprocess.CompletedProcess(arguments, code, out if isinstance(out, str) else json.dumps(out), err)


class AQuote(unittest.TestCase):
    def quote(self, spec=SPEC, gpus=GPUS):
        return RunpodProvider(Cli(gpu_list=(0, gpus, ""))).quote(spec)

    def test_it_is_the_secure_price_of_the_gpu_people_call_by_that_name_with_that_memory(self):
        quote = self.quote()
        self.assertEqual((quote.provider, quote.usd_per_hour, quote.available, quote.note), ("runpod", 2.69, True, "stock Medium; in US-NC-2, US-PA-1"))

    def test_two_gpus_cost_twice_and_another_customers_hardware_has_its_own_price(self):
        self.assertEqual(self.quote(replace(SPEC, gpu_count=2)).usd_per_hour, 5.38)
        self.assertEqual(self.quote(replace(SPEC, secure=False)).usd_per_hour, 1.69)

    def test_no_stock_or_no_such_gpu_is_a_quote_that_says_not_available(self):
        for status in (None, "None", ""):
            self.assertFalse(self.quote(gpus=[{**GPUS[0], "stockStatus": status}]).available)
        self.assertFalse(self.quote(gpus=[{**GPUS[0], "available": False}]).available)
        self.assertFalse(self.quote(gpus=[{**GPUS[0], "secureCloud": False}]).available)
        missing = self.quote(replace(SPEC, vram_gb=48))
        self.assertEqual((missing.available, missing.usd_per_hour, missing.note), (False, 0.0, "it lists no RTX PRO 6000 with 48 GB"))


class TheMachines(unittest.TestCase):
    def test_a_stopped_pod_is_a_stopped_machine_with_no_address(self):
        self.assertEqual(as_machine(STOPPED), Machine("abc123", "runpod", "stopped", name="s40", usd_per_hour=2.69))
        self.assertFalse(as_machine(STOPPED).billing)

    def test_a_pod_that_answers_has_its_ssh_address(self):
        machine = as_machine(ANSWERING)
        self.assertEqual((machine.state, machine.ip, machine.port, machine.reachable, machine.billing), ("running", "203.0.113.7", 40022, True, True))

    def test_a_running_pod_whose_ssh_is_not_up_yet_is_not_reachable(self):
        booting = {**ANSWERING, "ssh": {"error": "pod not ready: port 22 not published", "id": "abc123"}}
        self.assertEqual((as_machine(booting).state, as_machine(booting).ip, as_machine(booting).reachable), ("running", "", False))

    def test_what_runpod_says_a_pod_is_doing_and_what_bills(self):
        for doing, told, state in (("running", "RUNNING", "running"), ("initializing", "RUNNING", "starting"),
                                   ("stopped", "EXITED", "stopped"), ("terminated", "EXITED", "gone"),
                                   ("unknown", "RUNNING", "starting"), ("error", "RUNNING", "starting"),
                                   ("unknown", "EXITED", "stopped"), (None, "RUNNING", "starting"), (None, None, "stopped")):
            with self.subTest(doing=doing, told=told):
                self.assertEqual(state_of({"runtimeStatus": doing, "desiredStatus": told}), state)

    def test_the_list_asks_for_stopped_pods_too_and_one_read_asks_for_that_pod(self):
        cli = Cli(pod_list=(0, [STOPPED, ANSWERING], ""), pod_get=(0, ANSWERING, ""))
        provider = RunpodProvider(cli)
        self.assertEqual([m.state for m in provider.machines()], ["stopped", "running"])
        self.assertTrue(provider.machine("abc123").reachable)
        self.assertEqual(cli.ran, [["pod", "list", "--all"], ["pod", "get", "abc123"]])

    def test_a_pod_runpod_no_longer_has_is_gone(self):
        cli = Cli(pod_get=(1, "", '{"error":"pod \'x\' not found","code":"not_found"}'))
        self.assertEqual(RunpodProvider(cli).machine("x"), Machine("x", "runpod", "gone"))


class RentingAndStopping(unittest.TestCase):
    def test_the_create_command_asks_for_exactly_the_spec_in_the_secure_cloud_with_no_volume(self):
        cli = Cli(gpu_list=(0, GPUS, ""), pod_create=(0, {"id": "new1", "name": "s41", "desiredStatus": "RUNNING", "costPerHr": 2.69}, ""))
        machine = RunpodProvider(cli).rent(SPEC, "s41")
        self.assertEqual(cli.ran[-1], ["pod", "create", "--name", "s41", "--gpu-id", "NVIDIA RTX PRO 6000 Blackwell Server Edition",
                                       "--gpu-count", "1", "--image", "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404",
                                       "--container-disk-in-gb", "120", "--volume-in-gb", "0", "--cloud-type", "SECURE", "--ports", "22/tcp",
                                       "--min-cuda-version", "12.8"])
        self.assertEqual((machine.id, machine.state, machine.billing, machine.reachable, machine.usd_per_hour), ("new1", "starting", True, False, 2.69))

    def test_a_spec_with_no_oldest_cuda_asks_for_none_and_a_gpu_runpod_lacks_is_never_created(self):
        cli = Cli(gpu_list=(0, GPUS, ""), pod_create=(0, {"id": "new1"}, ""))
        RunpodProvider(cli).rent(replace(SPEC, min_cuda=""), "s41")
        self.assertNotIn("--min-cuda-version", cli.ran[-1])
        with self.assertRaisesRegex(ProviderError, "lists no RTX PRO 6000 with 24 GB"):
            RunpodProvider(cli).rent(replace(SPEC, vram_gb=24), "s41")
        self.assertEqual([ran[:2] for ran in cli.ran].count(["pod", "create"]), 1)

    def test_stop_is_one_command_for_that_pod(self):
        cli = Cli()
        RunpodProvider(cli).stop("abc123")
        self.assertEqual(cli.ran, [["pod", "stop", "abc123"]])

    def test_a_command_runpod_refuses_or_answers_oddly_is_an_error_that_says_which(self):
        with self.assertRaisesRegex(ProviderError, "runpodctl pod stop failed: unauthorized"):
            RunpodProvider(Cli(pod_stop=(1, "", "unauthorized"))).stop("abc123")
        with self.assertRaisesRegex(ProviderError, "runpodctl gpu list did not print JSON: upgrade me"):
            RunpodProvider(Cli(gpu_list=(0, "upgrade me", ""))).quote(SPEC)


class StoppingFromInside(unittest.TestCase):
    def test_the_command_reads_the_pods_own_key_from_its_first_process_before_it_asks_for_the_stop(self):
        from openfactory.adapters.outbound.provider_runpod import RunpodProvider
        command = RunpodProvider(run=lambda arguments: "[]").stop_from_inside("m-1")
        key, stop = command.split("; ", 1)
        self.assertIn("/proc/1/environ", key)
        self.assertTrue(key.startswith("export RUNPOD_API_KEY=$("), "a script started over ssh does not have the key (S43)")
        self.assertEqual(stop, "runpodctl stop pod m-1 || runpodctl pod stop m-1")


if __name__ == "__main__":
    unittest.main()
