"""Renting a machine and stopping it, against a made-up provider: the lab's money rules, held by the code."""
import unittest

from openfactory.application.machine import (NotRented, StillBilling, arm_self_stop, quote_machine, rent_machine,
                                            stop_machine, why_not_start)
from openfactory.domain.records import Machine, MachineSpec
from tests.application.made_up import Rental
from tests.support import FakePod

SPEC = MachineSpec("rtx-pro-6000-96gb", "RTX PRO 6000", 96)


class RentingAMachine(unittest.TestCase):
    def rent(self, provider, approved=2.69):
        self.slept, self.said = [], []
        return rent_machine(provider, SPEC, "s41", approved, self.slept.append, self.said.append)

    def test_live_state_and_live_price_are_read_before_anything_is_rented(self):
        provider = Rental()
        machine = self.rent(provider)
        self.assertEqual(provider.did[:3], ["quote", "machines", "rent s41"])
        self.assertEqual((machine.id, machine.state, machine.ip, machine.port, machine.reachable), ("m-1", "running", "10.0.0.1", 22, True))
        self.assertEqual(self.said[0], "rented m-1 from made-up-cloud at $2.69 an hour; waiting for it to answer")

    def test_it_waits_fifteen_seconds_between_reads_until_the_machine_answers(self):
        provider = Rental(shows=("starting", "starting", "starting", "running"))
        self.rent(provider)
        self.assertEqual((self.slept, provider.did.count("read m-1")), ([15, 15, 15, 15], 4))
        self.assertEqual(self.said[-1], "  60s: running, 10.0.0.1:22")

    def test_nothing_is_rented_over_the_approved_price_without_one_or_without_stock(self):
        for provider, approved, why in ((Rental(usd_per_hour=2.70), 2.69, "above the \\$2.69 that was approved"),
                                        (Rental(), None, "no price was approved"),
                                        (Rental(available=False), 2.69, "has no RTX PRO 6000 free")):
            with self.subTest(why=why), self.assertRaisesRegex(NotRented, why):
                self.rent(provider, approved)
            self.assertEqual(provider.did, ["quote", "machines"], "it was refused before anything was rented")

    def test_nothing_is_rented_while_another_machine_is_billing(self):
        provider = Rental(already=[Machine("m-0", "made-up-cloud", "running", name="s40")])
        with self.assertRaisesRegex(NotRented, "already has a machine billing: s40"):
            self.rent(provider)
        self.assertNotIn("rent s41", provider.did)

    def test_a_machine_that_never_answers_is_stopped_before_the_failure_is_reported(self):
        provider = Rental(shows=("starting",))
        with self.assertRaisesRegex(NotRented, "m-1 had no ssh address after 10 minutes; it was stopped"):
            self.rent(provider)
        self.assertEqual(sum(self.slept), 600)
        self.assertIn("stop m-1", provider.did)
        self.assertEqual(provider.fleet["m-1"].billing, False)

    def test_a_quote_costs_nothing_and_rents_nothing(self):
        provider = Rental()
        self.assertEqual((quote_machine(provider, SPEC).usd_per_hour, provider.did), (2.69, ["quote"]))


class TheMachineStopsItself(unittest.TestCase):
    def test_the_script_is_sent_started_with_the_providers_own_stop_command_and_seen_running(self):
        pod = FakePod(answers=[("pgrep", "1\n4242\n")])
        arm_self_stop(pod, "pod/self-stop.sh", "made-up-cloud stop m-1 || echo 'no'", minutes=15)
        self.assertEqual(pod.calls[0], ("push", "self-stop.sh", "/root/self-stop.sh"))
        kind, started = pod.calls[1]
        self.assertEqual(kind, "start")
        self.assertIn("""SELF_STOP_CMD='made-up-cloud stop m-1 || echo '"'"'no'"'"''""", started, "quoted whole, as one value")
        self.assertIn("setsid nohup bash /root/self-stop.sh 900 ", started)
        self.assertIn("SELF_STOP_HEARTBEAT=/root/heartbeat", started)

    def test_a_machine_whose_self_stop_is_not_running_is_not_rented(self):
        for said in ("", "0\n", "0\n4242\n", "1\n"):           # no log line, or no process
            with self.subTest(said=said), self.assertRaisesRegex(NotRented, "self-stop could not be started"):
                arm_self_stop(FakePod(answers=[("pgrep", said)]), "pod/self-stop.sh", "stop", minutes=15)

    def test_a_laptop_on_battery_is_refused_unless_it_is_said_to_be_meant(self):
        laptop = lambda mains: type("Laptop", (), {"on_mains": lambda self: mains, "cannot_check_rounds": lambda self: None})()
        self.assertIn("this laptop is on battery", why_not_start(laptop(False), on_battery_allowed=False))
        self.assertEqual([why_not_start(laptop(False), True), why_not_start(laptop(True), False), why_not_start(laptop(None), False)],
                         [None, None, None])


    def test_a_laptop_that_cannot_check_rounds_is_refused_unless_no_rounds_will_run(self):
        # S47: Docker Desktop was not running here; the first round refused after 14 minutes of a billing setup.
        laptop = type("Laptop", (), {"on_mains": lambda self: True,
                                     "cannot_check_rounds": lambda self: "docker is not running on this laptop"})()
        refused = why_not_start(laptop, on_battery_allowed=False)
        self.assertIn("docker is not running on this laptop", refused)
        self.assertIn("--no-rounds", refused)
        self.assertIsNone(why_not_start(laptop, on_battery_allowed=False, rounds=False))


class StoppingAMachine(unittest.TestCase):
    def test_a_stop_is_believed_only_when_the_provider_reads_it_back_as_stopped(self):
        provider = Rental(already=[Machine("m-1", "made-up-cloud", "running")])
        stopped = stop_machine(provider, "m-1", lambda s: None)
        self.assertEqual((stopped.state, stopped.billing, provider.did), ("stopped", False, ["stop m-1", "read m-1"]))

    def test_a_machine_still_billing_after_eight_reads_is_an_alarm(self):
        provider, slept = Rental(already=[Machine("m-1", "made-up-cloud", "running")], shows=("running",), stops=False), []
        with self.assertRaisesRegex(StillBilling, "m-1 was asked to stop and made-up-cloud still reports it running"):
            stop_machine(provider, "m-1", slept.append)
        self.assertEqual((provider.did.count("read m-1"), slept), (8, [15] * 8))
