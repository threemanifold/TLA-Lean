/-
  Feature 1: out-of-order delivery and the per-field last-writer-wins store.
  Mirrors tla/OutOfOrder.cfg and python/LWWStore.

  Environment: any order, at most one event per timestamp.
-/
import EventSourcing.Baseline

namespace OutOfOrder

variable {Field : Type} {Value : Type}

/-- A value plus the timestamp it came from. TLA+ `Stamped`, python `Stamped`. -/
structure Stamped (Value : Type) where
  val : Value
  ts  : Nat

abbrev LWWRecord (Field Value : Type) := Field → Option (Stamped Value)

/-- python: apply_lww. Per field, accept the event's value only if newer. -/
def applyLWW (state : LWWRecord Field Value) (e : Event Field Value) : LWWRecord Field Value :=
  fun f => match e.fields f, state f with
    | some v, none   => some ⟨v, e.ts⟩
    | some v, some s => if e.ts > s.ts then some ⟨v, e.ts⟩ else some s
    | none,   s      => s

def replayLWW (log : List (Event Field Value)) : LWWRecord Field Value :=
  log.foldl applyLWW (fun _ => none)

/-- Both stores, fed the same log. No `lastTs`: the environment no longer
    cares about order. -/
structure State (Field Value : Type) where
  log        : List (Event Field Value)
  stateNaive : Record Field Value
  stateLWW   : LWWRecord Field Value

def Init (s : State Field Value) : Prop :=
  s.log = [] ∧ s.stateNaive = emptyRecord ∧ s.stateLWW = fun _ => none

/-- TLA+ `Deliver(e)` with `InOrder = FALSE`. The only guard is "this
    timestamp has not been delivered", which is `e.ts \notin usedTs`. -/
inductive Next : State Field Value → State Field Value → Prop where
  | deliver (s : State Field Value) (e : Event Field Value)
      (hfresh : ∀ e' ∈ s.log, e'.ts ≠ e.ts) :
      Next s ⟨s.log ++ [e], apply s.stateNaive e, applyLWW s.stateLWW e⟩

inductive Reachable : State Field Value → Prop where
  | init (s : State Field Value) (h : Init s) : Reachable s
  | step (s t : State Field Value) (hr : Reachable s) (hn : Next s t) : Reachable t

/-! ## The baseline really is broken: a concrete counterexample -/

/-- The exact trace from Q_OutOfOrder_Naive.cfg, over Bool fields and Nat values. -/
example :
    let e2 : Event Bool Nat := ⟨2, fun _ => some 0⟩
    let e1 : Event Bool Nat := ⟨1, fun _ => some 1⟩
    replay [e2, e1] true ≠ replay [e1, e2] true := by
  decide

/-! ## Helper invariant: timestamps in the log are distinct -/

def DistinctTs (s : State Field Value) : Prop :=
  s.log.Pairwise (fun a b => a.ts ≠ b.ts)

theorem always_DistinctTs (s : State Field Value) (hr : Reachable s) : DistinctTs s := by
  induction hr with
  | init s h => unfold DistinctTs; rw [h.1]; exact List.Pairwise.nil
  | step s t _ hn ih =>
    cases hn with
    | deliver e hfresh =>
      unfold DistinctTs at *
      rw [List.pairwise_append]
      refine ⟨ih, List.pairwise_singleton _ _, ?_⟩
      intro a ha b hb
      simp only [List.mem_singleton] at hb
      subst hb
      exact hfresh a ha

/-! ## LatestWins for the LWW store, under any delivery order -/

/-- TLA+ `LatestWinsLWW`, strengthened with two facts the induction needs:
    the stored timestamp is the witness's timestamp, and an absent field
    was never set by any event. -/
