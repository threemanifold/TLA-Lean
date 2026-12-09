"""A1: an order is stored before its OrderPaid event is delivered.

Where the model relies on it: Init in tla/LoyaltyPoints.tla stores every order
as PAID before any delivery, and Receive never checks that the order exists.
The handler's `if order is None: return` (ack and drop) has no counterpart in
the model.

What makes it true: the Orders service stores the order, then publishes.

Both tests use the bus's earliest legal push (deliver_before_publish_returns):
the event reaches subscribers before Orders has heard back from the bus.
"""

from loyalty import REWARDED, order_path, user_path


def test_every_delivery_finds_its_order(make_system):
    """The assumption itself, whatever the handler does: a probe reads the
    order from the store the moment each event arrives."""
    system = make_system(deliver_before_publish_returns=True)
    probe = system.probe("a1", look=lambda data: system.store.get(order_path(data["order_id"])))
    system.store.set(user_path("u1"), {"balance": 0})

    for o in ["o1", "o2", "o3"]:
        system.orders.place(o, "u1", 10)
    system.bus.wait_idle()

    assert sorted(s["data"]["order_id"] for s in probe.seen) == ["o1", "o2", "o3"]
    early = [s["data"]["order_id"] for s in probe.seen if s["look"] is None]
    assert not early, f"delivered before the order was stored: {early}"


def test_placing_orders_rewards_them(make_system):
    """The consequence, through the real worker: every order placed is rewarded once."""
    system = make_system(deliver_before_publish_returns=True)
    system.store.set(user_path("u1"), {"balance": 0})

    for o in ["o1", "o2", "o3"]:
        system.orders.place(o, "u1", 10)
    system.bus.wait_idle()

    assert {o: system.store.get(order_path(o))["status"] for o in ["o1", "o2", "o3"]} == dict.fromkeys(
        ["o1", "o2", "o3"], REWARDED)
    assert system.store.get(user_path("u1"))["balance"] == 30
