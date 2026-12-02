--------------------------- MODULE LoyaltyPoints ---------------------------
(***************************************************************************)
(* Loyalty points on OrderPaid: python/loyalty.py, handle_order_paid.      *)
(*                                                                         *)
(* One event per order, delivered by Eventarc (lib/tla/Eventarc.tla).     *)
(* All orders belong to one user, so credits for different orders land   *)
(* on the same balance.                                                   *)
(*                                                                         *)
(* The code has four variants, picked by VARIANT in loyalty.py; CI passes *)
(* that value in as the constant Variant. One action per store call:      *)
(*                                                                         *)
(*   naive            Read -> Credit (increment) -> Mark -> Return        *)
(*   check_status     Read (skip to Return if REWARDED) -> Credit -> Mark *)
(*                    -> Return                                           *)
(*   read_then_write  Read -> ReadBalance -> Credit (old + points) -> Mark *)
(*                    -> Return                                           *)
(*   transactional    Txn (read, credit, mark, all or nothing) -> Return  *)
(*                                                                         *)
(* A crash can fall between any two of them. If loyalty.py gains, loses   *)
(* or reorders a store call, this spec must follow.                       *)
(***************************************************************************)
EXTENDS Eventarc

\* An OrderPaid event is identified by its order.
Orders == Events

CONSTANTS
  Points,   \* points per order; every order is worth the same
  Variant   \* which handler: VARIANT in python/loyalty.py

Variants == {"naive", "check_status", "read_then_write", "transactional"}
ASSUME Points \in Nat \ {0}
ASSUME Variant \in Variants

VARIABLES
  balance,  \* users/u1.balance
  status,   \* orders/<o>.status
  credits,  \* ghost: how many times each order was credited. Not in the store;
            \* the balance alone cannot say which order was credited twice.
  seen      \* per attempt: the balance it read (read_then_write only)

handlerVars == <<balance, status, credits, seen>>
vars        == <<attempts, crashes, balance, status, credits, seen>>

OrderOf(a) == attempts[a].event

Init ==
  /\ EventarcInit
  /\ balance = 0
  /\ status = [o \in Orders |-> "PAID"]
  /\ credits = [o \in Orders |-> 0]
  /\ seen = [a \in AllAttemptIds |-> 0]

-----------------------------------------------------------------------------
(* The handler. *)

Receive(o) ==
  /\ Deliver(o, IF Variant = "transactional" THEN "txn" ELSE "read")
  /\ UNCHANGED handlerVars

\* Read the order. Only check_status looks at what it read.
Read(a) ==
  /\ Step(a, "read",
          CASE Variant = "naive"           -> "credit"
            [] Variant = "read_then_write" -> "balance"
            [] Variant = "check_status"    ->
                 IF status[OrderOf(a)] = "REWARDED" THEN "return" ELSE "credit")
  /\ UNCHANGED handlerVars

\* read_then_write: read the user's balance.
ReadBalance(a) ==
  /\ Step(a, "balance", "credit")
  /\ seen' = [seen EXCEPT ![a] = balance]
  /\ UNCHANGED <<balance, status, credits>>

\* Credit the user: an atomic increment, or (read_then_write) the balance
\* read earlier plus the points.
Credit(a) ==
  /\ Step(a, "credit", "mark")
  /\ balance' = IF Variant = "read_then_write" THEN seen[a] + Points ELSE balance + Points
  /\ credits' = [credits EXCEPT ![OrderOf(a)] = @ + 1]
  /\ UNCHANGED <<status, seen>>

\* Mark the order rewarded.
Mark(a) ==
  /\ Step(a, "mark", "return")
  /\ status' = [status EXCEPT ![OrderOf(a)] = "REWARDED"]
  /\ UNCHANGED <<balance, credits, seen>>

\* transactional: read, credit and mark in one serializable transaction.
Txn(a) ==
  /\ Step(a, "txn", "return")
  /\ IF status[OrderOf(a)] = "PAID"
       THEN /\ balance' = balance + Points
            /\ credits' = [credits EXCEPT ![OrderOf(a)] = @ + 1]
            /\ status' = [status EXCEPT ![OrderOf(a)] = "REWARDED"]
       ELSE UNCHANGED <<balance, credits, status>>
  /\ UNCHANGED seen

\* Return normally: Eventarc acks.
Return(a) == Respond(a, "return", TRUE) /\ UNCHANGED handlerVars

Done == Quiescent /\ UNCHANGED vars

Next ==
  \/ \E o \in Orders : Receive(o)
  \* One disjunct per step, over a constant set, so TLC names each step in traces.
  \/ \E a \in AllAttemptIds : Read(a)
  \/ \E a \in AllAttemptIds : ReadBalance(a)
  \/ \E a \in AllAttemptIds : Credit(a)
  \/ \E a \in AllAttemptIds : Mark(a)
  \/ \E a \in AllAttemptIds : Txn(a)
  \/ \E a \in AllAttemptIds : Return(a)
  \/ Environment(handlerVars)
  \/ Done

Spec == Init /\ [][Next]_vars

FairSpec ==
  /\ Spec
  /\ \A o \in Orders : WF_vars(Receive(o))
  /\ \A a \in AllAttemptIds :
       /\ WF_vars(Read(a)) /\ WF_vars(ReadBalance(a)) /\ WF_vars(Credit(a))
       /\ WF_vars(Mark(a)) /\ WF_vars(Txn(a)) /\ WF_vars(Return(a))

-----------------------------------------------------------------------------
(* Properties. *)

TypeOK ==
  /\ EventarcTypeOK
  /\ balance \in Nat
  /\ status \in [Orders -> {"PAID", "REWARDED"}]
  /\ credits \in [Orders -> Nat]
  /\ seen \in [AllAttemptIds -> Nat]

Rewarded == {o \in Orders : status[o] = "REWARDED"}

\* No order is credited twice. The headline property.
AtMostOnceCredit == \A o \in Orders : credits[o] <= 1

\* At rest, the balance pays for exactly the rewarded orders: nothing
\* credited twice, nothing lost, nothing credited without being marked.
\* ("At rest" because between Credit and Mark it is false by design.)
SettledBalance == Quiescent => balance = Points * Cardinality(Rewarded)

\* At rest, every order is rewarded, unless Eventarc gave up on its event.
\* The safety form of "every order is eventually rewarded"; it is the same
\* property because every behaviour of this finite model ends at rest.
SettledRewarded == Quiescent => \A o \in Orders : o \in Rewarded \/ Dropped(o)

\* Liveness, for nightly runs: the same, without assuming the model stops.
EventuallyRewarded == \A o \in Orders : <>(o \in Rewarded \/ Dropped(o))

=============================================================================
