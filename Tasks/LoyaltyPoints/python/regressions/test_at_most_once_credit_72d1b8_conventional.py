"""Regression: an OrderPaid event delivered twice credits the order twice.

Eventarc delivers at least once, so the same OrderPaid event can arrive again.
The handler has no guard that makes the credit happen only once per order
(no REWARDED check, or no atomic read-credit-mark).

Property (AtMostOnceCredit): no order is credited twice. After the same event
is handled twice, the user holds the points of one order, and the order is
REWARDED.
"""

import loyalty
from loyalty import OrderPaid
from store import Store


def test_redelivered_event_credits_order_once():
    store = Store()
    store.set(loyalty.order_path("o1"), {"user_id": "u1", "points": 1, "status": loyalty.PAID})
    store.set(loyalty.user_path("u1"), {"balance": 0})

    loyalty.handle_order_paid(store, OrderPaid("o1"))
    loyalty.handle_order_paid(store, OrderPaid("o1"))  # redelivery

    balance = store.get(loyalty.user_path("u1"))["balance"]
    assert balance == 1, f"order o1 is worth 1 point but was credited twice: balance is {balance}"
    assert store.get(loyalty.order_path("o1"))["status"] == loyalty.REWARDED
