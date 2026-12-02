---------------------------- MODULE EventarcTest ----------------------------
(***************************************************************************)
(* Unit test for Eventarc.tla: the smallest handler that uses it.          *)
(* Each attempt does one side effect, then answers.                        *)
(*   AlwaysOk = TRUE   the handler always answers success                  *)
(*   AlwaysOk = FALSE  it may answer an error                              *)
(* Expected results per knob setting are in test.sh.                       *)
(***************************************************************************)
EXTENDS Eventarc

CONSTANT AlwaysOk
ASSUME AlwaysOk \in BOOLEAN

VARIABLE effects  \* side effects done per event, by any attempt
vars == <<attempts, crashes, effects>>

Init == EventarcInit /\ effects = [e \in Events |-> 0]

Receive(e) == Deliver(e, "work") /\ UNCHANGED effects

Work(a) ==
  /\ Step(a, "work", "answer")
  /\ effects' = [effects EXCEPT ![attempts[a].event] = @ + 1]

Answer(a) ==
  /\ \E ok \in IF AlwaysOk THEN {TRUE} ELSE BOOLEAN : Respond(a, "answer", ok)
  /\ UNCHANGED effects

Done == Quiescent /\ UNCHANGED vars

Next ==
  \/ \E e \in Events : Receive(e)
  \/ \E a \in AllAttemptIds : Work(a)
  \/ \E a \in AllAttemptIds : Answer(a)
  \/ Environment(effects)
  \/ Done

Spec == Init /\ [][Next]_vars

\* Eventarc retries and the handler makes progress. Crashes and timeouts
\* are not fair: they may happen, never must.
FairSpec ==
  /\ Spec
  /\ \A e \in Events : WF_vars(Receive(e))
  /\ \A a \in AllAttemptIds : WF_vars(Work(a)) /\ WF_vars(Answer(a))

TypeOK == EventarcTypeOK /\ effects \in [Events -> Nat]

-----------------------------------------------------------------------------
(* Liveness. *)

EverySettles == \A e \in Events : <>Settled(e)
EveryAcked   == \A e \in Events : <>Acked(e)

(* Reachability. Each is expected to be VIOLATED under some knobs: the     *)
(* violation is the witness that the library can produce that behaviour.  *)

Q_NoOverlap      == \A e \in Events : Cardinality({a \in AttemptsOf(e) : Active(a)}) <= 1
Q_EffectOnce     == \A e \in Events : effects[e] <= 1
Q_NoDrop         == \A e \in Events : ~Dropped(e)
Q_NoAckAfterAck  == \A e \in Events : Cardinality({a \in AttemptsOf(e) : attempts[a].status = "acked"}) <= 1
Q_NoLateAnswer   == \A a \in AttemptIds : attempts[a].status # "late"

=============================================================================
