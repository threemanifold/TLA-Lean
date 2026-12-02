/-
  Event sourcing, baseline. Mirrors tla/EventSourcing.tla and
  python/eventsourcing.py.

  Environment: in-order delivery (every delivered timestamp is strictly
  larger than the last). Every theorem here is one of the invariants TLC
  checked, proved for any fields, any values, any number of events.
-/

variable {Field : Type}
variable {Value : Type}

/-- A partial record. `none` means "field not present". Both the state and
    an event's payload have this shape. -/
abbrev Record (Field Value : Type) := Field → Option Value

def emptyRecord : Record Field Value := fun _ => none

structure Event (Field Value : Type) where
  ts     : Nat
  fields : Record Field Value

/-- python: apply(state, event). Fields the event sets win; the rest is kept. -/
def apply (state : Record Field Value) (e : Event Field Value) : Record Field Value :=
  fun f => match e.fields f with
    | some v => some v
    | none   => state f

/-- python: replay(log). The state is, by definition, this fold. -/
def replay (log : List (Event Field Value)) : Record Field Value :=
  log.foldl apply emptyRecord

/-- The store plus the environment's bookkeeping, like the TLA+ VARIABLES. -/
structure State (Field Value : Type) where
  log    : List (Event Field Value)   -- arrival order
  state  : Record Field Value
  lastTs : Nat

def Init (s : State Field Value) : Prop :=
  s.log = [] ∧ s.state = emptyRecord ∧ s.lastTs = 0

/-- TLA+ `Deliver(e)`. The guard `e.ts > s.lastTs` is the in-order environment. -/
inductive Next : State Field Value → State Field Value → Prop where
  | deliver (s : State Field Value) (e : Event Field Value) (hord : e.ts > s.lastTs) :
      Next s ⟨s.log ++ [e], apply s.state e, e.ts⟩

inductive Reachable : State Field Value → Prop where
  | init (s : State Field Value) (h : Init s) : Reachable s
  | step (s t : State Field Value) (hr : Reachable s) (hn : Next s t) : Reachable t

/-! ## StateMatchesReplay -/

theorem replay_append (log : List (Event Field Value)) (e : Event Field Value) :
    replay (log ++ [e]) = apply (replay log) e := by
  simp [replay, List.foldl_append]

theorem always_StateMatchesReplay (s : State Field Value) (hr : Reachable s) :
    s.state = replay s.log := by
  induction hr with
  | init s h =>
    rw [h.1, h.2.1]
    rfl
  | step s t _ hn ih =>
    cases hn with
    | deliver e hord =>
      simp only [replay_append]
      rw [ih]

/-! ## LogInOrder -/

/-- Every event in the log has a timestamp at most `lastTs`. Not a TLA+
    invariant, but the fact the induction needs. -/
def LogBounded (s : State Field Value) : Prop :=
  ∀ e ∈ s.log, e.ts ≤ s.lastTs

/-- Timestamps strictly increase along the log. -/
def LogInOrder (s : State Field Value) : Prop :=
  s.log.Pairwise (fun a b => a.ts < b.ts)

theorem always_LogBounded (s : State Field Value) (hr : Reachable s) : LogBounded s := by
  induction hr with
  | init s h =>
    intro e he
    rw [h.1] at he
    cases he
  | step s t _ hn ih =>
    cases hn with
    | deliver e hord =>
      intro e' he'
      dsimp only at he' ⊢
      simp only [List.mem_append, List.mem_singleton] at he'
      rcases he' with hin | rfl
      · have := ih e' hin
        omega
      · exact Nat.le_refl _

theorem always_LogInOrder (s : State Field Value) (hr : Reachable s) : LogInOrder s := by
  induction hr with
  | init s h =>
    unfold LogInOrder
    rw [h.1]
    exact List.Pairwise.nil
  | step s t hr' hn ih =>
    have hb := always_LogBounded s hr'
    cases hn with
    | deliver e hord =>
      unfold LogInOrder at *
      rw [List.pairwise_append]
      refine ⟨ih, List.pairwise_singleton _ _, ?_⟩
      intro a ha b hb'
      simp only [List.mem_singleton] at hb'
      subst hb'
      have := hb a ha
      omega

/-! ## LatestWins -/

/-- Every field in the state holds the value from the latest event that set it. -/
def LatestWins (s : State Field Value) : Prop :=
  ∀ f v, s.state f = some v →
    ∃ e ∈ s.log, e.fields f = some v ∧
      ∀ e' ∈ s.log, e'.fields f ≠ none → e'.ts ≤ e.ts

theorem always_LatestWins (s : State Field Value) (hr : Reachable s) : LatestWins s := by
  induction hr with
  | init s h =>
    intro f v hv
    rw [h.2.1] at hv
    cases hv
  | step s t hr' hn ih =>
    have hb := always_LogBounded s hr'
    cases hn with
    | deliver e hord =>
      intro f v hv
      simp only [apply] at hv
      split at hv
      · -- the new event sets f: it is the witness, and it is the latest
        rename_i v' hset
        cases hv
        refine ⟨e, List.mem_append_right _ (List.mem_singleton.mpr rfl), hset, ?_⟩
        intro e' he' _
        simp only [List.mem_append, List.mem_singleton] at he'
        rcases he' with hin | rfl
        · have := hb e' hin; omega
        · exact Nat.le_refl _
      · -- the new event does not set f: the old witness still stands
        rename_i hnone
        obtain ⟨w, hw, hwf, hlatest⟩ := ih f v hv
        refine ⟨w, List.mem_append_left _ hw, hwf, ?_⟩
        intro e' he' hne
        simp only [List.mem_append, List.mem_singleton] at he'
        rcases he' with hin | rfl
        · exact hlatest e' hin hne
        · exact absurd hnone hne

#print axioms always_StateMatchesReplay
#print axioms always_LogInOrder
#print axioms always_LatestWins
