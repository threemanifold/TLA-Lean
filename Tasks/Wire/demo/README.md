# Wire demo

A step-by-step replay of `../EXPERIMENTS.md` (experiments 1–6) with TLC.

```sh
./demo.sh        # all six steps, pausing between them
./demo.sh 4      # start at step 4
./demo.sh 4 4    # only step 4
```

| Step | Change | TLC |
|---|---|---|
| 1 | Check / Withdraw / Deposit as three labels | NoOverdrafts violated: both pass Check, both withdraw |
| 2 | merge Withdraw + Deposit | still violated: wrong gap |
| 3 | merge Check + Withdraw | passes |
| 4 | add MoneyConservation | violated: money in flight between steps |
| 5 | one step with `\|\|` | violated: self-transfer creates money |
| 6 | one step with `EXCEPT ... @` | both pass |

Each `stepN_*.tla` is a complete spec you can edit live. `demo.sh` re-translates
the PlusCal before every run, so audience suggestions just work. The diff it
shows covers the algorithm only; step 4 also adds `SumOver` above it.

## Break the Bank (the app)

`app/break-the-bank.html` is a step-through page for presenting: per step, a
Python sketch and the PlusCal with changes highlighted, the invariants, and
TLC's verdict with its counterexample. All traces and state counts are baked
in from the step files:

```sh
python3 -I app/export.py    # re-run TLC on every step and rebuild the app
```

Edit `app/template.html`, never the generated `break-the-bank.html`.
