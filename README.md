# TLA-Lean

An ongoing experiment in building a verification process for Python code. I
work on it as a side project at work; this repository holds only toy
examples.

## The idea

1. **State a property** your code must always satisfy.
2. **Check it with TLA+**: find the executions that violate it, and fix the
   code until none are left.
3. **Prove it with Lean**: show that the property holds in every case.

## In practice

Here is how this flow might look in a real application.

Requests in our application go through four stages: `REQUESTED`,
`PROCESSING`, `SUCCESS` and `FAILED`. We want to show that no request ever
gets stuck. More precisely: every request eventually reaches a terminal
state, `SUCCESS` or `FAILED`.

**Finding counterexamples with TLA+.** TLA+ is a formal specification
language. We describe our code and its environment in it, and TLC, the TLA+
model checker, searches for sequences of steps that leave a request stuck.

Say requests are handled by workers that listen to an event bus. The bus
delivers every event at least once: if a worker dies before it acknowledges
an event, the bus delivers the event again. The handler:

```python
def handle(db, event, process):
    if db.status(event.request_id) != "REQUESTED":
        return                                    # another worker has it
    db.set_status(event.request_id, "PROCESSING")
    ok = process(event)                           # the worker may die here
    db.set_status(event.request_id, "SUCCESS" if ok else "FAILED")
```

TLC finds this sequence. The first worker marks the request `PROCESSING`
and dies. The bus delivers the event again. The second worker sees
`PROCESSING`, assumes another worker is on it, and returns. Nobody ever
finishes the request: it stays in `PROCESSING` forever.

**Turning them into tests.** A counterexample like this can usually be
turned into an ordinary Python test, one that fails now and should pass:

```python
def test_redelivery_after_a_crash_finishes_the_request():
    db = FakeDB({"r1": "REQUESTED"})
    with pytest.raises(WorkerDied):
        handle(db, Event("r1"), process=die)          # first delivery: the worker dies
    handle(db, Event("r1"), process=succeed)          # the bus delivers the event again
    assert db.status("r1") in ("SUCCESS", "FAILED")   # fails: still PROCESSING
```

Then we open an issue in Jira or Linear that simply says: these tests fail,  
and they should pass. The developer who picks it up needs to know nothing  
about TLA+ to understand the problem and fix it. In fact a failing test is often  
clearer than a verbal description of the bug.

Once the fix is in, the TLA+ model is updated to match the new code, and TLC
runs again. We repeat this cycle until TLC finds no more counterexamples.

**The limits of TLA+.** TLC explores every transition the system can make,
within limits we choose: say, three requests and at most two redeliveries
each. So the property holds in every case TLC tried, but that is not a
general guarantee. For that we need Lean.

**Proving it with Lean.** Lean is a proof assistant: it helps us write
proofs of mathematical statements, and checks that they are correct. Our
property is a mathematical statement about a state machine. The state is the
status of each request; the code and its environment decide which
transitions are possible. The question: once no transition is left, is
every request in a terminal state?

Thanks to TLA+, we are now fairly confident that the property holds. So we
model the code once more, in Lean, and try to prove it. Once the proof goes
through, the limits of TLA+ no longer matter: every request reaches a
terminal state, in every case.

**Agents can do the work.** Every step above, from writing the TLA+ model and
the Python tests to finding the Lean proof, can be done by coding agents, and
they are getting better at it fast.

<details>
<summary>Some recent examples</summary>

- Harmonic's Aristotle translated the platform game Celeste Classic into
Lean and proved that a 2,843-frame speedrun is the fastest possible:
[2,843 Frames and Not One Less](https://www.harmonic.fun/news/celeste-classic-speedrun/).
- Claude proved, in the Rocq proof assistant, that 239 entry points of 123
open-source libraries never crash on any input up to 64 MB, and found bugs
along the way:
[LLMs are making formal software verification feasible at a much larger scale](https://www.anthropic.com/research/formal-verification).
- Microsoft Research had coding agents write a full-stack web app together  
with Verus proofs that its login logic meets its specification:  
[Formally verifying agent-written full-stack web apps with PDD Kit](https://www.microsoft.com/en-us/research/blog/formally-verifying-agent-written-full-stack-web-apps-with-pdd-kit/).

</details>

**The challenge: model drift.** Making this pipeline practical has its  
challenges, and the most important one is what I will be calling *model drift*. By  
model I mean the picture of the code and its environment that lives in  
TLA+ and Lean. The pipeline is only worth something while these models  
match reality. The environment stays more or less the same, but the code  
changes with every pull request, and its models must change with it.

This repository explores how to keep the models true to the code, and how
much of that upkeep can be automated.
