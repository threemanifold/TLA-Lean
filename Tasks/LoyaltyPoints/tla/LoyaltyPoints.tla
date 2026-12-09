--------------------------- MODULE LoyaltyPoints ---------------------------
(***************************************************************************)
(* Loyalty points on OrderPaid: python/loyalty.py, handle_order_paid.      *)
(*                                                                         *)
(* One event per order, delivered by Eventarc (lib/tla/Eventarc.tla).     *)
(* All orders belong to one user, so credits for different orders land   *)
(* on the same balance.                                                   *)
(*                                                                         *)
(* The handler, one action per store call:                               *)
(*                                                                         *)
(*   Txn (read, credit, mark, all or nothing) -> Return                    *)
(*                                                                         *)
(* A crash can fall between any two of them. If loyalty.py gains, loses   *)
(* or reorders a store call, this spec must follow, and HandlerStep must  *)
(* name every handler action by the label python/sim.py gives it.         *)
(*                                                                         *)
(* Orders come from the Orders service (python/services/orders.py): it    *)
(* stores the order, then publishes its OrderPaid. Placing says how:      *)
(*   given               every order is stored and published before       *)
(*                       anything else happens. Not modeled but assumed:  *)
(*                       A1 and A4 in python/assumptions. Checks the      *)
(*                       handler alone; trace validation runs with it.    *)
(*   store_then_publish  what orders.py does                              *)
(*   publish_then_store  the same two steps, the other way round          *)
(* The Orders service can die between its two steps (MaxOrderCrashes);   *)
(* a publish call that fails stops it there too.                          *)
(***************************************************************************)
EXTENDS Eventarc

\* An OrderPaid event is identified by its order.
Orders == Events

CONSTANTS
  Points,          \* points per order; every order is worth the same
  Placing,         \* how orders are placed: see above
  MaxOrderCrashes  \* how many times the Orders service may die mid-order, in total

Placings == {"given", "store_then_publish", "publish_then_store"}
ASSUME Points \in Nat \ {0}
ASSUME Placing \in Placings
ASSUME MaxOrderCrashes \in Nat

VARIABLES
  balance,       \* users/u1.balance
  status,        \* orders/<o>.status: PAID or REWARDED; NONE while there is no
                 \* such document
  credits,       \* ghost: how many times each order was credited. Not in the store;
                 \* the balance alone cannot say which order was credited twice.
  published,     \* the orders whose OrderPaid the Orders service has published
  placing,       \* per order, how far the Orders service got with it:
                 \* "start", "middle" (one step taken), "done", "dead"
  orderCrashes   \* times the Orders service died so far

handlerVars == <<balance, status, credits>>
orderVars   == <<published, placing, orderCrashes>>
vars        == <<attempts, crashes, balance, status, credits, published, placing, orderCrashes>>

OrderOf(a) == attempts[a].event

Init ==
  /\ EventarcInit
  /\ balance = 0
  /\ status = [o \in Orders |-> IF Placing = "given" THEN "PAID" ELSE "NONE"]
  /\ credits = [o \in Orders |-> 0]
  /\ published = IF Placing = "given" THEN Orders ELSE {}
  /\ placing = [o \in Orders |-> IF Placing = "given" THEN "done" ELSE "start"]
  /\ orderCrashes = 0

-----------------------------------------------------------------------------
(* The Orders service, for each order: two steps, in the order Placing   *)
(* says. With Placing = "given" both are taken before Init.               *)

FirstStep  == IF Placing = "publish_then_store" THEN "publish" ELSE "store"
SecondStep == IF Placing = "publish_then_store" THEN "store" ELSE "publish"

\* The Orders service takes step `kind` for order o, if that is its next step.
PlaceStep(o, kind) ==
  \/ placing[o] = "start"  /\ FirstStep = kind  /\ placing' = [placing EXCEPT ![o] = "middle"]
  \/ placing[o] = "middle" /\ SecondStep = kind /\ placing' = [placing EXCEPT ![o] = "done"]

\* Store the order as PAID.
StoreOrder(o) ==
  /\ PlaceStep(o, "store")
  /\ status' = [status EXCEPT ![o] = "PAID"]
  /\ UNCHANGED <<eventarcVars, balance, credits, published, orderCrashes>>

\* Publish its OrderPaid: from now on the bus can deliver it.
PublishOrder(o) ==
  /\ PlaceStep(o, "publish")
  /\ published' = published \cup {o}
  /\ UNCHANGED <<eventarcVars, handlerVars, orderCrashes>>

