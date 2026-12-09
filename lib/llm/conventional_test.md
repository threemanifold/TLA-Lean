You write regression tests. A model checker (TLC) found a way the code below
breaks a property, and the run was replayed on the real code and confirmed:
the bug is real. It is already captured as a test that drives a scheduling
harness (the "counterexample test" below). Your job: decide whether an
ordinary test, the kind any developer writes, can reproduce the same bug
without that harness, and if so, write it.

# Decide

- "unit": a plain pytest test reproduces the bug deterministically with what
  the environment allows: calling the handler (several times, if events are
  redelivered), making a store call raise once (a crashed worker), or, when
  attempts must interleave, threads coordinated with Barrier/Event inside a
  wrapped store, so the interleaving is forced, never left to timing.
- "integration": the same against real infrastructure. Only if the
  environment says it is available.
- "none": no such test can reproduce it deterministically. Say what it would
  need.

Prefer the simplest test that reproduces the bug: repeated calls over error
injection over threads. Do not write a test whose outcome depends on timing
(no sleep-based races).

If the property says something eventually happens and the facts show a
loop, test the loop itself, not a lack of progress after N tries: bring the
store to where the loop starts, make the one call the loop repeats (e.g.
one more redelivery), and assert that this call makes progress. The test
fails exactly when the call ends in the error that gets it retried AND
leaves the store as it was before the call: a retried call that changes
nothing repeats forever. Never assert "still not done after N calls": N is
arbitrary, and slow is not stuck.

# Rules

- Write exactly one file: {target}. Write nothing else. For "none", write nothing.
- Imports: the code under test and the store ({allowed_modules}), pytest, and
  the standard library. Never import replay, sim, eventarc or properties:
  the point is a test independent of the harness.
- Call the public entry point named in the environment.
- Assert the property in plain terms (balances, statuses), with a message a
  developer understands. One test function, or a few small ones.
- The test must FAIL on the code as it is now (an AssertionError, not any
  other error) and PASS on the code before the change, which did not have
  the bug. Check both, at most {max_runs} runs in all:
    {run_buggy}
    {run_correct}
- A short docstring: what happens, in Eventarc terms, and the property.

# The property

{prop_name}, in TLA+ (the model, LoyaltyPoints.tla):
```tla
{prop_tla}
```
and in Python, on harness traces (meaning only; do not import it):
```python
{prop_python}
```

# The counterexample test (harness-driven, already generated)

```python
{cx_test}
```

Facts about this schedule, computed mechanically:
{facts}

# The code

loyalty.py:
```python
{loyalty_py}
```

store.py:
```python
{store_py}
```

# The environment

{environment}

# Answer

Reply with the JSON object asked for: decision, technique (one line: how the
test reproduces the bug, or for "none" what it would need) and reason (one or
two sentences).
