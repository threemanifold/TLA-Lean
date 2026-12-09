"""The TLA+ properties of LoyaltyPoints.tla, in Python, on recorded runs.

Each function takes a trace (from sim.run or replay.replay) and returns its
violations as readable messages; [] means the property holds. They are the
developer-facing version of the TLA+ properties: what a failing test shows.

PROPERTIES maps each TLA+ property name to its Python version. A Python
version must agree with TLC on every trace: check_properties.py checks that
(TLC evaluates the TLA+ property on the same runs, through trace validation).
A TLA+ property with no entry here cannot become a pytest yet.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable

Trace = dict[str, Any]


def _end(trace: Trace) -> dict[str, Any]:
    return trace["steps"][-1]["state"] if trace["steps"] else trace["init"]


def _points(trace: Trace) -> int:
    return trace["constants"]["Points"]


def at_most_once_credit(trace: Trace) -> list[str]:
    """TLA: AtMostOnceCredit. No order is credited twice.

    A credit is a write to the user's balance on behalf of an order: a Credit
    step, or a transaction that raised the balance. Count writes, not balance
    increases: a credit lost to a concurrent write (read_then_write) still
    happened, it just overwrote someone else's.
    """
    credited: Counter[str] = Counter()
    before = trace["init"]["balance"]
    for step in trace["steps"]:
        after = step["state"]["balance"]
        if step["action"] == "Credit" or (step["action"] == "Txn" and after != before):
            order = step["state"]["attempts"][step["attempt"] - 1][0]
            credited[order] += 1
        before = after
    return [f"AtMostOnceCredit: {o} credited {n} times" for o, n in sorted(credited.items()) if n > 1]


def settled_balance(trace: Trace) -> list[str]:
    """TLA: SettledBalance. At rest, the balance pays for exactly the rewarded orders."""
    if not trace["quiescent"]:
        return []
    end = _end(trace)
    rewarded = [o for o, v in end["status"].items() if v == "REWARDED"]
    if end["balance"] != _points(trace) * len(rewarded):
        return [f"SettledBalance: balance {end['balance']}, {len(rewarded)} order(s) rewarded"]
    return []


def settled_rewarded(trace: Trace) -> list[str]:
    """TLA: SettledRewarded. At rest, every order is rewarded, unless Eventarc dropped its event."""
    if not trace["quiescent"]:
        return []
    end = _end(trace)
    return [
        f"SettledRewarded: {o} neither rewarded nor dropped"
        for o, v in end["status"].items()
        if v != "REWARDED" and o not in trace["dropped"]
    ]


# Liveness ------------------------------------------------------------------------
#
# A finite run cannot show that something eventually happens. It can show
# that it never will: when the run ends at rest without it, or when it goes
# round a cycle without it that can repeat forever.

ACTIVE = ("running", "zombie")
FAIR = ("deliver", "step")  # crashes and timeouts may happen, never must (TLA: FairSpec)


def _state(trace: Trace, k: int) -> dict[str, Any]:
    return trace["steps"][k - 1]["state"] if k else trace["init"]


def cycle(trace: Trace) -> tuple[int, int] | None:
    """A fair cycle in the run: (i, n) with the state after step n exactly the
    state after step i, so steps i+1..n can repeat forever. None if there is none.

    Exactly the state: the store and the attempts (event, status), with no
    attempt in the middle of the handler at either end. Mid-handler, an
    attempt's local variables are state too, and the trace does not record
    them; with every attempt finished, the recorded state is all there is.
    Fair: every handler step or delivery that was possible throughout the
    cycle is taken in it. An unfair cycle (e.g. an attempt that is simply
    never scheduled) is the harness stalling, not the system looping.
    """
    steps = trace["steps"]
    for n in range(len(steps), 0, -1):
        end = _state(trace, n)
        if any(status in ACTIVE for _, status in end["attempts"]):
            continue
        for i in range(n - 1, -1, -1):
            if _state(trace, i) != end:
                continue
            taken = {tuple(s["move"]) for s in steps[i:n]}
            always = set.intersection(*({tuple(m) for m in s["enabled"]} for s in steps[i:n]))
            if all(m in taken for m in always if m[0] in FAIR):
                return i, n
    return None


def eventually_rewarded(trace: Trace) -> list[str]:
    """TLA: EventuallyRewarded. Every order is eventually rewarded, unless
    Eventarc dropped its event. Violated by a run that ends at rest with an
    order neither rewarded nor dropped, or that goes round a fair cycle
    (see cycle) with an order not rewarded: the cycle can repeat forever.
    A run that is merely cut short says nothing."""
    if trace["quiescent"]:
        end = _end(trace)
        return [f"EventuallyRewarded: {o} never rewarded: the run is at rest"
                for o, v in end["status"].items() if v != "REWARDED" and o not in trace["dropped"]]
    found = cycle(trace)
    if not found:
        return []
    i, n = found
    return [f"EventuallyRewarded: {o} never rewarded: steps {i + 1}-{n} bring back the state "
            f"after step {i}, and can repeat forever"
            for o, v in _state(trace, n)["status"].items() if v != "REWARDED"]


PROPERTIES: dict[str, Callable[[Trace], list[str]]] = {
    "AtMostOnceCredit": at_most_once_credit,
    "SettledBalance": settled_balance,
    "SettledRewarded": settled_rewarded,
    "EventuallyRewarded": eventually_rewarded,
}

# How TLC checks each (lib/tla/tlc.sh): an INVARIANT against Spec, a liveness
# PROPERTY against FairSpec.
KIND = {name: "PROPERTY" if name == "EventuallyRewarded" else "INVARIANT" for name in PROPERTIES}


def violations(trace: Trace, names: list[str] | None = None) -> list[str]:
    """Every violation of the named properties (all of them by default)."""
    return [v for name in (names or PROPERTIES) for v in PROPERTIES[name](trace)]
