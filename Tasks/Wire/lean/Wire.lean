/-
  Step 1: the wire transfer from wire.tla, as a Lean function + proof.
  No Mathlib. Only core tactics: intro, unfold, split, simp, omega, induction.
-/

inductive Person where
  | alice | bob
  deriving DecidableEq, Repr

abbrev Accounts := Person → Int

def update (acct : Accounts) (p : Person) (v : Int) (q : Person) : Int :=
  if q = p then v else acct q

/-- Check / Withdraw / Deposit, exactly as in the PlusCal, but as one atomic function. -/
def transfer (acct : Accounts) (src dst : Person) (amt : Int) : Accounts :=
  if acct src ≥ amt then
    let a1 := update acct src (acct src - amt)
    update a1 dst (a1 dst + amt)
  else
    acct
#check (update)
#check (transfer)
#check Int

def NoOverdrafts (acct : Accounts) : Prop := ∀ p, acct p ≥ 0

/-- The TLA+ invariant, proved for every input instead of model-checked for 1..10. -/
theorem transfer_preserves_NoOverdrafts
    (acct : Accounts) (src dst : Person) (amt : Int)
    (hamt : amt ≥ 0) (h : NoOverdrafts acct) :
    NoOverdrafts (transfer acct src dst amt) := by
  intro p
  have hs := h src
  have hd := h dst
  have hp := h p
  unfold transfer
  split
  · simp only [update]
    split <;> split <;> omega
  · exact hp

/-- Something TLC never checked: money is conserved. -/
theorem transfer_conserves_money
    (acct : Accounts) (src dst : Person) (amt : Int) :
    transfer acct src dst amt .alice + transfer acct src dst amt .bob
      = acct .alice + acct .bob := by
  unfold transfer
  split
  · simp only [update]
    cases src <;> cases dst <;> simp <;> omega
  · rfl

/-
  Step 2: the same thing as a transition system, mirroring Init / Next / Spec.
  Reachable = "states you can get to from Init via Next", and the theorem is
  the real meaning of `INVARIANT NoOverdrafts`.

  The TLA+ spec bounds balances to 1..10 and amounts to 1..5 so that TLC has
  a finite state space. The proof needs only the lower bounds, so Init and
  Next keep just those. Everything else is unbounded.
-/

inductive Next : Accounts → Accounts → Prop where
  | wire (src dst : Person) (amt : Int) (hamt : amt ≥ 0) (acct : Accounts) :
      Next acct (transfer acct src dst amt)

def Init (acct : Accounts) : Prop := ∀ p, acct p ≥ 0

inductive Reachable : Accounts → Prop where
  | init (s : Accounts) (h : Init s) : Reachable s
  | step (s t : Accounts) (hr : Reachable s) (hn : Next s t) : Reachable t

theorem always_NoOverdrafts (s : Accounts) (hr : Reachable s) : NoOverdrafts s := by
  induction hr with
  | init s h => exact h
  | step s t _ hn ih =>
    cases hn with
    | wire src dst amt hamt =>
      exact transfer_preserves_NoOverdrafts s src dst amt hamt ih

#print axioms always_NoOverdrafts
