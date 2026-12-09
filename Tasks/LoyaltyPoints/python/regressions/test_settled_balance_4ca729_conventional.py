"""Lost update when two OrderPaid events for the same user run concurrently.

Eventarc delivers OrderPaid for o1 and o2 at the same time. Both handlers read
the user's balance before either writes it back, so the second write
overwrites the first. Both orders end up REWARDED, but the balance only
paid for one of them.

Property (SettledBalance): at rest, balance == points * number of REWARDED orders.
"""

import threading

import loyalty
from loyalty import OrderPaid, handle_order_paid
from store import Store


class RendezvousStore(Store):
    """Makes both handlers finish their read of the user doc before either continues."""

    def __init__(self) -> None:
        super().__init__()
        self._barrier = threading.Barrier(2, timeout=1)

    def get(self, path):
        doc = super().get(path)
        if path.startswith("users/"):
            try:
                self._barrier.wait()
            except threading.BrokenBarrierError:
                pass  # the other handler could not read concurrently (serialized): fine
        return doc


def test_concurrent_orders_do_not_lose_points():
    store = RendezvousStore()
    store.set(loyalty.user_path("u1"), {"balance": 0})
    for o in ("o1", "o2"):
        store.set(loyalty.order_path(o), {"user_id": "u1", "points": 1, "status": loyalty.PAID})

    threads = [threading.Thread(target=handle_order_paid, args=(store, OrderPaid(o))) for o in ("o1", "o2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rewarded = [o for o in ("o1", "o2") if store.get(loyalty.order_path(o))["status"] == loyalty.REWARDED]
    balance = store._docs[loyalty.user_path("u1")]["balance"]
    assert balance == len(rewarded), (
        f"{len(rewarded)} order(s) rewarded at 1 point each, but balance is {balance}"
    )
