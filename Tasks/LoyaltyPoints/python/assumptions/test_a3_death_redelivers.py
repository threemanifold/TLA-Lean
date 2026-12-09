"""A3: a worker that dies mid-delivery gets the event delivered again.

Where the model relies on it: Crash(a) in lib/tla/Eventarc.tla makes the
attempt "dead", which CanDeliver treats like "failed": the event can be
delivered again. The model lets Eventarc know at once; a real bus learns it
from the dropped connection, or only when the ack deadline passes.

What makes it true: the bus counts a push with no answer as failed.
"""

from loyalty import user_path


def test_a_death_gets_the_event_delivered_again(make_system):
    system = make_system()
    system.store.set(user_path("u1"), {"balance": 0})
    system.worker.inject("die", at=1)  # the worker hangs up before its first store call

    system.orders.place("o1", "u1", 10)
    system.bus.wait_idle()

    [pushes] = system.bus.pushes("loyalty").values()
    assert [(d.n, d.outcome) for d in pushes] == [(1, "hung up"), (2, "acked")]
