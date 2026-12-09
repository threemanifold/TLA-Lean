# What a conventional test may use (LoyaltyPoints)

Read by conventional_test.py and given to the agent that writes tests.

## unit (available)

- The code under test: `loyalty.handle_order_paid(store, OrderPaid(order_id))`,
  the public entry point. Call it, not helpers inside loyalty.py: the checks
  run the test on the code before the change too, whose helpers may differ.
- The in-memory store: `store.Store`, with `get`, `set`, `update`,
  `transaction()`, `Increment`, `NotFound`. Build the documents with
  `store.set`, using `loyalty.order_path`, `loyalty.user_path`, `loyalty.PAID`.
- pytest, `unittest.mock`, `threading` (Barrier, Event, Thread), and the rest of
  the standard library.

A worker crash cannot happen in-process; a store call that raises is the
usual stand-in (the handler has no try/except, so what it did before the
raise stays done, what comes after does not happen).

A handler that raises is asking the bus to redeliver
the event later; one that returns is acked. A redelivery is just another
call of the handler with the same event.

## integration (not available)

No Firestore emulator and no HTTP entry point in this repo yet. Do not
choose "integration".
