"""Loyalty points on OrderPaid. Mimics production code.

Version v0: the naive handler.

The event bus delivers each OrderPaid event at least once, possibly more
than once and possibly concurrently. If the handler returns, the event is
acked. If it raises, or the worker dies mid-way, the event is redelivered.

Documents:
  orders/<id>  {"user_id": str, "points": int, "status": "PAID" | "REWARDED"}
  users/<id>   {"balance": int}

The handler makes three store calls, in this order. The TLA+ model has one
action per call, so keep the order and the number of calls in step with it:
  1. read the order
  2. credit the user's balance (atomic increment)
  3. mark the order REWARDED

v0 does not look at the order's status, so a redelivered event credits the
user again.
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
    # 1. Read the order.
    order = store.get(order_path(event.order_id))
    if order is None:
        return  # unknown order: nothing to credit, ack and drop

    # 2. Credit the user.
    store.update(user_path(order["user_id"]), {"balance": Increment(order["points"])})

    # 3. Mark the order rewarded.
    store.update(order_path(event.order_id), {"status": REWARDED})
