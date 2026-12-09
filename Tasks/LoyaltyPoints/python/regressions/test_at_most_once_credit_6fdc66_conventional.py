"""Regression: a crash before the Mark makes the redelivery credit the order twice.

Eventarc delivers OrderPaid(o1). The handler credits the user, then the worker
dies before the order is marked REWARDED, so the event is not acked and is
redelivered. The second delivery must not credit the same order again.

Property (AtMostOnceCredit): an order is credited at most once, so the user's
balance is the order's points, not twice that.

The crash is simulated by making the store call that marks the order raise once.
"""

import loyalty
from loyalty import OrderPaid
from store import Store


class CrashOnMarkOnce(Store):
    """Store whose first update of an order document raises (worker dies before Mark)."""

    def __init__(self):
        super().__init__()
        self.crashed = False

    def update(self, path, fields):
        if path.startswith("orders/") and not self.crashed:
            self.crashed = True
            raise RuntimeError("worker crashed before Mark")
        super().update(path, fields)


def test_redelivery_after_crash_does_not_credit_twice():
    store = CrashOnMarkOnce()
    store.set(loyalty.order_path("o1"), {"user_id": "u1", "points": 1, "status": loyalty.PAID})
    store.set(loyalty.user_path("u1"), {"balance": 0})
    event = OrderPaid("o1")

    try:
        loyalty.handle_order_paid(store, event)  # delivery 1, may crash before Mark
    except RuntimeError:
        pass
    loyalty.handle_order_paid(store, event)  # delivery 2: redelivery

    balance = store.get(loyalty.user_path("u1"))["balance"]
    assert balance == 1, f"order o1 (1 point) credited more than once: balance is {balance}, expected 1"
