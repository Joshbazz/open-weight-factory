"""Use cases: rent a machine for a session, and stop it.

    quote    Provider + MachineSpec -> Quote                 the live price and stock. Free.
    rent     live state, live price, the approved price -> a Machine that answers over ssh
    stop     ask for the stop, then read the state back until it says stopped

The lab's rules live here so no session can skip them: nothing is rented without an approved price, nothing is
rented while another machine is billing, a machine that never becomes reachable is stopped again, and a stop is
not believed until the provider's own read says so.

    arm      put the self-stop on the machine and see it running: from then on the machine stops itself when
             the laptop goes quiet. A machine that cannot be armed is stopped again (S42: a laptop slept and a
             machine billed for three hours, because every guard was on the laptop).
"""
from __future__ import annotations

import shlex
from typing import Callable, Optional

from ..domain.records import Machine, MachineSpec, Quote
from ..domain.renting import why_not_rent
from ..ports import Laptop, PodHost, Provider

POLL_S = 15                     # between reads of a machine that is starting or stopping
READY_WITHIN_S = 600            # a machine that has no address by then is stopped again
STOP_READS = 8


class NotRented(Exception):
    """Renting was refused, or the machine never became reachable. Nothing is left billing."""


SELF_STOP_ON_POD = "/root/self-stop.sh"
HEARTBEAT_ON_POD = "/root/heartbeat"


def why_not_start(laptop: Laptop, on_battery_allowed: bool, rounds: bool = True) -> Optional[str]:
    """A session is not started from a laptop on battery: it can sleep, and with it everything that watches. Nor,
    when it will run rounds, from a laptop that cannot check them: S47's first machine billed 14 minutes of setup
    and then its first round refused, because Docker Desktop was not running here."""
    if laptop.on_mains() is False and not on_battery_allowed:
        return ("this laptop is on battery: plug it in and keep the lid open, or say --on-battery to rent anyway "
                "(the machine will still stop itself when the laptop goes quiet)")
    if rounds:
        reason = laptop.cannot_check_rounds()
        if reason:
            return f"{reason}; or say --no-rounds to rent for work that runs no rounds"
    return None


def arm_self_stop(pod: PodHost, script: str, stop_command: str, minutes: float) -> None:
    """Send the self-stop script, start it detached, and see that it is running. NotRented when it is not."""
    pod.push(script, SELF_STOP_ON_POD)
    limit = int(minutes * 60)
    pod.start(f"SELF_STOP_CMD={shlex.quote(stop_command)} SELF_STOP_HEARTBEAT={HEARTBEAT_ON_POD} "
              f"setsid nohup bash {SELF_STOP_ON_POD} {limit} > /dev/null 2>&1 < /dev/null &")
    for _ in range(5):
        seen = pod.run(f"grep -c armed /root/self-stop.log 2>/dev/null; pgrep -f {SELF_STOP_ON_POD} | head -1",
                       check=False)
        said = seen.stdout.split()
        if len(said) >= 2 and said[0] != "0":
            return
    raise NotRented("the self-stop could not be started on the machine")


class StillBilling(Exception):
    """A stop was asked for and the provider does not yet say stopped. Somebody must look."""


def quote_machine(provider: Provider, spec: MachineSpec) -> Quote:
    return provider.quote(spec)


def rent_machine(provider: Provider, spec: MachineSpec, name: str, approved_usd_per_hour: Optional[float],
                 sleep: Callable[[float], None], say: Callable[[str], None] = lambda line: None) -> Machine:
    """A machine that answers over ssh, rented at or under the approved price; or NotRented, with nothing left
    billing."""
    quote = provider.quote(spec)
    refusal = why_not_rent(quote, approved_usd_per_hour, provider.machines())
    if refusal:
        raise NotRented(refusal)

    machine = provider.rent(spec, name)
    say(f"rented {machine.id} from {provider.name} at ${quote.usd_per_hour:.2f} an hour; waiting for it to answer")
    waited = 0
    while not machine.reachable and waited < READY_WITHIN_S:
        sleep(POLL_S)
        waited += POLL_S
        machine = provider.machine(machine.id)
        say(f"  {waited}s: {machine.state}" + (f", {machine.ip}:{machine.port}" if machine.ip else ""))
    if machine.reachable:
        return machine

    # It is billing and cannot be used: stop it before saying so.
    stop_machine(provider, machine.id, sleep, say)
    raise NotRented(f"{machine.id} had no ssh address after {READY_WITHIN_S // 60} minutes; it was stopped")


def stop_machine(provider: Provider, machine_id: str, sleep: Callable[[float], None],
                 say: Callable[[str], None] = lambda line: None) -> Machine:
    """Stop it, and return only once the provider's own read says it is no longer billing."""
    provider.stop(machine_id)
    for _ in range(STOP_READS):
        machine = provider.machine(machine_id)
        say(f"  {machine_id}: {machine.state}")
        if not machine.billing:
            return machine
        sleep(POLL_S)
    raise StillBilling(f"{machine_id} was asked to stop and {provider.name} still reports it {machine.state}: "
                       f"look at it now, it is costing money")