def LatestWinsLWW (s : State Field Value) : Prop :=
  ∀ f,
    (s.stateLWW f = none → ∀ e ∈ s.log, e.fields f = none) ∧
    (∀ st, s.stateLWW f = some st →
      ∃ e ∈ s.log, e.fields f = some st.val ∧ e.ts = st.ts ∧
        ∀ e' ∈ s.log, e'.fields f ≠ none → e'.ts ≤ e.ts)

theorem always_LatestWinsLWW (s : State Field Value) (hr : Reachable s) :
    LatestWinsLWW s := by
  induction hr with
  | init s h =>
    intro f
    rw [h.1, h.2.2]
    exact ⟨fun _ e he => (by cases he), fun st hst => (by cases hst)⟩
  | step s t _ hn ih =>
    cases hn with
    | deliver e hfresh =>
      intro f
      obtain ⟨ihnone, ihsome⟩ := ih f
      dsimp only
      simp only [applyLWW]
      -- case on what the event says about f, and what the state held
      split
      · -- e sets f, state had nothing: e is the only setter
        rename_i v hset hnone
        refine ⟨fun h => (by cases h), ?_⟩
        intro st hst
        cases hst
        refine ⟨e, List.mem_append_right _ (List.mem_singleton.mpr rfl), hset, rfl, ?_⟩
        intro e' he' hne
        simp only [List.mem_append, List.mem_singleton] at he'
        rcases he' with hin | rfl
        · exact absurd (ihnone hnone e' hin) hne
        · exact Nat.le_refl _
      · -- e sets f, state had something: compare timestamps
        rename_i v old hset hold
        refine ⟨fun h => (by split at h <;> cases h), ?_⟩
        intro st hst
        obtain ⟨w, hw, hwf, hwts, hlatest⟩ := ihsome old hold
        split at hst
        · -- newer: e replaces the old witness
          rename_i hnewer
          cases hst
          refine ⟨e, List.mem_append_right _ (List.mem_singleton.mpr rfl), hset, rfl, ?_⟩
          intro e' he' hne
          simp only [List.mem_append, List.mem_singleton] at he'
          rcases he' with hin | rfl
          · have := hlatest e' hin hne; omega
          · exact Nat.le_refl _
        · -- older: the old witness stands, and e is not later than it
          rename_i hnotnewer
          cases hst
          refine ⟨w, List.mem_append_left _ hw, hwf, hwts, ?_⟩
          intro e' he' hne
          simp only [List.mem_append, List.mem_singleton] at he'
          rcases he' with hin | rfl
          · exact hlatest e' hin hne
          · omega
      · -- e does not set f: nothing changes for f
        rename_i hnone
        refine ⟨fun h e' he' => ?_, ?_⟩
        · simp only [List.mem_append, List.mem_singleton] at he'
          rcases he' with hin | rfl
          · exact ihnone h e' hin
          · exact hnone
        · intro st hst
          obtain ⟨w, hw, hwf, hwts, hlatest⟩ := ihsome st hst
          refine ⟨w, List.mem_append_left _ hw, hwf, hwts, ?_⟩
          intro e' he' hne
          simp only [List.mem_append, List.mem_singleton] at he'
          rcases he' with hin | rfl
          · exact hlatest e' hin hne
          · exact absurd hnone hne

/-! ## Convergence: same events, any two orders, same LWW state -/

/-- In a log with pairwise distinct timestamps, equal timestamps mean the same event. -/
theorem eq_of_mem_distinct {l : List (Event Field Value)}
    (hp : l.Pairwise (fun a b => a.ts ≠ b.ts)) {a b : Event Field Value}
    (ha : a ∈ l) (hb : b ∈ l) (hts : a.ts = b.ts) : a = b := by
  induction hp with
  | nil => cases ha
  | cons hhead _ ih =>
    simp only [List.mem_cons] at ha hb
    rcases ha with rfl | ha <;> rcases hb with rfl | hb
    · rfl
    · exact absurd hts (hhead b hb)
    · exact absurd hts.symm (hhead a ha)
    · exact ih ha hb

/-- Two reachable stores whose logs are permutations of each other agree.
    This is `test_lww_converges`, proved rather than sampled. TLC never
    checked it; it follows from LatestWinsLWW plus distinct timestamps. -/
theorem converge (s t : State Field Value) (hs : Reachable s) (ht : Reachable t)
    (hperm : s.log.Perm t.log) : s.stateLWW = t.stateLWW := by
  have hds := always_DistinctTs s hs
  have hls := always_LatestWinsLWW s hs
  have hlt := always_LatestWinsLWW t ht
  have hmem : ∀ e, e ∈ s.log ↔ e ∈ t.log := fun e => hperm.mem_iff
  funext f
  obtain ⟨snone, ssome⟩ := hls f
  obtain ⟨tnone, tsome⟩ := hlt f
  cases hsf : s.stateLWW f with
  | none =>
    cases htf : t.stateLWW f with
    | none => rfl
    | some st =>
      -- t has a witness for f; s says nothing in the log sets f
      obtain ⟨w, hw, hwf, _, _⟩ := tsome st htf
      have := snone hsf w ((hmem w).mpr hw)
      rw [this] at hwf
      cases hwf
  | some st =>
    cases htf : t.stateLWW f with
    | none =>
      obtain ⟨w, hw, hwf, _, _⟩ := ssome st hsf
      have := tnone htf w ((hmem w).mp hw)
      rw [this] at hwf
      cases hwf
    | some st' =>
      -- both have a latest setter; they bound each other, so they are equal
      obtain ⟨w, hw, hwf, hwts, hlatest⟩ := ssome st hsf
      obtain ⟨w', hw', hwf', hwts', hlatest'⟩ := tsome st' htf
      have h1 : w'.ts ≤ w.ts := hlatest w' ((hmem w').mpr hw') (by simp [hwf'])
      have h2 : w.ts ≤ w'.ts := hlatest' w ((hmem w).mp hw) (by simp [hwf])
      have heq : w = w' :=
        eq_of_mem_distinct hds hw ((hmem w').mpr hw') (Nat.le_antisymm h2 h1)
      subst heq
      rw [hwf] at hwf'
      have hv : st.val = st'.val := Option.some.inj hwf'
      have hts : st.ts = st'.ts := by omega
      cases st; cases st'
      simp only at hv hts
      subst hv; subst hts
      rfl

#print axioms always_LatestWinsLWW
#print axioms converge

end OutOfOrder
