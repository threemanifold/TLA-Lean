"""Property tests of loyalty.py under the Eventarc harness (lib/python/eventarc.py).

Hypothesis picks the schedule: deliveries, interleavings, crashes, timeouts.
The handler is the code under test, loyalty.handle_order_paid.
"""

from hypothesis import HealthCheck, given, settings
from properties import violations
from sim import format_trace, run, traces, Config, ORDERS

relaxed = settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])


@relaxed
@given(traces())
def test_properties(trace):
    """Every TLA+ property with a Python version (properties.py), on every run."""
    assert not violations(trace), format_trace(trace)


def test_crash_after_commit_is_recorded_step_by_step():
    """The harness itself: one scripted run, the worker dying after its
    transaction committed; the redelivery finds the order rewarded."""
    script = iter([("deliver", "o1"), ("step", 1), ("crash", 1),
                   ("deliver", "o1"), ("step", 2), ("step", 2)])
    config = Config(events=ORDERS[:1], max_deliveries=2, max_crashes=1, duplicates=False, zombies=False)
    trace = run(config, lambda moves: next(script))
    assert [(s["action"], s["attempt"]) for s in trace["steps"]] == [
        ("Receive", 1), ("Txn", 1), ("Crash", 1),
        ("Receive", 2), ("Txn", 2), ("Return", 2),
    ]
    end = trace["steps"][-1]["state"]
    assert end["balance"] == 1
    assert end["status"] == {"o1": "REWARDED"}
    assert end["attempts"] == [["o1", "dead"], ["o1", "acked"]]
    assert violations(trace) == []
