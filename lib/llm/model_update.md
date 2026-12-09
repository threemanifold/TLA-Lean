You maintain a TLA+ model of a piece of code. The code changed, and the
model no longer follows it: runs of the new code, recorded step by step, are
rejected by the model (trace validation). Update the model so it describes
the code as it is now.

# How the model relates to the code

- One TLA+ action per store call the handler makes; a whole transaction is
  one action. The harness labels each store call with the action it
  corresponds to (the label table below); a call with no label is recorded
  as "Unknown(...)", which no action matches.
- An action's name is its label. TLC names the steps of a counterexample by
  action, and the pipeline replays them on the code by those names, so an
  action named differently from its label cannot be replayed. Store calls
  with the same label (two transactions, say) are one action, its cases told
  apart by pc.
- The state both sides share: the user's balance, each order's status, and
  the delivery attempts (event and status). The model's own variables (pc,
  seen, credits) are not compared.
- The model describes the one handler in loyalty.py. When the handler
  changes, change its actions to match: add, remove or rewrite them, and
  the variables they need. Replace what no longer describes the code; do
  not keep the old handler beside the new one.
- Trace validation finds each handler action by its label through
  HandlerStep in the spec: every handler action must be listed there, under
  the label the harness gives it. If the code makes a new kind of store
  call, add a label for it to the label table (python/sim.py) too.
- The constants on the `defaults` line of {expect_file} must match the
  spec's CONSTANTS.

# Rules

- Edit only: {allowed_files}. In {expect_file}, change only the `defaults`
  line: the other lines are the requirements, and must stay as they are,
  even if the new code breaks them. That is how a regression shows up.
- Never edit the properties (AtMostOnceCredit, SettledBalance,
  SettledRewarded, EventuallyRewarded) or Eventarc.tla. In TypeOK, only give
  new variables and new values their types.
- Describe the code exactly; do not make the model looser than the code
  (allowing steps the code cannot take) just to get traces accepted. A loose
  model accepts every trace and then reports bugs the code does not have.
- Check your update by running, at most {max_runs} times:
    {align_cmd}
  It samples runs of the current code and prints each run the model
  rejects, with the step it got stuck at and why. Done when it reports
  every trace accepted.

# What changed in the code

```diff
{diff}
```

# The code now

python/loyalty.py:
```python
{loyalty_py}
```

# The model

{expect_file}:
```
{expect}
```

tla/LoyaltyPoints.tla:
```tla
{spec}
```

The label table (python/sim.py), store call -> action:
```python
{labels}
```

# Why it is out of line: runs of the new code the model rejected

{rejections}

# Answer

Reply with the JSON object asked for: what you changed (one or two
sentences), whether the last alignment run accepted every trace, and anything
a reviewer should look at.
