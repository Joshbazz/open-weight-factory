"""The lab's rules about spending money on a machine, as pure functions.

    Before anything billable: read what is running, read the live price, and have a price that was approved.
    A machine is rented only at or under the approved price, and only in a provider's own data center.
    GPU cost is cash. It is never added to Claude's cost, which is imputed.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .records import Machine, Quote


def why_not_rent(quote: Quote, approved_usd_per_hour: Optional[float], already: Sequence[Machine]) -> Optional[str]:
    """The reason a machine must not be rented now, or None when it may be."""
    billing = [machine for machine in already if machine.billing]
    if billing:
        named = ", ".join(f"{machine.name or machine.id} ({machine.state})" for machine in billing)
        return f"{quote.provider} already has a machine billing: {named}. Use it or stop it first."
    if not quote.spec.secure:
        return (f"{quote.spec.name} is not a data-center machine: the lab rents nothing that is another "
                f"customer's hardware")
    if approved_usd_per_hour is None:
        return (f"no price was approved: the live price is ${quote.usd_per_hour:.2f} an hour, "
                f"and renting needs that agreed to first")
    if not quote.available:
        return f"{quote.provider} has no {quote.spec.gpu} free right now" + (f" ({quote.note})" if quote.note else "")
    if quote.usd_per_hour > approved_usd_per_hour:
        return (f"the live price is ${quote.usd_per_hour:.2f} an hour, above the "
                f"${approved_usd_per_hour:.2f} that was approved")
    return None


def gpu_cash(usd_per_hour: float, seconds: float) -> float:
    """What a machine cost for the time it was billing, in dollars and cents."""
    return round(usd_per_hour * seconds / 3600, 2)
