---- MODULE Job ----
EXTENDS Naturals

CONSTANT MaxAttempts

VARIABLES status, attempts
vars == <<status, attempts>>

Terminal == {"SUCCESS", "FAILURE"}

Init == status = "REQUESTED" /\ attempts = 0

Start    == status = "REQUESTED"  /\ status' = "PROCESSING" /\ UNCHANGED attempts
Succeed  == status = "PROCESSING" /\ status' = "SUCCESS"    /\ UNCHANGED attempts
FailHard == status = "PROCESSING" /\ status' = "FAILURE"    /\ UNCHANGED attempts
FailRetryable ==
    /\ status = "PROCESSING"
    /\ attempts < MaxAttempts
    /\ attempts' = attempts + 1
    /\ status' = "REQUESTED"

\* Uncomment this action and add it to Next to see a counterexample trace
\* for NoRegression.
\* Reset == status = "FAILURE" /\ status' = "REQUESTED" /\ UNCHANGED attempts

Next == Start \/ Succeed \/ FailHard \/ FailRetryable
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK ==
    /\ status \in {"REQUESTED", "PROCESSING", "SUCCESS", "FAILURE"}
    /\ attempts \in 0..MaxAttempts

NoRegression == [][status \in Terminal => status' = status]_vars
EventuallyTerminal == <>(status \in Terminal)
====
