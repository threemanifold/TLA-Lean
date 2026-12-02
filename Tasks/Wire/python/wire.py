"""Wire transfer between two accounts. Mimics production code.

Mirrors wire.tla step for step: Check, then Withdraw, then Deposit.
Keep this structurally identical to `transfer` in Wire.lean. If you change
the branching or the update order here, change it there too.
"""

from __future__ import annotations

from typing import Literal

Person = Literal["alice", "bob"]
PEOPLE: tuple[Person, ...] = ("alice", "bob")

# One balance per person. Values are ints, like Money in wire.tla.
Accounts = dict[Person, int]


def transfer(acct: Accounts, src: Person, dst: Person, amt: int) -> Accounts:
    """Move `amt` from `src` to `dst` if `src` can cover it. Returns new accounts."""
    # Check
    if acct[src] >= amt:
        # Withdraw
        a1 = {**acct, src: acct[src] - amt}
        # Deposit
        return {**a1, dst: a1[dst] + amt}
    return acct


def no_overdrafts(acct: Accounts) -> bool:
    """The property. Same as NoOverdrafts in wire.tla and Wire.lean."""
    return all(acct[p] >= 0 for p in PEOPLE)


def total(acct: Accounts) -> int:
    return sum(acct[p] for p in PEOPLE)
