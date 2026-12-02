# Wire: experiment log

Reproducible sequence of changes to `tla/wire.tla`, what TLC said, and what
it taught. Each step changes only the PlusCal body or the config. Run from
`Tasks/Wire/tla`:

```sh
java -cp ../../../tla2tools.jar pcal.trans wire.tla        # re-translate after every edit
java -jar ../../../tla2tools.jar -config wire.cfg wire.tla  # model check
```

Drop `-workers auto` for reproducible traces. Delete `states/` and `wire.old` freely.

Property under test throughout: **NoOverdrafts**, every balance stays ≥ 0.
From experiment 4 on, also **MoneyConservation**, total balance never changes.

---

## 1. Baseline: three atomic steps

```
Check:    if acct[from] >= amnt then
Withdraw:   acct[from] := acct[from] - amnt;
Deposit:    acct[to]   := acct[to]   + amnt;
          end if;
```
Config: `INVARIANT NoOverdrafts`

**Result:** violated, depth 5.
Both processes pass `Check` on the same balance, then both withdraw.
`pc = <<"Withdraw", "Withdraw">>` is the race, visible one state before the
balance goes negative.

**Lesson:** a label boundary is a point where another process can run.
Three labels means two interruption points per transfer.

---

## 2. Wrong fix: merge Withdraw and Deposit

```
Check:    if acct[from] >= amnt then
Withdraw:   acct[from] := acct[from] - amnt ||
            acct[to]   := acct[to]   + amnt;
          end if;
```
(`||` is required: two assignments to one variable in one step cannot use `;`.)

**Result:** still violated, depth 5. The self-transfer trace disappears but
the alice-to-bob trace remains.

**Lesson:** the race lives in the gap between Check and Withdraw. Closing a
different gap removes one trace and the shortest counterexample shifts to
the next one. Intuition about which fix works is unreliable; run it.

---

## 3. Right fix: merge Check and Withdraw

```
CheckAndWithdraw:
    if acct[from] >= amnt then
        acct[from] := acct[from] - amnt;
      Deposit:
        acct[to] := acct[to] + amnt;
    end if;
```

**Result:** no error.

**Lesson:** this is one Firestore transaction (or one lock) around the read
and the debit. Individual atomic reads and writes are not enough; the
transaction boundary is the label boundary.

---

## 4. Add conservation

Above the algorithm:
```
RECURSIVE SumOver(_, _)
SumOver(f, S) ==
  IF S = {} THEN 0
  ELSE LET x == CHOOSE x \in S : TRUE
       IN  f[x] + SumOver(f, S \ {x})
```
Variables: `total_0 = SumOver(acct, People);` (note `=`, not `==`, and one
`define` block only).
Define: `MoneyConservation == total_0 = SumOver(acct, People)`
Config: add `INVARIANT MoneyConservation`

**Result:** violated, depth 2. After `CheckAndWithdraw` and before
`Deposit`, the total is short by `amnt`.

**Lesson:** money in flight between two steps. Invisible to NoOverdrafts,
which is why a second invariant was needed.

---

## 5. Merge all three with `||`

```
CheckAndWithdrawAndDeposit:
    if acct[from] >= amnt then
        acct[from] := acct[from] - amnt ||
        acct[to]   := acct[to]   + amnt;
    end if;
```

**Result:** MoneyConservation violated, depth 2. Self-transfer of 1 from
balance 1 yields balance 2. Money is created.

**Lesson:** `||` is simultaneous assignment. Both right-hand sides read the
old state, and when `from = to` the second write overwrites the first.
This is not a concurrency bug; it happens inside one atomic step and would
survive into a Firestore transaction written the same way.

---

## 6. Sequential update inside one step

```
CheckAndWithdrawAndDeposit:
    if acct[from] >= amnt then
        acct := [acct EXCEPT ![from] = @ - amnt, ![to] = @ + amnt];
    end if;
```

**Result:** both invariants pass. Depth 3, about 150k distinct states.

**Lesson:** `@` inside `EXCEPT` means the current value at that key, and
updates apply left to right, so the deposit sees the withdrawal. Depth
dropped from 5 to 3 because fewer labels means fewer interleavings.

---

## 7. Lean: what the proof demanded

`lean/Wire.lean`, run with `lean Tasks/Wire/lean/Wire.lean` from the root.
Both single-step theorems hold for the step-6 `transfer`.

Generalising `Init` and `Next` from the TLA+ bounds (balances 1..10,
amounts 1..5) to the unbounded case: the proof uses only `acct p ≥ 0` in
`Init` and `amt ≥ 0` in `Next`. Upper bounds removed; proof unchanged.

**Result:** removing `amt ≥ 0` leaves the `step` case stuck.

**Lesson:** the function's signature (`amt: int` in Python, `Int` in Lean)
admits negative amounts, and a negative transfer is an unchecked withdrawal
from `dst`. TLA+ hid this with `amnt \in 1..5`; the tests hid it with their
ranges. The proof could not. **Open:** push `amt > 0` into `transfer` in
all three copies so the precondition is enforced rather than assumed.

---

## Reading TLC output

- **states generated / distinct / on queue:** successors computed
  (with duplicates) / unique states / found but unexplored when TLC stopped.
  Queue is non-zero only when stopped at a violation.
- **depth:** longest behaviour explored, in states. Breadth-first, so the
  reported counterexample is a shortest one.
- **fingerprint collision probability:** TLC stores 64-bit hashes, not
  states. The number is the chance it wrongly skipped a state. Around 1e-9
  here; "no error" is a probabilistic claim, which is one reason the Lean
  step exists.
- **trace `pc`:** the next label each process will run, not the last one it
  finished.
