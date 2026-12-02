---- MODULE step6_except ----
\* GOAL:   Fix: one step, updates applied in order with EXCEPT.
\* LESSON: @ is the current value and EXCEPT updates apply left to right, so the deposit sees the withdrawal. Both invariants hold.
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
  CheckAndWithdrawAndDeposit:
    if acct[from] >= amnt then
      acct := [acct EXCEPT ![from] = @ - amnt, ![to] = @ + amnt];
    end if;
end process;
end algorithm; *)
\* BEGIN TRANSLATION (chksum(pcal) = "58e3c43f" /\ chksum(tla) = "8fc7a3e3")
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
        /\ pc = [self \in ProcSet |-> "CheckAndWithdrawAndDeposit"]

CheckAndWithdrawAndDeposit(self) == /\ pc[self] = "CheckAndWithdrawAndDeposit"
                                    /\ IF acct[from[self]] >= amnt[self]
                                          THEN /\ acct' = [acct EXCEPT ![from[self]] = @ - amnt[self], ![to[self]] = @ + amnt[self]]
                                          ELSE /\ TRUE
                                               /\ acct' = acct
                                    /\ pc' = [pc EXCEPT ![self] = "Done"]
                                    /\ UNCHANGED << total_0, amnt, from, to >>

wire(self) == CheckAndWithdrawAndDeposit(self)

(* Allow infinite stuttering to prevent deadlock on termination. *)
Terminating == /\ \A self \in ProcSet: pc[self] = "Done"
               /\ UNCHANGED vars

Next == (\E self \in 1..NumTransfers: wire(self))
           \/ Terminating

Spec == Init /\ [][Next]_vars

Termination == <>(\A self \in ProcSet: pc[self] = "Done")

\* END TRANSLATION 
====
