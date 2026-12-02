"""Property-based tests of wire.py. The weakest of the three checks, but the
only one that runs the actual Python. Ranges match wire.tla:
  Init:  acct[p] in 1..10
  Next:  amt in 1..5, src and dst in People
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from wire import PEOPLE, Accounts, no_overdrafts, total, transfer

people = st.sampled_from(PEOPLE)
init_accounts = st.fixed_dictionaries({p: st.integers(1, 10) for p in PEOPLE})
any_accounts = st.fixed_dictionaries({p: st.integers(0, 50) for p in PEOPLE})
amount = st.integers(1, 5)


@given(any_accounts, people, people, st.integers(0, 50))
def test_transfer_preserves_no_overdrafts(acct: Accounts, src, dst, amt):
    """Lean: transfer_preserves_NoOverdrafts. One step, any non-negative amount."""
    assert no_overdrafts(acct)
    assert no_overdrafts(transfer(acct, src, dst, amt))


@given(any_accounts, people, people, st.integers(-50, 50))
def test_transfer_conserves_money(acct: Accounts, src, dst, amt):
    """Lean: transfer_conserves_money. Holds even for src == dst and amt < 0."""
    assert total(transfer(acct, src, dst, amt)) == total(acct)


@settings(max_examples=500)
@given(init_accounts, st.lists(st.tuples(people, people, amount), max_size=20))
def test_no_overdrafts_along_every_trace(acct: Accounts, steps):
    """Lean: always_NoOverdrafts. TLA+: INVARIANT NoOverdrafts.
    Start in Init, apply any sequence of Next steps, invariant holds throughout."""
    assert no_overdrafts(acct)
    for src, dst, amt in steps:
        acct = transfer(acct, src, dst, amt)
        assert no_overdrafts(acct)


@pytest.mark.xfail(strict=True, reason="negative amounts break the invariant; the Lean theorem needs amt >= 0 for the same reason")
@given(any_accounts, people, people, st.integers(-50, -1))
def test_negative_amount_breaks_invariant(acct: Accounts, src, dst, amt):
    assert no_overdrafts(transfer(acct, src, dst, amt))
