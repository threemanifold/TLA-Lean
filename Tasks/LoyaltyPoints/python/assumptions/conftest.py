# Assumption tests: does the running system do what the model takes for
# granted? (README, "keeping the model true to the system".) Each test file
# names one assumption and the lines of the spec that rely on it, and runs
# against services/, never the model's harness.
#
#   A1  an order is stored before its event is delivered   Init
#   A2  a handler that raises gets the event redelivered   Respond(a, _, FALSE), CanDeliver
#   A3  a worker that dies gets the event redelivered      Crash, CanDeliver
#   A4  every published event is eventually delivered      FairSpec: WF_vars(Receive(o))
#   A5  a transaction is serializable                      Txn as one action
#
# A5 has no test: the store is still our own stand-in (store.Store), so a test
# would only check the stand-in. It needs the Firestore emulator.
#
# The assumptions are about the environment, not the handler, so these tests
# must pass whatever the handler does.
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # python/: loyalty, store, services

from services.system import System  # noqa: E402


@pytest.fixture
def make_system():
    """make_system(**bus_options) -> a running System, closed after the test."""
    systems = []

    def make(**bus_options):
        systems.append(System(**bus_options))
        return systems[-1]

    yield make
    for s in systems:
        s.close()
