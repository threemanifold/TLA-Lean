---- MODULE EventSourcingLWW ----
(***************************************************************************)
(* Same two systems as EventSourcing, but the application state is a       *)
(* "main version": one value per field, and a message overwrites a field   *)
(* only when its timestamp is at least that of the field's current writer  *)
(* (per-field last-writer-wins by timestamp; equal timestamps go to the    *)
(* later delivery, matching the "previous latest" tie rule).               *)
(***************************************************************************)
EXTENDS Integers, Sequences, FiniteSets

CONSTANTS MaxDeliveries, MaxTs

Fields == {"x", "y"}
Values == {"a", "b"}

\* A message writes a nonempty subset of the fields.
Contents == UNION { [S -> Values] : S \in (SUBSET Fields) \ {{}} }
Messages == { [ts |-> t, content |-> c] : t \in 1..MaxTs, c \in Contents }

NoValue == "none"
InitialState == [f \in Fields |-> [val |-> NoValue, ts |-> 0]]

Apply(state, m) ==
  [f \in Fields |->
     IF f \in DOMAIN m.content /\ m.ts >= state[f].ts
       THEN [val |-> m.content[f], ts |-> m.ts]
       ELSE state[f]]

VARIABLES delivered, log1, state1, log2, state2
vars == <<delivered, log1, state1, log2, state2>>

Range(seq) == {seq[i] : i \in DOMAIN seq}

RECURSIVE ReplayFrom(_, _)
ReplayFrom(state, log) ==
  IF log = <<>> THEN state
  ELSE ReplayFrom(Apply(state, Head(log)), Tail(log))
Replay(log) == ReplayFrom(InitialState, log)

\* Previous latest message: maximal timestamp, ties to the most recently appended.
LatestIndex(log) ==
  CHOOSE i \in DOMAIN log :
    \A j \in DOMAIN log :
      log[j].ts < log[i].ts \/ (log[j].ts = log[i].ts /\ j <= i)
Latest(log) == log[LatestIndex(log)]

\* The optimization: drop a latest message whose content matches the previous latest.
ShouldDiscard(log, m) ==
  /\ log # <<>>
  /\ LET p == Latest(log) IN m.ts >= p.ts /\ m.content = p.content

Init ==
  /\ delivered = 0
  /\ log1 = <<>> /\ state1 = InitialState
  /\ log2 = <<>> /\ state2 = InitialState

Receive(m) ==
  /\ delivered < MaxDeliveries
  /\ delivered' = delivered + 1
  /\ log1' = Append(log1, m)
  /\ state1' = Apply(state1, m)
  /\ IF ShouldDiscard(log2, m)
       THEN UNCHANGED <<log2, state2>>
       ELSE /\ log2' = Append(log2, m)
            /\ state2' = Apply(state2, m)

Done == delivered = MaxDeliveries /\ UNCHANGED vars

Next == (\E m \in Messages : Receive(m)) \/ Done
Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
(* Expected to hold. Checked by EventSourcingLWW.cfg.                       *)

TypeOK ==
  /\ delivered \in 0..MaxDeliveries
  /\ log1 \in Seq(Messages) /\ log2 \in Seq(Messages)
  /\ Range(log2) \subseteq Range(log1)

IsPrefix(s, t) == Len(s) <= Len(t) /\ \A i \in DOMAIN s : s[i] = t[i]
AppendOnly == [][IsPrefix(log1, log1') /\ IsPrefix(log2, log2')]_vars

StateMatchesReplay == state1 = Replay(log1) /\ state2 = Replay(log2)

RECURSIVE DedupFrom(_, _)
DedupFrom(acc, rest) ==
  IF rest = <<>> THEN acc
  ELSE DedupFrom(
         IF ShouldDiscard(acc, Head(rest)) THEN acc ELSE Append(acc, Head(rest)),
         Tail(rest))
Dedup(log) == DedupFrom(<<>>, log)
Log2IsDedupOfLog1 == log2 = Dedup(log1)

OnlyMatchingDiscarded ==
  [][ (Len(log1') > Len(log1) /\ Len(log2') = Len(log2))
        => log1'[Len(log1')].content = Latest(log2).content ]_vars

\* Each field shows the value written by the newest message in the log that
\* touches it. True of each system against its own log.
Writers(log, f) == { i \in DOMAIN log : f \in DOMAIN log[i].content }
BestWriter(log, f) ==
  CHOOSE i \in Writers(log, f) :
    \A j \in Writers(log, f) :
      log[j].ts < log[i].ts \/ (log[j].ts = log[i].ts /\ j <= i)
LatestWriterWins(log, state) ==
  \A f \in Fields :
    IF Writers(log, f) = {}
      THEN state[f].val = NoValue
      ELSE state[f].val = log[BestWriter(log, f)].content[f]
LatestWins == LatestWriterWins(log1, state1) /\ LatestWriterWins(log2, state2)

-----------------------------------------------------------------------------
(* The question. Checked by Q_FeaturePreservesState.cfg; expected to FAIL.  *)

\* Does the optimization leave the main version unchanged? Compare values
\* only; the per-field timestamps are allowed to differ.
FieldValues(state) == [f \in Fields |-> state[f].val]
FeaturePreservesState == FieldValues(state2) = FieldValues(state1)
\* Q_DistinctTimestamps.cfg: is there a counterexample with no repeated timestamp?
AllTimestampsDistinct == \A i, j \in DOMAIN log1 : log1[i].ts = log1[j].ts => i = j
DistinctTsFeaturePreservesState == AllTimestampsDistinct => FeaturePreservesState
====
