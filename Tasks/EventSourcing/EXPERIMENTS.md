# EventSourcing: experiment log

One property per round, stated as a Hypothesis test, a TLA+ invariant and a
Lean theorem. Run from the repo root:

```sh
pytest Tasks/EventSourcing/python
(cd Tasks/EventSourcing/tla && java -jar ../../../tla2tools.jar -config <name>.cfg EventSourcing.tla)
(cd Tasks/EventSourcing/lean && lake build)
```

Plain TLA+, no PlusCal, so there is no translation step. Lean is a lake
package: `EventSourcing/Baseline.lean` holds the shared definitions and the
baseline proofs, each feature is a module that imports it.

Tags: `es-1-baseline`, `es-2-out-of-order`.

---

## 1. Baseline: in-order delivery

**System.** An event is a timestamp plus a partial record. The store appends
each delivered event to a log and overwrites the mentioned fields in a live
state. Events are applied in arrival order.

**Environment.** Strictly increasing timestamps, enforced by the guard
`e.ts > lastTs` in `Deliver`. One line; feature 1 removes it.

**Properties.**

| | Python | TLA+ | Lean |
|---|---|---|---|
| state = replay(log) | `test_state_matches_replay` | `StateMatchesReplay` | `always_StateMatchesReplay` |
| log is append-only | `test_log_is_append_only` | `AppendOnly` (PROPERTY) | implicit: `Next` only appends |
| log timestamps increase | | `LogInOrder` | `always_LogInOrder` |
| each field holds the latest value | `test_in_order_delivery_gives_latest_values` | `LatestWins` | `always_LatestWins` |

**TLC result:** no error. `MaxTs = 3`, fields `{a, b}`, values `0..1`:
1000 distinct states, depth 4, which is exactly the number of strictly
increasing event sequences, so the instance is explored exhaustively.

**Lean result:** all three proved for any field type, any value type, any
timestamps, any number of deliveries. No `DecidableEq` needed because
`apply` only looks fields up, never compares them. One helper invariant,
`LogBounded` (every log timestamp ≤ `lastTs`), which TLC never needed but
the induction cannot do without. Same move as `InFlightNonneg` in Wire.

**Known limitation**, documented by `test_baseline_is_order_dependent`:
the same events in a different arrival order give a different state.
`LatestWins` holds only because arrival order and timestamp order coincide.

---

## 2. Feature 1: out-of-order delivery, last-writer-wins

**Environment change.** `CONSTANT InOrder` switches the guard
`e.ts > lastTs` on or off. A new `usedTs` set keeps "one event per
timestamp", which the ordering guard used to imply. `Done` became
"no event passes `CanDeliver`", after the first attempt (`usedTs = 1..MaxTs`)
deadlocked under in-order delivery when timestamp 3 was delivered first.

**Bug.** `Q_OutOfOrder_Naive.cfg` (`InOrder = FALSE`): `LatestWinsNaive`
violated, depth 3. Event `ts = 2` sets `a`, then event `ts = 1` overwrites
it. `StateMatchesReplay` still holds: the store faithfully applied what it
received, in the wrong order.

**Fix.** Last-writer-wins (LWW) per field: the state stores a value plus
the timestamp it came from, and `ApplyLWW` accepts a value only if its
timestamp is strictly greater. Both stores stay in the spec, fed by the
same deliveries, so every trace shows them side by side.

**Properties.**

| | Python | TLA+ | Lean |
|---|---|---|---|
| naive is order-dependent | `test_baseline_is_order_dependent`, `test_lww_fixes_the_tlc_trace` | `Q_OutOfOrder_Naive.cfg` fails | `example` by `decide` |
| LWW state = replay | `test_lww_state_matches_replay` | `StateMatchesReplay` | implicit in `Next` |
| LWW holds the latest value | `test_lww_latest_wins_in_any_order` | `LatestWinsLWW` (`OutOfOrder.cfg`) | `always_LatestWinsLWW` |
| two orders, same state | `test_lww_converges` (sampled) | not checked | `converge` |

**TLC:** `EventSourcing.cfg` still 1000 states, both stores pass.
`OutOfOrder.cfg` passes. `Q_OutOfOrder_Naive.cfg` fails as intended.

**Lean:** `LatestWinsLWW` needed two strengthenings the TLA+ never states:
the stored timestamp equals the witness's, and an absent field was never
set. `converge` is the property TLC does not check: it follows from
`LatestWinsLWW` plus pairwise-distinct timestamps, via a six-line lemma that
"same timestamp implies same event". That lemma is the only place the
one-per-timestamp rule is used, which is why it will matter in feature 3.

**Next:** feature 2, duplicate delivery. Drop `usedTs`, allow the same
event again, expect idempotence to come free for LWW.
