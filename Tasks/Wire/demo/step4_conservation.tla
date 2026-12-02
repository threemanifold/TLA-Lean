---- MODULE step4_conservation ----
\* GOAL:   No overdrafts is solved. New invariant: total money never changes.
\* LESSON: Money in flight. Between CheckAndWithdraw and Deposit the total is short; NoOverdrafts could never see it.
EXTENDS TLC, Integers

People == {"alice", "bob"}
Money == 1..10
NumTransfers == 2

\* sum of f[x] over x \in S
RECURSIVE SumOver(_, _)
SumOver(f, S) ==
  IF S = {} THEN 0
  ELSE LET x == CHOOSE x \in S : TRUE
       IN  f[x] + SumOver(f, S \ {x})

(* --algorithm wire
variables
  acct \in [People -> Money];
  total_0 = SumOver(acct, People);

define
  NoOverdrafts ==
    \A p \in People:
      acct[p] >= 0

  MoneyConservation ==
    total_0 = SumOver(acct, People)
end define;

process wire \in 1..NumTransfers
variable
  amnt \in 1..5;
  from \in People;
  to \in People
begin
  CheckAndWithdraw:
    if acct[from] >= amnt then
      acct[from] := acct[from] - amnt;
      Deposit:
        acct[to] := acct[to] + amnt;
    end if;
end process;
end algorithm; *)
\* BEGIN TRANSLATION (chksum(pcal) = "1a9ff909" /\ chksum(tla) = "f80b93e7")
VARIABLES acct, total_0, pc

(* define statement *)
NoOverdrafts ==
  \A p \in People:
    acct[p] >= 0

MoneyConservation ==
  total_0 = SumOver(acct, People)

VARIABLES amnt, from, to

vars == << acct, total_0, pc, amnt, from, to >>

ProcSet == (1..NumTransfers)

Init == (* Global variables *)
        /\ acct \in [People -> Money]
        /\ total_0 = SumOver(acct, People)
        (* Process wire *)
        /\ amnt \in [1..NumTransfers -> 1..5]
        /\ from \in [1..NumTransfers -> People]
        /\ to \in [1..NumTransfers -> People]
        /\ pc = [self \in ProcSet |-> "CheckAndWithdraw"]

CheckAndWithdraw(self) == /\ pc[self] = "CheckAndWithdraw"
                          /\ IF acct[from[self]] >= amnt[self]
                                THEN /\ acct' = [acct EXCEPT ![from[self]] = acct[from[self]] - amnt[self]]
                                     /\ pc' = [pc EXCEPT ![self] = "Deposit"]
                                ELSE /\ pc' = [pc EXCEPT ![self] = "Done"]
                                     /\ acct' = acct
                          /\ UNCHANGED << total_0, amnt, from, to >>

Deposit(self) == /\ pc[self] = "Deposit"
                 /\ acct' = [acct EXCEPT ![to[self]] = acct[to[self]] + amnt[self]]
                 /\ pc' = [pc EXCEPT ![self] = "Done"]
                 /\ UNCHANGED << total_0, amnt, from, to >>

wire(self) == CheckAndWithdraw(self) \/ Deposit(self)

(* Allow infinite stuttering to prevent deadlock on termination. *)
Terminating == /\ \A self \in ProcSet: pc[self] = "Done"
               /\ UNCHANGED vars

Next == (\E self \in 1..NumTransfers: wire(self))
           \/ Terminating

Spec == Init /\ [][Next]_vars

Termination == <>(\A self \in ProcSet: pc[self] = "Done")

\* END TRANSLATION 
====
