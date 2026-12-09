"""A2: a handler that raises gets its event delivered again.

Where the model relies on it: Respond(a, "raise", FALSE) in lib/tla/Eventarc.tla
makes the attempt "failed", and CanDeliver lets an event with no ack and no
attempt in flight be delivered again.

What makes it true takes two parts, and either can break it: the worker must
answer an error when the handler raises (a framework that turns exceptions
into 200 breaks it), and the bus must push again after an error (a
subscription with retries off breaks it).
"""

from loyalty import user_path


def test_a_raise_gets_the_event_delivered_again(make_system):
    system = make_system()
    system.store.set(user_path("u1"), {"balance": 0})
    system.worker.inject("raise", at=1)  # the first store call of the next delivery raises

    system.orders.place("o1", "u1", 10)
    system.bus.wait_idle()

    [pushes] = system.bus.pushes("loyalty").values()
    assert [(d.n, d.outcome) for d in pushes] == [(1, "failed"), (2, "acked")]
