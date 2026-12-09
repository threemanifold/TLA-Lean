"""Loyalty points on OrderPaid. Mimics production code.

The event bus delivers each OrderPaid event at least once, possibly more
than once and possibly concurrently. If the handler returns, the event is
acked. If it raises, or the worker dies mid-way, the event is redelivered.

Documents:
  orders/<id>  {"user_id": str, "points": int, "status": "PAID" | "REWARDED"}
  users/<id>   {"balance": int}

The TLA+ model (tla/LoyaltyPoints.tla) describes this handler, one action
per store call. When the code changes, trace validation (check_traces.sh)
finds the model out of line, and the model has to be updated to match.
"""

from __future__ import annotations

from dataclasses import dataclass

from store import Increment, Store

PAID = "PAID"
REWARDED = "REWARDED"


@dataclass(frozen=True)
class OrderPaid:
    order_id: str


def order_path(order_id: str) -> str:
    return f"orders/{order_id}"


def user_path(user_id: str) -> str:
    return f"users/{user_id}"


def handle_order_paid(store: Store, event: OrderPaid) -> None:
    """Read the order, credit the user and mark the order, in one transaction.
    An unknown or already rewarded order: nothing to do."""
    with store.transaction() as txn:
        order = txn.get(order_path(event.order_id))
        if order is None or order["status"] == REWARDED:
            return
        txn.update(user_path(order["user_id"]), {"balance": Increment(order["points"])})
        txn.update(order_path(event.order_id), {"status": REWARDED})
