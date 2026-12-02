# Wire

Two people, two accounts, wire transfers between them.

## Property

**No overdrafts.** Starting from any initial balances, after any sequence of
transfers, no account is ever negative.

Stated four ways, all of which must agree:

| Form | Where | What it buys you |
|---|---|---|
| Hypothesis test | `python/test_wire.py` | runs the real Python on random inputs |
| TLA+ invariant | `tla/wire.tla`, `tla/wire.cfg` | exhaustive check for balances 1..10, amounts 1..5, 2 interleaved transfers |
| Lean theorem | `lean/Wire.lean` | proof for all balances and all non-negative amounts, one atomic transfer at a time |
| This sentence | `README.md` | the thing the other three are supposed to mean |

A bonus property, **money is conserved**, is tested and proved but not
model-checked. Adding it to the TLA+ spec is an exercise.

## Flow

1. `python/wire.py` is the code. Written first, as production would be.
2. `tla/wire.tla` is the model. TLC either finds a counterexample or does not.
   A counterexample means the code is wrong or the property is too strong;
   decide which, fix it, re-run. Do not start proving until TLC is clean.
3. `lean/Wire.lean` is the proof. It proves the property about a Lean copy of
   the code, so keep `transfer` in the two files structurally identical.

## Run

From the repo root:

```sh
pytest Tasks/Wire/python                                        # Hypothesis
(cd Tasks/Wire/tla && java -jar ../../../tla2tools.jar -config wire.cfg wire.tla)   # TLC
lean Tasks/Wire/lean/Wire.lean                                  # Lean
```

Lean prints `depends on axioms: [propext, Quot.sound]`. If `sorryAx` appears
in that list, something is unproven.

## Status

- Hypothesis: 3 passed, 1 expected failure (negative amounts)
- Lean: proven, no `sorry`
- TLC: **invariant violated**. Trace, with `pc` showing where each of the two transfers is:

```
State 1  acct = [alice |-> 1, bob |-> 1]   both: from alice to bob, amount 1   pc = <<Check, Check>>
State 2  acct = [alice |-> 1, bob |-> 1]   transfer 2 passes Check             pc = <<Check, Withdraw>>
State 3  acct = [alice |-> 1, bob |-> 1]   transfer 1 passes Check             pc = <<Withdraw, Withdraw>>
State 4  acct = [alice |-> 0, bob |-> 1]   transfer 2 withdraws                pc = <<Withdraw, Deposit>>
State 5  acct = [alice |-> -1, bob |-> 1]  transfer 1 withdraws               pc = <<Deposit, Deposit>>
```

Both transfers check the balance before either withdraws. This is the
classic check-then-act race, and it is why the three checks disagree:
the Python and Lean `transfer` is atomic, so the race cannot happen there.

So the property as stated is **unprovable for the interleaved system**.
Per the flow, decide which to fix before proving anything further:

- fix the code: make Check and Withdraw one atomic step, in `python/wire.py`
  (and in the spec by merging the `Check:` and `Withdraw:` labels), or
- weaken the property: only claim no overdrafts for a single transfer.

The Lean proof currently proves the weaker claim. The honest next step is
to fix the code, re-run TLC until clean, then extend the Lean model to
interleaved steps so it proves the same thing TLC checked.

## Known gap

The TLA+ spec interleaves two transfers at the Check / Withdraw / Deposit
granularity. The Python and Lean treat a transfer as atomic. Modelling the
interleaving in Lean is the next exercise, and it is where the proof gets
genuinely harder than the model check.
