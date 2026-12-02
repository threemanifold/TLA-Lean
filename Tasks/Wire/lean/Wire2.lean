-- Same as Wire.lean with a more generalized Person type

variable {Person : Type} [DecidableEq Person]

abbrev Accounts (Person : Type) := Person → Int

#check Accounts

def update (acct : Accounts Person) (p : Person) (v : Int) (q : Person) : Int :=
  if p = q then v else acct q

def transfer (acct : Accounts Person) (src dst : Person) (amt : Int) : Accounts Person :=
  if acct src < amt then acct
  else
    let a1 := update acct src (acct src - amt)
    update a1 dst (acct dst + amt)

def NoOverdrafts (accts : Accounts Person) :Prop := ∀ p : Person, accts p ≥ 0

theorem transfer_preserves_NoOverdrafts (acct : Accounts Person) (src dst : Person) (amt : Int) (hamt : amt ≥ 0) (h : NoOverdrafts acct) : NoOverdrafts (transfer acct src dst amt):= by
  intro p
  unfold transfer
  split
  next notEnoghMoney =>
    exact h p
  next enoughMoney =>
    unfold update
    dsimp
    split
    next dst_p =>
      have h_dst := h dst
      omega
    next not_dst_p =>
      split
      next src_p =>
        false_or_by_contra
        apply enoughMoney
        omega
      next not_src_p => exact h p


