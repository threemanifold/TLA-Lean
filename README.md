# TLA-Lean

A pipeline for verifying properties of real code, run in CI:

1. **Check** with TLA+. Model the code and its environment (at-least-once
   delivery, crashes, duplicates), and let TLC search for counterexamples.
2. **Prove** with Lean. Once TLC finds none, prove the same properties for
   all inputs.

Today the TLA+ half runs on every push and pull request
(`.github/workflows/tla.yml`): each spec is checked against its `.expect`
file, known violations are reported as warnings, and anything unexpected
fails the build. The Lean half comes next.

- `lib/tla/`: reusable models (`Eventarc.tla`) and the check runner
- `Tasks/`: worked examples. `Tasks/LoyaltyPoints` is the CI example: set
  `VARIANT` in `python/loyalty.py` to `naive`, `check_status` or
  `read_then_write` and the check fails; `transactional` passes.
