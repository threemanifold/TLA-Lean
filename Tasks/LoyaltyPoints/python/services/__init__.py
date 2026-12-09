"""Running services, for tests against a real environment instead of the model's.

  bus.py     an at-least-once push bus, written from what Pub/Sub promises
  orders.py  the Orders service: stores a paid order, then publishes OrderPaid
  worker.py  the loyalty worker: the push endpoint that runs loyalty.py
  probe.py   a subscriber for tests: records what it was pushed, and what it saw
  system.py  all of them wired together

They talk JSON over real HTTP on localhost and share one in-memory store
(store.Store, the stand-in for Firestore). They run the same loyalty.py the
model describes, but none of the model's harness: nothing here may import
eventarc, sim, properties or hypothesis (assumptions/test_independence.py
checks), or the tests would inherit the assumptions they are meant to check.
They import loyalty and store as top-level modules: python/ must be on the
path, as it is for every test here.
"""
