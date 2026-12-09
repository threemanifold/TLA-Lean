"""A crashed worker must not leave an order that every redelivery fails on.

Eventarc: attempt 1 claims o1 (PROCESSING) and dies before crediting. Every
redelivery then raises, and the event is retried without limit. A retried
call that raises and leaves the store as it was repeats forever.

Property (EventuallyRewarded): the order is eventually rewarded. Here: one
more redelivery from that state must make progress, by rewarding the order
or at least changing the store.
"""

import copy

import loyalty
import pytest
from loyalty import OrderPaid
from store import Store


def _snapshot(store):
    return copy.deepcopy(store._docs)


def test_redelivery_after_crashed_claim_makes_progress():
    store = Store()
    store.set(loyalty.user_path("u1"), {"balance": 0})
    store.set(loyalty.order_path("o1"), {"user_id": "u1", "points": 1, "status": loyalty.PAID})

    # Attempt 1 dies right after claiming: the order stays PROCESSING.
    # (A crash is simulated by putting the store in that state.)
    store.update(loyalty.order_path("o1"), {"status": "PROCESSING"})  # the status a claiming handler sets

    before = _snapshot(store)
    raised = None
    try:
        loyalty.handle_order_paid(store, OrderPaid("o1"))
    except Exception as e:  # noqa: BLE001 - raising means Eventarc retries
        raised = e
    after = _snapshot(store)

    assert not (raised is not None and after == before), (
        f"redelivery raised {raised!r} and changed nothing: the order is stuck "
        f"in PROCESSING and every retry will fail the same way, forever"
    )
    if raised is None:
        assert store.get(loyalty.order_path("o1"))["status"] == loyalty.REWARDED
        assert store.get(loyalty.user_path("u1"))["balance"] == 1
