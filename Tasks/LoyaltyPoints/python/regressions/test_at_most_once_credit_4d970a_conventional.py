"""Regression: AtMostOnceCredit.

Eventarc delivers OrderPaid at least once. Attempt 1 credits the user but
times out before its Mark is acked, so the event is redelivered and attempt 2
handles the same order again.

Property: an order is credited at most once; after the event is delivered
twice, the user's balance must still equal the order's points.
"""

import loyalty
from loyalty import OrderPaid
from store import Store


def test_redelivery_does_not_credit_twice():
    s = Store()
    s.set(loyalty.order_path("o1"), {"user_id": "u1", "points": 1, "status": loyalty.PAID})
    s.set(loyalty.user_path("u1"), {"balance": 0})

    loyalty.handle_order_paid(s, OrderPaid("o1"))  # attempt 1
    loyalty.handle_order_paid(s, OrderPaid("o1"))  # redelivery, attempt 2

    balance = s.get(loyalty.user_path("u1"))["balance"]
    assert balance == 1, f"order o1 is worth 1 point but the user has {balance}: credited more than once"
