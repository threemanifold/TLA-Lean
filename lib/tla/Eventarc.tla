------------------------------ MODULE Eventarc ------------------------------
(***************************************************************************)
(* Eventarc delivery, as a library for handler specs.                      *)
(*                                                                         *)
(* What Eventarc (Pub/Sub push underneath) promises, and what it does not: *)
(*   - at-least-once: an event is delivered until a delivery is acked,     *)
(*     or until the retry budget runs out and the event is dropped; or,    *)
(*     with no budget, until acked however long it takes (RetryForever);   *)
(*   - no ordering between events;                                         *)
(*   - duplicates: rarely, an event is redelivered although a delivery     *)
(*     is still running or was already acked (knob Duplicates);            *)
(*   - deadline: a delivery that does not answer in time counts as failed  *)
(*     and is redelivered, while the old run may keep going (knob Zombies);*)
(*   - the worker can die at any point between two handler steps           *)
(*     (knob MaxCrashes).                                                  *)
(*                                                                         *)
(* One delivery is an "attempt". The library keeps every attempt in the    *)
(* sequence `attempts`, with the handler's program counter `pc` in it, so  *)
(* a handler spec only writes its steps. With RetryForever an attempt     *)
(* that is over and failed gives its slot to the next delivery of its      *)
(* event, so the state stays finite and endless retries show up as a       *)
(* cycle, which liveness checking can find.                                *)
(*                                                                         *)
(*                                                                         *)
(*   EXTENDS Eventarc                                                      *)
(*   Receive(e)  == Deliver(e, "read")  /\ UNCHANGED db                    *)
(*   Read(a)     == Step(a, "read", "write") /\ ...                        *)
(*   Write(a)    == Respond(a, "write", TRUE) /\ db' = ...                 *)
(*   Next == \/ \E e \in Events : Receive(e)                               *)
(*           \/ \E a \in AllAttemptIds : Read(a)                          *)
(*           \/ \E a \in AllAttemptIds : Write(a)                         *)
(*           \/ Environment(db)                                            *)
(*                                                                         *)
(* Every handler step must go through Step or Respond: they are what stop  *)
(* a crashed attempt from taking further steps.                            *)
(* Quantify steps over the constant AllAttemptIds, one disjunct per step:  *)
(* TLC then names each step in counterexamples.                           *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS
  Events,         \* the events published, each delivered at least once
  MaxDeliveries,  \* deliveries per event before it is dropped (retry budget, and the model's bound);
                  \* with RetryForever, the attempts of an event kept at once
  MaxCrashes,     \* attempts that may die mid-run, in total
  Duplicates,     \* may an event be redelivered while running or after ack?
  Zombies,        \* may a timed-out attempt keep running after its redelivery?
  RetryForever    \* no retry budget: a failed event is retried until acked

ASSUME /\ MaxDeliveries \in Nat \ {0}
       /\ MaxCrashes \in Nat
       /\ Duplicates \in BOOLEAN
       /\ Zombies \in BOOLEAN
       /\ RetryForever \in BOOLEAN

VARIABLES
  attempts,  \* Seq of [event, status, pc], one per delivery, in delivery order
             \* (with RetryForever, one per slot: see Deliver)
  crashes    \* crashes used so far

eventarcVars == <<attempts, crashes>>

(***************************************************************************)
(* Attempt status, as Eventarc sees it:                                    *)
(*   running  delivered, Eventarc waits for the answer                     *)
(*   zombie   timed out: Eventarc counts it failed, but it still runs      *)
(*   acked    answered success in time                                     *)
(*   failed   answered an error in time                                    *)
(*   late     a zombie that finished; its answer is ignored                *)
(*   dead     crashed mid-run; pc shows where                              *)
(***************************************************************************)
Status == {"running", "zombie", "acked", "failed", "late", "dead"}

AttemptIds    == 1..Len(attempts)
\* Every attempt id there can ever be. For fairness conditions, which need a fixed set.
MaxAttempts   == Cardinality(Events) * MaxDeliveries
AllAttemptIds == 1..MaxAttempts
AttemptsOf(e) == {a \in AttemptIds : attempts[a].event = e}
Deliveries(e) == Cardinality(AttemptsOf(e))

\* The attempt still executes handler steps.
Active(a)   == a \in AttemptIds /\ attempts[a].status \in {"running", "zombie"}
\* Eventarc is waiting on an attempt of e.
InFlight(e) == \E a \in AttemptsOf(e) : attempts[a].status = "running"
Acked(e)    == \E a \in AttemptsOf(e) : attempts[a].status = "acked"
\* Out of retries: Eventarc will never deliver e again, and nobody acked it.
Dropped(e)  == ~RetryForever /\ ~Acked(e) /\ ~InFlight(e) /\ Deliveries(e) = MaxDeliveries
\* Eventarc has its final answer for e (zombies of e may still be running).
Settled(e)  == Acked(e) \/ Dropped(e)

\* RetryForever: attempts of e that are over and failed; their slots can be reused.
Reusable(e) == {a \in AttemptsOf(e) : attempts[a].status \in {"failed", "late", "dead"}}

CanDeliver(e) ==
  /\ Deliveries(e) < MaxDeliveries \/ (RetryForever /\ Reusable(e) # {})
  /\ \/ Deliveries(e) = 0                  \* first delivery
     \/ ~Acked(e) /\ ~InFlight(e)          \* retry after a failure
     \/ Duplicates                         \* spurious redelivery

-----------------------------------------------------------------------------
(* Actions. Deliver, Step and Respond are for handler specs to build on;   *)
(* each leaves the handler's own variables for the caller to constrain.    *)

EventarcInit ==
  /\ attempts = <<>>
  /\ crashes = 0

\* A new attempt of e, starting at handler label pc0. It gets a new slot
\* while e has fewer than MaxDeliveries; after that (RetryForever only) the
\* lowest reusable slot of e, whose old attempt is forgotten.
Deliver(e, pc0) ==
  /\ CanDeliver(e)
  /\ LET new  == [event |-> e, status |-> "running", pc |-> pc0]
         slot == CHOOSE a \in Reusable(e) : \A b \in Reusable(e) : a <= b
     IN  attempts' = IF Deliveries(e) < MaxDeliveries THEN Append(attempts, new)
                     ELSE [attempts EXCEPT ![slot] = new]
  /\ UNCHANGED crashes

\* Attempt a moves from label `from` to label `to`.
Step(a, from, to) ==
  /\ Active(a)
  /\ attempts[a].pc = from
  /\ attempts' = [attempts EXCEPT ![a].pc = to]
  /\ UNCHANGED crashes

\* Attempt a, at label `from`, returns: success if ok, error otherwise.
Respond(a, from, ok) ==
  /\ Active(a)
  /\ attempts[a].pc = from
  /\ attempts' = [attempts EXCEPT
                    ![a].pc = "done",
                    ![a].status = IF @ = "zombie" THEN "late"
                                  ELSE IF ok THEN "acked" ELSE "failed"]
  /\ UNCHANGED crashes

Crash(a) ==
  /\ crashes < MaxCrashes
  /\ Active(a)
  /\ attempts' = [attempts EXCEPT ![a].status = "dead"]
  /\ crashes' = crashes + 1

Timeout(a) ==
  /\ Zombies
  /\ a \in AttemptIds
  /\ attempts[a].status = "running"
  /\ attempts' = [attempts EXCEPT ![a].status = "zombie"]
  /\ UNCHANGED crashes

\* The faults, for the handler spec's Next. hv: the handler's own variables.
Environment(hv) ==
  /\ \E a \in AttemptIds : Crash(a) \/ Timeout(a)
  /\ UNCHANGED hv

\* Nothing left to do: no attempt runs and no event can be delivered.
\* Handler specs use it for a terminating step, so TLC sees no deadlock.
Quiescent ==
  /\ \A a \in AttemptIds : ~Active(a)
  /\ \A e \in Events : ~CanDeliver(e)

-----------------------------------------------------------------------------
(* Properties of the library itself, checked by EventarcTest.tla.          *)

EventarcTypeOK ==
  /\ crashes \in 0..MaxCrashes
  /\ \A a \in AttemptIds :
       /\ attempts[a].event \in Events
       /\ attempts[a].status \in Status

\* Without Duplicates and Zombies, attempts of one event never overlap.
NoOverlapWithoutFaults ==
  (~Duplicates /\ ~Zombies) =>
    \A e \in Events : Cardinality({a \in AttemptsOf(e) : Active(a)}) <= 1

\* Without Duplicates, an acked event is never delivered again.
NoRedeliveryAfterAckWithoutDuplicates ==
  ~Duplicates =>
    \A a, b \in AttemptIds :
      (a < b /\ attempts[a].event = attempts[b].event) => attempts[a].status # "acked"

\* At most one attempt per event is acked: an ack ends the event's retries,
\* so a second ack can only come from a spurious duplicate.
OneAckWithoutDuplicates ==
  ~Duplicates =>
    \A e \in Events : Cardinality({a \in AttemptsOf(e) : attempts[a].status = "acked"}) <= 1

=============================================================================