\* The Orders service dies between the two steps, and never takes the second.
OrdersCrash(o) ==
  /\ orderCrashes < MaxOrderCrashes
  /\ placing[o] = "middle"
  /\ placing' = [placing EXCEPT ![o] = "dead"]
  /\ orderCrashes' = orderCrashes + 1
  /\ UNCHANGED <<eventarcVars, handlerVars, published>>

-----------------------------------------------------------------------------
(* The handler. *)

\* The bus delivers only what was published.
Receive(o) ==
  /\ o \in published
  /\ Deliver(o, "txn")
  /\ UNCHANGED <<handlerVars, orderVars>>

\* Read, credit and mark in one serializable transaction: a PAID order is
\* credited and marked REWARDED; an unknown or rewarded one is left alone.
Txn(a) ==
  /\ Step(a, "txn", "return")
  /\ IF status[OrderOf(a)] = "PAID"
       THEN /\ balance' = balance + Points
            /\ credits' = [credits EXCEPT ![OrderOf(a)] = @ + 1]
            /\ status' = [status EXCEPT ![OrderOf(a)] = "REWARDED"]
       ELSE UNCHANGED <<balance, credits, status>>
  /\ UNCHANGED orderVars

\* Return normally: Eventarc acks.
Return(a) == Respond(a, "return", TRUE) /\ UNCHANGED <<handlerVars, orderVars>>

\* The handler's actions by the labels python/sim.py gives them, for trace
\* validation (LoyaltyPointsTrace.tla). Every handler action must be here.
HandlerStep(label, a) ==
  CASE label = "Txn"    -> Txn(a)
    [] label = "Return" -> Return(a)
    [] OTHER            -> FALSE

\* Nothing left to do: the Orders service is through with every order (done
\* or dead), no attempt runs, and no published event can be delivered.
\* Eventarc's Quiescent, but over published events only; the same with
\* Placing = "given".
AtRest ==
  /\ \A o \in Orders : placing[o] \in {"done", "dead"}
  /\ \A a \in AttemptIds : ~Active(a)
  /\ \A o \in published : ~CanDeliver(o)

Done == AtRest /\ UNCHANGED vars

Next ==
  \/ \E o \in Orders : Receive(o)
  \* One disjunct per step, over a constant set, so TLC names each step in traces.
  \/ \E a \in AllAttemptIds : Txn(a)
  \/ \E a \in AllAttemptIds : Return(a)
  \/ Environment(<<handlerVars, orderVars>>)
  \/ \E o \in Orders : StoreOrder(o)
  \/ \E o \in Orders : PublishOrder(o)
  \/ \E o \in Orders : OrdersCrash(o)
  \/ Done

Spec == Init /\ [][Next]_vars

FairSpec ==
  /\ Spec
  /\ \A o \in Orders : WF_vars(Receive(o)) /\ WF_vars(StoreOrder(o)) /\ WF_vars(PublishOrder(o))
  /\ \A a \in AllAttemptIds :
       WF_vars(Txn(a)) /\ WF_vars(Return(a))

-----------------------------------------------------------------------------
(* Properties. *)

TypeOK ==
  /\ EventarcTypeOK
  /\ balance \in Nat
  /\ status \in [Orders -> {"NONE", "PAID", "REWARDED"}]
  /\ credits \in [Orders -> Nat]
  /\ published \subseteq Orders
  /\ placing \in [Orders -> {"start", "middle", "done", "dead"}]
  /\ orderCrashes \in 0..MaxOrderCrashes

\* Orders that exist: the Orders service stored them.
Placed   == {o \in Orders : status[o] # "NONE"}
Rewarded == {o \in Orders : status[o] = "REWARDED"}

\* No order is credited twice. The headline property.
AtMostOnceCredit == \A o \in Orders : credits[o] <= 1

\* At rest, the balance pays for exactly the rewarded orders: nothing
\* credited twice, nothing lost, nothing credited without being marked.
\* ("At rest" because a handler that credits and marks in separate steps
\* breaks it in between by design.)
SettledBalance == AtRest => balance = Points * Cardinality(Rewarded)

\* At rest, every order placed is rewarded, unless Eventarc gave up on its
\* event. The safety form of "every order is eventually rewarded"; it is the
\* same property when every behaviour ends at rest, i.e. without RetryForever.
SettledRewarded == AtRest => \A o \in Placed : o \in Rewarded \/ Dropped(o)

\* Liveness: the same, without assuming the model stops. With RetryForever
\* nothing is dropped and a behaviour can go on forever (a cycle), which
\* only this form can see.
EventuallyRewarded == \A o \in Orders : (o \in Placed) ~> (o \in Rewarded \/ Dropped(o))

=============================================================================
