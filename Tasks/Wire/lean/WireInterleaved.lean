/-
  Wire, interleaved version. Mirrors experiment 3 in EXPERIMENTS.md:

    CheckAndWithdraw:  atomic check + debit
    Deposit:           atomic credit, as a separate step

  Two processes. Between a process's two steps the other process may run.
  TLC said: NoOverdrafts holds, MoneyConservation does not.
  Here we prove the first, and prove the *corrected* second: money is
  conserved once you count what is in flight.

  Same ingredients as Wire.lean, plus a program counter per process.
-/

inductive Person where
  | alice | bob
  deriving DecidableEq, Repr

abbrev Accounts := Person → Int

def update (acct : Accounts) (p : Person) (v : Int) (q : Person) : Int :=
  if q = p then v else acct q

/-- Two processes, like `process wire \in 1..2`. -/
inductive Proc where
  | p1 | p2
  deriving DecidableEq, Repr

/-- The `pc` of one process. `depositing` also carries the locals the
    pending step needs, which the PlusCal keeps in `to` and `amnt`. -/
inductive Phase where
  | ready
  | depositing (dst : Person) (amt : Int)
  | done
  deriving DecidableEq, Repr

/-- The full state: shared accounts plus one pc per process. -/
structure State where
  acct : Accounts
  pc   : Proc → Phase

/-- `[pc EXCEPT ![i] = ph]`. -/
def setPc (pc : Proc → Phase) (i : Proc) (ph : Phase) (j : Proc) : Phase :=
  if j = i then ph else pc j

def Init (s : State) : Prop :=
  (∀ p, s.acct p ≥ 0) ∧ (∀ i, s.pc i = .ready)

/-- One constructor per label. Each is guarded by that process's pc. -/
inductive Next : State → State → Prop where
  | checkAndWithdraw (s : State) (i : Proc) (src dst : Person) (amt : Int)
      (hready : s.pc i = .ready) (hamt : amt ≥ 0) (hcheck : s.acct src ≥ amt) :
      Next s ⟨update s.acct src (s.acct src - amt), setPc s.pc i (.depositing dst amt)⟩
  | deposit (s : State) (i : Proc) (dst : Person) (amt : Int)
      (hpend : s.pc i = .depositing dst amt) :
      Next s ⟨update s.acct dst (s.acct dst + amt), setPc s.pc i .done⟩

/-- Reachable from a given initial state. Carrying `s0` along replaces the
    `total_0` variable the TLA+ spec needed. -/
inductive Reachable (s0 : State) : State → Prop where
  | init (h : Init s0) : Reachable s0 s0
  | step (s t : State) (hr : Reachable s0 s) (hn : Next s t) : Reachable s0 t

/-! ## Property 1: no overdrafts -/

def NoOverdrafts (s : State) : Prop := ∀ p, s.acct p ≥ 0

/-- Every pending deposit is for a non-negative amount. Needed because the
    `deposit` step credits an amount it did not check. -/
def InFlightNonneg (s : State) : Prop :=
  ∀ i dst amt, s.pc i = .depositing dst amt → amt ≥ 0

/-- NoOverdrafts alone is not inductive here. This is. -/
def Inv1 (s : State) : Prop := NoOverdrafts s ∧ InFlightNonneg s

theorem always_Inv1 (s0 s : State) (hr : Reachable s0 s) : Inv1 s := by
  induction hr with
  | init h =>
    refine ⟨h.1, ?_⟩
    intro i dst amt hi
    rw [h.2 i] at hi
    cases hi
  | step s t _ hn ih =>
    obtain ⟨hno, hfl⟩ := ih
    cases hn with
    | checkAndWithdraw i src dst amt hready hamt hcheck =>
      refine ⟨?_, ?_⟩
      · intro p
        have hp := hno p
        simp only [update]
        split <;> omega
      · intro j dst' amt' hj
        simp only [setPc] at hj
        split at hj
        · cases hj; exact hamt
        · exact hfl j dst' amt' hj
    | deposit i dst amt hpend =>
      have hamt := hfl i dst amt hpend
      refine ⟨?_, ?_⟩
      · intro p
        have hp := hno p
        have hd := hno dst
        simp only [update]
        split <;> omega
      · intro j dst' amt' hj
        simp only [setPc] at hj
        split at hj
        · cases hj
        · exact hfl j dst' amt' hj

theorem always_NoOverdrafts (s0 s : State) (hr : Reachable s0 s) : NoOverdrafts s :=
  (always_Inv1 s0 s hr).1

/-! ## Property 2: conservation, corrected -/

def total (acct : Accounts) : Int := acct .alice + acct .bob

/-- Money a process has withdrawn but not yet deposited. -/
def inflightOf : Phase → Int
  | .depositing _ amt => amt
  | _ => 0

def inflight (pc : Proc → Phase) : Int := inflightOf (pc .p1) + inflightOf (pc .p2)

/-- The TLA+ `MoneyConservation` was `total = total_0`, which TLC refuted.
    The invariant that actually holds counts money in flight. -/
def Conserved (s0 s : State) : Prop :=
  total s.acct + inflight s.pc = total s0.acct

theorem total_update (acct : Accounts) (p : Person) (v : Int) :
    total (update acct p v) = total acct - acct p + v := by
  cases p <;> simp [total, update] <;> omega

theorem inflight_setPc (pc : Proc → Phase) (i : Proc) (ph : Phase) :
    inflight (setPc pc i ph) = inflight pc - inflightOf (pc i) + inflightOf ph := by
  cases i <;> simp [inflight, setPc] <;> omega

theorem always_Conserved (s0 s : State) (hr : Reachable s0 s) : Conserved s0 s := by
  induction hr with
  | init h =>
    unfold Conserved inflight
    rw [h.2 .p1, h.2 .p2]
    simp [inflightOf]
  | step s t _ hn ih =>
    unfold Conserved at ih ⊢
    cases hn with
    | checkAndWithdraw i src dst amt hready hamt hcheck =>
      simp only [total_update, inflight_setPc, hready, inflightOf]
      omega
    | deposit i dst amt hpend =>
      simp only [total_update, inflight_setPc, hpend, inflightOf]
      omega

/-- When no process is mid-transfer, the original TLA+ statement is recovered. -/
theorem conserved_when_quiescent (s0 s : State) (hr : Reachable s0 s)
    (hq : ∀ i, s.pc i = .ready ∨ s.pc i = .done) :
    total s.acct = total s0.acct := by
  have h := always_Conserved s0 s hr
  unfold Conserved inflight at h
  have z : ∀ i, inflightOf (s.pc i) = 0 := by
    intro i
    rcases hq i with hi | hi <;> rw [hi] <;> rfl
  rw [z .p1, z .p2] at h
  omega

#print axioms always_NoOverdrafts
#print axioms always_Conserved
