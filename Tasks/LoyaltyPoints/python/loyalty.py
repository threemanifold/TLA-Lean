"""Loyalty points on OrderPaid. Mimics production code.

The event bus delivers each OrderPaid event at least once, possibly more
than once and possibly concurrently. If the handler returns, the event is
acked. If it raises, or the worker dies mid-way, the event is redelivered.

Documents:
  orders/<id>  {"user_id": str, "points": int, "status": "PAID" | "REWARDED"}
  users/<id>   {"balance": int}

VARIANT picks the handler. CI reads this line and model-checks the same
variant (tla/LoyaltyPoints.tla, constant Variant), so changing it here is
all it takes to flip the TLA+ check:

  naive            read order, credit (increment), mark.        Fails: a crash,
                   duplicate or zombie credits twice.
  check_status     as naive, but skip if already REWARDED.      Fails: the
                   check comes before the act, so the same races remain.
  read_then_write  read order, read balance, write old+points,  Fails even with
                   mark.                                        no faults: lost update.
  transactional    read, credit and mark in one transaction,    Passes.
                   skip if already REWARDED.

The TLA+ model has one action per store call, so keep the order and the
number of calls in step with it.
"""

from __future__ import annotations

from dataclasses import dataclass

from store import Increment, Store

VARIANT = "read_then_write"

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
    HANDLERS[VARIANT](store, event)


def _naive(store: Store, event: OrderPaid) -> None:
    order = store.get(order_path(event.order_id))
    if order is None:
        return  # unknown order: nothing to credit, ack and drop
    store.update(user_path(order["user_id"]), {"balance": Increment(order["points"])})
    store.update(order_path(event.order_id), {"status": REWARDED})


def _check_status(store: Store, event: OrderPaid) -> None:
    order = store.get(order_path(event.order_id))
    if order is None or order["status"] == REWARDED:
        return
    store.update(user_path(order["user_id"]), {"balance": Increment(order["points"])})
    store.update(order_path(event.order_id), {"status": REWARDED})


def _read_then_write(store: Store, event: OrderPaid) -> None:
    order = store.get(order_path(event.order_id))
    if order is None:
        return
    user = store.get(user_path(order["user_id"]))
    store.update(user_path(order["user_id"]), {"balance": user["balance"] + order["points"]})
    store.update(order_path(event.order_id), {"status": REWARDED})


def _transactional(store: Store, event: OrderPaid) -> None:
    with store.transaction() as txn:
        order = txn.get(order_path(event.order_id))
        if order is None or order["status"] == REWARDED:
            return
        txn.update(user_path(order["user_id"]), {"balance": Increment(order["points"])})
        txn.update(order_path(event.order_id), {"status": REWARDED})


HANDLERS = {
    "naive": _naive,
    "check_status": _check_status,
    "read_then_write": _read_then_write,
    "transactional": _transactional,
}
