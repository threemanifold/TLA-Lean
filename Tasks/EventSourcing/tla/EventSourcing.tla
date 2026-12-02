---- MODULE EventSourcing ----
(***************************************************************************)
(* Event sourcing. Mirrors python/eventsourcing.py.                        *)
(*                                                                         *)
(* An event is a timestamp plus a partial record. Two stores are fed the   *)
(* same delivery stream:                                                   *)
(*   stateNaive  overwrites mentioned fields in arrival order (baseline)   *)
(*   stateLWW    keeps a timestamp per field and only accepts newer values *)
(*               (feature 1: per-field last-writer-wins)                   *)
(*                                                                         *)
(* Environment: at most one event per timestamp, and                       *)
(*   InOrder = TRUE   delivered in strictly increasing timestamp order     *)
(*   InOrder = FALSE  delivered in any order                               *)
(***************************************************************************)
EXTENDS Integers, Sequences

CONSTANT MaxTs            \* timestamps are 1..MaxTs
CONSTANT InOrder          \* the environment switch

Fields == {"a", "b"}
Values == 0..1

\* A partial record: a function from some subset of Fields to Values.
PartialRecords == UNION { [S -> Values] : S \in SUBSET Fields }
EmptyRecord == [f \in {} |-> 0]

Events == [ts : 1..MaxTs, fields : PartialRecords]

\* The LWW state stores a value and the timestamp it came from, per field.
Stamped == [val : Values, ts : 1..MaxTs]
LWWRecords == UNION { [S -> Stamped] : S \in SUBSET Fields }

\* python: apply(state, event). Overwrite mentioned fields, keep the rest.
Apply(state, e) ==
  [f \in (DOMAIN state) \cup (DOMAIN e.fields) |->
     IF f \in DOMAIN e.fields THEN e.fields[f] ELSE state[f]]

\* python: apply_lww(state, event). Per field, accept only a newer timestamp.
ApplyLWW(state, e) ==
  [f \in (DOMAIN state) \cup (DOMAIN e.fields) |->
     IF /\ f \in DOMAIN e.fields
        /\ (f \notin DOMAIN state \/ e.ts > state[f].ts)
     THEN [val |-> e.fields[f], ts |-> e.ts]
     ELSE state[f]]

RECURSIVE ReplayFrom(_, _)
ReplayFrom(state, log) ==
  IF log = <<>> THEN state
  ELSE ReplayFrom(Apply(state, Head(log)), Tail(log))
Replay(log) == ReplayFrom(EmptyRecord, log)

RECURSIVE ReplayLWWFrom(_, _)
ReplayLWWFrom(state, log) ==
  IF log = <<>> THEN state
  ELSE ReplayLWWFrom(ApplyLWW(state, Head(log)), Tail(log))
ReplayLWW(log) == ReplayLWWFrom(EmptyRecord, log)

VARIABLES
  log,         \* Seq(Events), arrival order, shared by both stores
  stateNaive,  \* baseline store
  stateLWW,    \* feature 1 store
  lastTs,      \* environment: timestamp of the last delivered event
  usedTs       \* environment: timestamps already delivered
vars == <<log, stateNaive, stateLWW, lastTs, usedTs>>

Init ==
  /\ log = <<>>
  /\ stateNaive = EmptyRecord
  /\ stateLWW = EmptyRecord
  /\ lastTs = 0
  /\ usedTs = {}

\* The environment. The first conjunct is the switch.
CanDeliver(e) ==
  /\ InOrder => e.ts > lastTs
  /\ e.ts \notin usedTs

\* One delivery, seen by both stores.
Deliver(e) ==
  /\ CanDeliver(e)
  /\ log' = Append(log, e)
  /\ stateNaive' = Apply(stateNaive, e)
  /\ stateLWW' = ApplyLWW(stateLWW, e)
  /\ lastTs' = e.ts
  /\ usedTs' = usedTs \cup {e.ts}

\* Nothing left to deliver. Stutter so TLC does not report a deadlock.
Done == (\A e \in Events : ~CanDeliver(e)) /\ UNCHANGED vars

Next == (\E e \in Events : Deliver(e)) \/ Done
Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
(* Properties.                                                              *)

TypeOK ==
  /\ log \in Seq(Events)
  /\ stateNaive \in PartialRecords
  /\ stateLWW \in LWWRecords
  /\ lastTs \in 0..MaxTs
  /\ usedTs \subseteq 1..MaxTs

\* Neither live state ever drifts from its replay of the log.
StateMatchesReplay ==
  /\ stateNaive = Replay(log)
  /\ stateLWW = ReplayLWW(log)

\* The environment really did deliver in order. Sanity check on the model;
\* only meaningful, and only checked, when InOrder = TRUE.
LogInOrder == \A i, j \in DOMAIN log : i < j => log[i].ts < log[j].ts

\* Every field in the state holds the value from the latest event that set it.
\* Parameterised on how to read a value out of the state.
LatestWinsFor(state, Val(_)) ==
  \A f \in DOMAIN state :
    \E i \in DOMAIN log :
      /\ f \in DOMAIN log[i].fields
      /\ Val(state[f]) = log[i].fields[f]
      /\ \A j \in DOMAIN log :
           f \in DOMAIN log[j].fields => log[j].ts <= log[i].ts

Id(x) == x
ValOf(x) == x.val
LatestWinsNaive == LatestWinsFor(stateNaive, Id)
LatestWinsLWW   == LatestWinsFor(stateLWW, ValOf)

\* Append-only: the old log is always a prefix of the new one.
IsPrefix(s, t) == Len(s) <= Len(t) /\ \A i \in DOMAIN s : s[i] = t[i]
AppendOnly == [][IsPrefix(log, log')]_vars
====
