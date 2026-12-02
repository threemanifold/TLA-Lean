"""Property-based tests of the baseline. Sequential only: the environment
(delivery order, duplicates, loss) is the TLA+ spec's job.
"""

from hypothesis import given
from hypothesis import strategies as st

from eventsourcing import Event, LWWStore, Store, apply, replay, replay_lww

fields = st.dictionaries(st.sampled_from(["a", "b", "c"]), st.integers(0, 9), max_size=3)
events = st.builds(Event, ts=st.integers(0, 20), fields=fields)
logs = st.lists(events, max_size=10)


@given(logs)
def test_state_matches_replay(log):
    """TLA+: StateMatchesReplay. The live state never drifts from the log."""
    store = Store()
    for e in log:
        store.receive(e)
        assert store.state == replay(store.log)


@given(logs)
def test_log_is_append_only(log):
    """TLA+: AppendOnly. Receiving never modifies or reorders earlier entries."""
    store = Store()
    for e in log:
        before = list(store.log)
        store.receive(e)
        assert store.log[: len(before)] == before
        assert len(store.log) == len(before) + 1


@given(st.dictionaries(st.sampled_from(["a", "b", "c"]), st.integers()), events)
def test_apply_touches_only_mentioned_fields(state, e):
    after = apply(state, e)
    for k, v in after.items():
        assert v == e.fields.get(k, state.get(k))
    assert set(after) == set(state) | set(e.fields)


def test_in_order_delivery_gives_latest_values():
    """What the baseline is designed for: timestamp order in, latest wins."""
    store = Store()
    store.receive(Event(1, {"a": 1, "b": 1}))
    store.receive(Event(2, {"a": 2}))
    store.receive(Event(3, {"b": 3}))
    assert store.state == {"a": 2, "b": 3}


def test_baseline_is_order_dependent():
    """Documented limitation, to be attacked by the TLA+ spec in feature 1.
    Same two events, two arrival orders, two different final states."""
    e1 = Event(1, {"a": 1})
    e2 = Event(2, {"a": 2})
    assert replay([e1, e2]) != replay([e2, e1])


# ---------------------------------------------------------------------------
# Feature 1: LWW store. TLA+: OutOfOrder.cfg.

# Events with distinct timestamps, in any order.
distinct_ts_logs = st.lists(st.integers(0, 20), unique=True, max_size=8).flatmap(
    lambda tss: st.tuples(*(st.builds(Event, ts=st.just(t), fields=fields) for t in tss))
).map(list)


@given(distinct_ts_logs)
def test_lww_state_matches_replay(log):
    """TLA+: StateMatchesReplay, LWW half."""
    store = LWWStore()
    for e in log:
        store.receive(e)
        assert store.state == replay_lww(store.log)


@given(distinct_ts_logs)
def test_lww_latest_wins_in_any_order(log):
    """TLA+: LatestWinsLWW. Each field holds the value of the max-ts event that set it."""
    store = LWWStore()
    for e in log:
        store.receive(e)
    for f, v in store.values().items():
        setters = [e for e in log if f in e.fields]
        latest = max(setters, key=lambda e: e.ts)
        assert v == latest.fields[f]


@given(distinct_ts_logs, st.randoms())
def test_lww_converges(log, rnd):
    """Two replicas, same events, different arrival orders, same state.
    Not checked by TLC directly; follows from LatestWinsLWW. Lean will prove it."""
    shuffled = list(log)
    rnd.shuffle(shuffled)
    assert replay_lww(log) == replay_lww(shuffled)


def test_lww_fixes_the_tlc_trace():
    """The exact counterexample from Q_OutOfOrder_Naive.cfg."""
    e2 = Event(2, {"a": 0})
    e1 = Event(1, {"a": 1})
    naive, lww = Store(), LWWStore()
    for e in (e2, e1):
        naive.receive(e)
        lww.receive(e)
    assert naive.state == {"a": 1}      # wrong: older event won
    assert lww.values() == {"a": 0}     # right: newer event won
