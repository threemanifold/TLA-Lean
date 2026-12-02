---- MODULE EventSourcing ----
(***************************************************************************)
(* Two event-sourcing systems fed the same delivery stream:                *)
(*   system 1  appends every received message (the basic system)           *)
(*   system 2  discards a message that is "latest" and matches the         *)
(*             previous latest message's content (the new feature)         *)
(* The environment picks any message, in any order, any number of times,   *)
(* up to MaxDeliveries deliveries in total.                                *)
(***************************************************************************)
EXTENDS Integers, Sequences, FiniteSets

CONSTANT MaxDeliveries

\* Three distinct messages. Two share content on purpose, so the model can
\* show what the dedup rule does to a genuinely repeated event.
Messages == {
  [ts |-> 1, content |-> "a"],
  [ts |-> 2, content |-> "a"],
  [ts |-> 3, content |-> "b"]
}

\* Application state is the sequence of applied contents. Apply is a
\* mathematical function, so "same log => same state" holds by definition
\* and needs no separate check.
InitialState == <<>>
Apply(state, m) == Append(state, m.content)

VARIABLES
  delivered,      \* how many deliveries the environment has made
  log1, state1,   \* basic system
  log2, state2    \* dedup system
vars == <<delivered, log1, state1, log2, state2>>

Range(seq) == {seq[i] : i \in DOMAIN seq}

RECURSIVE ReplayFrom(_, _)
ReplayFrom(state, log) ==
  IF log = <<>> THEN state
  ELSE ReplayFrom(Apply(state, Head(log)), Tail(log))
Replay(log) == ReplayFrom(InitialState, log)

\* Previous latest message: maximal timestamp, ties go to the most recently
\* appended one (the largest index).
LatestIndex(log) ==
  CHOOSE i \in DOMAIN log :
    \A j \in DOMAIN log :
      log[j].ts < log[i].ts \/ (log[j].ts = log[i].ts /\ j <= i)
Latest(log) == log[LatestIndex(log)]

ShouldDiscard(log, m) ==
  /\ log # <<>>
  /\ LET p == Latest(log) IN m.ts >= p.ts /\ m.content = p.content

Init ==
  /\ delivered = 0
  /\ log1 = <<>> /\ state1 = InitialState
  /\ log2 = <<>> /\ state2 = InitialState

\* One atomic receive, seen by both systems.
Receive(m) ==
  /\ delivered < MaxDeliveries
  /\ delivered' = delivered + 1
  /\ log1' = Append(log1, m)
  /\ state1' = Apply(state1, m)
  /\ IF ShouldDiscard(log2, m)
       THEN UNCHANGED <<log2, state2>>
       ELSE /\ log2' = Append(log2, m)
            /\ state2' = Apply(state2, m)

\* Stutter once the delivery budget is spent, so TLC does not call it a deadlock.
Done == delivered = MaxDeliveries /\ UNCHANGED vars

Next == (\E m \in Messages : Receive(m)) \/ Done
Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
(* Properties expected to hold. Checked by EventSourcing.cfg.               *)

TypeOK ==
  /\ delivered \in 0..MaxDeliveries
  /\ log1 \in Seq(Messages)
  /\ log2 \in Seq(Messages)
  /\ Range(log2) \subseteq Range(log1)

\* Append-only, nothing modified or reordered: the old log is a prefix of the new one.
IsPrefix(s, t) == Len(s) <= Len(t) /\ \A i \in DOMAIN s : s[i] = t[i]
AppendOnly == [][IsPrefix(log1, log1') /\ IsPrefix(log2, log2')]_vars

\* The live state always equals a replay of the log.
StateMatchesReplay == state1 = Replay(log1) /\ state2 = Replay(log2)

\* System 2's log is exactly what you get by running the dedup rule over
\* system 1's log offline. Ties the online decision to an offline definition.
RECURSIVE DedupFrom(_, _)
DedupFrom(acc, rest) ==
  IF rest = <<>> THEN acc
  ELSE DedupFrom(
         IF ShouldDiscard(acc, Head(rest)) THEN acc ELSE Append(acc, Head(rest)),
         Tail(rest))
Dedup(log) == DedupFrom(<<>>, log)
Log2IsDedupOfLog1 == log2 = Dedup(log1)

\* A discard only ever drops a message whose content matches the previous latest.
OnlyMatchingDiscarded ==
  [][ (Len(log1') > Len(log1) /\ Len(log2') = Len(log2))
        => log1'[Len(log1')].content = Latest(log2).content ]_vars

-----------------------------------------------------------------------------
(* Design questions. Each is expected to FAIL; the trace is the answer.     *)

\* Q_LostMessage.cfg: can the dedup rule drop a genuinely distinct message?
EveryDeliveredMessageKept == \A m \in Range(log1) : m \in Range(log2)

\* Q_DuplicateKept.cfg: can an older redelivered copy survive as a duplicate?
NoDuplicatesInLog2 == \A i, j \in DOMAIN log2 : log2[i] = log2[j] => i = j
====
