"""Loyalty points on OrderPaid. Mimics production code.

Version v0: the naive handler.

The event bus delivers each OrderPaid event at least once, possibly more
than once and possibly concurrently. If the handler returns, the event is
acked. If it raises, or the worker dies mid-way, the event is redelivered.

Documents:
  orders/<id>  {"user_id": str, "points": int, "status": "PAID" | "REWARDED"}
  users/<id>   {"balance": int}

The handler makes four store calls, in this order. The TLA+ model has one
action per call, so keep the order and the number of calls in step with it:
  1. read the order
  2. read the user's balance
  3. write the new balance, and log the change
  4. mark the order REWARDED

v0 does not look at the order's status, so a redelivered event credits the
user again.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from store import Store

log = logging.getLogger(__name__)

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

    # 2. Read the user's balance, so the change can be logged.
    user = store.get(user_path(order["user_id"]))
    old_balance = user["balance"]
    new_balance = old_balance + order["points"]

    # 3. Credit the user.
    store.update(user_path(order["user_id"]), {"balance": new_balance})
    log.info("user %s balance %d -> %d", order["user_id"], old_balance, new_balance)

    # 4. Mark the order rewarded.
    store.update(order_path(event.order_id), {"status": REWARDED})
