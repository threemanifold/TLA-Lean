# TLA-Lean

An ongoing experiment in building a verification process for Python code. I
work on it as a side project at work; this repository holds only toy
examples.

## The idea

1. **State a property** your code must always satisfy.
2. **Check it with TLA+**: find the executions that violate it, and fix the
   code until none are left.
3. **Prove it with Lean**: show that the property holds in every case.

## A practical example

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
<summary>Recent examples of software verification</summary>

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

## Fighting model drift

Of course, an agent can update the TLA+ and Lean models after every pull
request. But just as an agent that changes code needs tests to check its work
against, an agent that changes models needs something to ground its work: a
way to tell whether the new model still describes the code. With reliable
feedback, the agent can spot its own mistakes and correct them, and the
models it ends up with are far better.

Let's focus on TLA+ for now.

**A model of the environment in Python.** Our TLA+ model describes two
things: our code and its environment. In the example above, these are the
handler and the event bus that delivers every event at least once. To check
the model against the code, we need one more piece: the environment, written
in Python. It is a small simulation that plays the event bus and runs the
real handler inside it.

<details>
<summary>The event bus in Python</summary>

```python
class AtLeastOnceBus:
    """The event bus: it delivers an event again until a worker acknowledges it.

    It runs the real handler one database call at a time, so a worker can die
    between any two calls."""

    def __init__(self, db, requests, max_crashes):
        self.db = db
        self.unacked = set(requests)    # events not acknowledged yet
        self.workers = {}               # worker id -> a paused run of handle()
        self.crashes, self.max_crashes = 0, max_crashes

    def moves(self):
        """Everything that may happen next."""
        busy = {w.request_id for w in self.workers.values()}
        moves = [("step", w) for w in self.workers]
        moves += [("deliver", r) for r in self.unacked - busy]
        if self.crashes < self.max_crashes:
            moves += [("crash", w) for w in self.workers]
        return moves

    def apply(self, move):
        kind, arg = move
        if kind == "deliver":           # a new worker picks up the event
            w = self.new_worker_id()
            self.workers[w] = paused_run(handle, self.db, Event(arg), process=succeed)
        elif kind == "step":            # the worker makes its next database call
            if self.workers[arg].step() == "returned":
                self.unacked.discard(self.workers.pop(arg).request_id)
        elif kind == "crash":           # the worker dies; its event stays unacknowledged
            del self.workers[arg]
            self.crashes += 1

    ...
```

</details>

This may look like extra work, but the environment hardly ever changes. A
managed event bus such as Google's Eventarc keeps the same delivery
guarantees for years, so its model is easy to maintain. The hard part is the
model of the code, which changes with every pull request. On the Python side,
though, there is nothing to model: the code is already Python, and the
simulation runs it as it is.

**Replaying traces.** With both sides in place, we can compare them through
traces. A trace is one run of the system, written down step by step: each
move (a delivery, a step of a worker, a crash) and the state it leads to.

TLC can produce as many traces of the TLA+ model as we like, and we replay
each one in the Python simulation. If every replay goes through exactly the
same states as in TLA+, the model of the code does not invent behaviors the
code doesn't have. In the other direction, the simulation produces traces of
its own, by picking random moves, and we replay those in TLA+. If TLA+ accepts
all of them, the model is not missing behaviors the code does have. The more
traces we replay, the more confident we can be.

**An example.** Say a pull request touched the handler, and an agent updated
the TLA+ model to match. The new model contains one mistake, which the replay
is about to find.

<details>
<summary>The TLA+ model</summary>

