"""A4: every published event is eventually delivered, and delivered again after
each failure until a delivery is acked (within the retry budget).

Where the model relies on it: FairSpec in tla/LoyaltyPoints.tla,
WF_vars(Receive(o)): an event that stays deliverable is eventually delivered.
Only the liveness checks (EventuallyRewarded) rely on it. "Published" is taken
for granted too: Events is a constant, with no publish action, so every order
placed must be published.
"""

from loyalty import user_path

KINDS = ["fail", "hang up", "slow"]  # how the probe fails a push, in turn
OUTCOME = {"fail": "failed", "hang up": "hung up", "slow": "timed out"}


def failures(order_id: str) -> int:
    return int(order_id[1:]) % 4  # o0: none, o1: one, ... o3: three


def test_every_order_placed_is_delivered_until_acked(make_system):
    system = make_system(ack_deadline=0.3)
    orders = [f"o{i}" for i in range(8)]

    def answer(body):
        n = body["delivery"]
        return KINDS[n - 1] if n <= failures(body["data"]["order_id"]) else "ack"

    system.probe("a4", answer=answer, slow=0.6)
    system.store.set(user_path("u1"), {"balance": 0})

    for o in orders:
        system.orders.place(o, "u1", 10)
    system.bus.wait_idle()

    assert sorted(m["data"]["order_id"] for m in system.bus.published) == orders
    got = {ds[0].data["order_id"]: [d.outcome for d in ds] for ds in system.bus.pushes("a4").values()}
    assert got == {o: [OUTCOME[k] for k in KINDS[:failures(o)]] + ["acked"] for o in orders}
    assert not system.bus.dead
