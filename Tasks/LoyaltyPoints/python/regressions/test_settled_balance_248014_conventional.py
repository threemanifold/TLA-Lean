"""Two OrderPaid events for the same user are handled concurrently.

In Eventarc terms: o1 and o2 are delivered at the same time to two workers,
and both read the user's balance before either writes it. The second write
overwrites the first (lost update), yet both orders get marked REWARDED.

Property (SettledBalance): at rest, the balance pays for exactly the
rewarded orders. The interleaving is forced with a Barrier after the
balance read, so the test does not depend on timing.
"""

import threading

import loyalty
import store as store_mod
from loyalty import OrderPaid


class BarrierStore(store_mod.Store):
    """Makes both workers finish their read of the user doc before either goes on."""

    def __init__(self):
        super().__init__()
        self.barrier = threading.Barrier(2)

    def get(self, path):
        doc = super().get(path)
        if path.startswith("users/"):
            try:
                self.barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass  # the other worker cannot get here (serialized by a transaction)
        return doc


def test_concurrent_orders_same_user_balance_settles():
    s = BarrierStore()
    s.set(loyalty.user_path("u1"), {"balance": 0})
    for oid in ("o1", "o2"):
        s.set(loyalty.order_path(oid), {"user_id": "u1", "points": 1, "status": loyalty.PAID})

    threads = [
        threading.Thread(target=loyalty.handle_order_paid, args=(s, OrderPaid(oid)))
        for oid in ("o1", "o2")
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rewarded = [
        oid for oid in ("o1", "o2")
        if s.get(loyalty.order_path(oid))["status"] == loyalty.REWARDED
    ]
    balance = s._docs[loyalty.user_path("u1")]["balance"]
    assert balance == len(rewarded), (
        f"balance is {balance} but {len(rewarded)} order(s) are REWARDED "
        "(1 point each): a concurrent credit was lost"
    )