```tla
---- MODULE Requests ----
EXTENDS Naturals, Sequences
CONSTANTS Requests, MaxCrashes

VARIABLES status,    \* request -> "REQUESTED", "PROCESSING", "SUCCESS" or "FAILED"
          workers,   \* worker id -> [req |-> request, pc |-> its next step]
          unacked,   \* requests whose event has not been acknowledged
          crashes

Init == /\ status  = [r \in Requests |-> "REQUESTED"]
        /\ workers = << >>
        /\ unacked = Requests
        /\ crashes = 0

\* ---- the environment: an event bus that delivers at least once ----

Live(w) == workers[w].pc \in {"check", "mark", "finish"}

Deliver(r) ==             \* a new worker gets the event, unless one has it
    /\ r \in unacked
    /\ \A w \in DOMAIN workers : workers[w].req = r => ~Live(w)
    /\ workers' = Append(workers, [req |-> r, pc |-> "check"])
    /\ UNCHANGED <<status, unacked, crashes>>

Crash(w) ==               \* the worker dies; its event stays unacknowledged
    /\ Live(w)
    /\ crashes < MaxCrashes
    /\ workers' = [workers EXCEPT ![w].pc = "dead"]
    /\ crashes' = crashes + 1
    /\ UNCHANGED <<status, unacked>>

\* ---- the code: handle(), one database call per step ----

Return(w) ==              \* handle() returns and the event is acknowledged
    /\ workers' = [workers EXCEPT ![w].pc = "done"]
    /\ unacked' = unacked \ {workers[w].req}

Check(w) ==               \* db.status(r)
    LET r == workers[w].req IN
    /\ workers[w].pc = "check"
    /\ IF status[r] \in {"REQUESTED", "PROCESSING"}
          THEN /\ workers' = [workers EXCEPT ![w].pc = "mark"]
               /\ UNCHANGED unacked
          ELSE Return(w)
    /\ UNCHANGED <<status, crashes>>

Mark(w) ==                \* db.set_status(r, "PROCESSING")
    LET r == workers[w].req IN
    /\ workers[w].pc = "mark"
    /\ status' = [status EXCEPT ![r] = "PROCESSING"]
    /\ workers' = [workers EXCEPT ![w].pc = "finish"]
    /\ UNCHANGED <<unacked, crashes>>

Finish(w) ==              \* db.set_status(r, "SUCCESS")
    LET r == workers[w].req IN
    /\ workers[w].pc = "finish"
    /\ status' = [status EXCEPT ![r] = "SUCCESS"]
    /\ Return(w)
    /\ UNCHANGED crashes

Next == \/ \E r \in Requests : Deliver(r)
        \/ \E w \in DOMAIN workers : Crash(w) \/ Check(w) \/ Mark(w) \/ Finish(w)

Spec == Init /\ [][Next]_<<status, workers, unacked, crashes>>

\* once nothing can happen any more, every request is finished
NoneStuck == ~ENABLED Next => \A r \in Requests : status[r] \in {"SUCCESS", "FAILED"}
====
```

</details>

Here is one of the traces TLC produces:

```
1  Deliver("r1")   worker 1 gets the event       r1: REQUESTED
2  Check(1)        reads REQUESTED, goes on
3  Mark(1)                                       r1: PROCESSING
4  Crash(1)        r1 stays unacknowledged
5  Deliver("r1")   worker 2 gets the event
6  Check(2)        reads PROCESSING, goes on
7  Mark(2)                                       r1: PROCESSING
8  Finish(2)       r1 acknowledged               r1: SUCCESS
```

Replayed in the Python simulation, it goes like this:

```
1  deliver("r1")   worker 1 starts handle()
2  step(1)         db.status("r1") returns "REQUESTED"
3  step(1)         db.set_status("r1", "PROCESSING")
4  crash(1)        worker 1 dies
5  deliver("r1")   worker 2 starts handle()
6  step(2)         db.status("r1") returns "PROCESSING"; handle() returns,
                   r1 acknowledged

The traces disagree after step 6, Check(2):
  TLA+     worker 2 is about to mark r1 PROCESSING; r1 is not acknowledged
  Python   worker 2 has returned; r1 is acknowledged
```

A disagreement like this means the model of the code is wrong somewhere, and
it says precisely where. That is feedback an agent can act on. From the
report above, it can conclude:

> In the code, `handle` goes on only when the status is `REQUESTED`; on
> `PROCESSING` it returns, and the event is acknowledged. The model's `Check`
> also goes on from `PROCESSING`. Fix: in `Check`, go on to `Mark` only when
> `status[r] = "REQUESTED"`.

The mistake was not harmless. In the wrong model, a redelivered event always
gets its request finished, so TLC reports that no request ever gets stuck:
the bug from the practical example above disappears. With the fix, TLC finds
the stuck request again.
