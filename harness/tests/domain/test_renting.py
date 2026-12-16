"""The lab's rules about spending money on a machine."""
import unittest

from openfactory.domain.records import Machine, MachineSpec, Quote
from openfactory.domain.renting import gpu_cash, why_not_rent

SPEC = MachineSpec("rtx-pro-6000-96gb", "RTX PRO 6000", 96)


def quote(usd=2.69, available=True, note=""):
    return Quote("made-up-cloud", SPEC, usd, available, note)


class MayAMachineBeRented(unittest.TestCase):
    def test_at_or_under_the_approved_price_with_stock_and_nothing_billing_it_may(self):
        self.assertIsNone(why_not_rent(quote(2.69), 2.69, []))
        self.assertIsNone(why_not_rent(quote(2.50), 2.69, [Machine("old", "made-up-cloud", "stopped"), Machine("x", "made-up-cloud", "gone")]))

    def test_another_customers_hardware_may_not_be_rented_at_any_price(self):
        from dataclasses import replace
        community = Quote("made-up-cloud", replace(SPEC, secure=False), 1.69, True)
        self.assertEqual(why_not_rent(community, 2.69, []),
                         "rtx-pro-6000-96gb is not a data-center machine: the lab rents nothing that is another customer's hardware")

    def test_a_cent_over_the_approved_price_it_may_not(self):
        self.assertEqual(why_not_rent(quote(2.70), 2.69, []), "the live price is $2.70 an hour, above the $2.69 that was approved")

    def test_with_no_price_approved_it_may_not_and_the_live_price_is_said(self):
        self.assertEqual(why_not_rent(quote(2.69), None, []),
                         "no price was approved: the live price is $2.69 an hour, and renting needs that agreed to first")

    def test_with_none_free_it_may_not(self):
        self.assertEqual(why_not_rent(quote(available=False), 9.99, []), "made-up-cloud has no RTX PRO 6000 free right now")
        self.assertEqual(why_not_rent(quote(available=False, note="LOW in US-KS-2"), 9.99, []),
                         "made-up-cloud has no RTX PRO 6000 free right now (LOW in US-KS-2)")

    def test_while_another_machine_is_billing_it_may_not_whatever_else_holds(self):
        billing = [Machine("m-1", "made-up-cloud", "running", name="s40"), Machine("m-2", "made-up-cloud", "starting"),
                   Machine("m-3", "made-up-cloud", "stopped", name="old")]
        said = "made-up-cloud already has a machine billing: s40 (running), m-2 (starting). Use it or stop it first."
        self.assertEqual(why_not_rent(quote(2.00), 2.69, billing), said)
        self.assertEqual(why_not_rent(quote(2.00), None, billing), said, "the machine already billing is the first thing to say")


class WhatAMachineSaysOfItself(unittest.TestCase):
    def test_it_bills_while_starting_or_running_and_is_reachable_only_with_an_address(self):
        states = {state: Machine("m", "p", state, ip="10.0.0.1", port=22) for state in ("starting", "running", "stopped", "gone")}
        self.assertEqual({state: machine.billing for state, machine in states.items()},
                         {"starting": True, "running": True, "stopped": False, "gone": False})
        self.assertEqual({state: machine.reachable for state, machine in states.items()},
                         {"starting": False, "running": True, "stopped": False, "gone": False})
        self.assertFalse(Machine("m", "p", "running").reachable, "running, and no address yet")
        self.assertFalse(Machine("m", "p", "running", ip="10.0.0.1").reachable)


class GpuCash(unittest.TestCase):
    def test_it_is_the_hourly_price_for_the_time_billed_to_the_cent(self):
        self.assertEqual((gpu_cash(2.69, 3600), gpu_cash(2.69, 4200), gpu_cash(2.69, 0), gpu_cash(3.00, 60)), (2.69, 3.14, 0.0, 0.05))
        self.assertEqual(gpu_cash(100.0, 36000), 1000.0, "ten hours at a hundred dollars")
