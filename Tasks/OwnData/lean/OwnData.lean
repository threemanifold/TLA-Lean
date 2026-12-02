abbrev UserId := Nat

structure Record where
  owner : UserId
  payload : String
  deriving Repr

/-- The access policy. This is the code we want to be right. -/
def canRead (requester : UserId) (r : Record) : Bool :=
  requester == r.owner

/-- The API: a lookup that enforces the policy. -/
def readRecord (store : List Record) (requester : UserId) (id : Nat) : Option String :=
  match store[id]? with
  | none => none
  | some r => if canRead requester r then some r.payload else none

/-- Positive: an owner always gets their payload back. -/
theorem owner_can_read (store : List Record) (id : Nat) (r : Record)
    (h : store[id]? = some r) :
    readRecord store r.owner id = some r.payload := by
  simp [readRecord, canRead, h]

/-- Negative: anyone else gets nothing. -/
theorem non_owner_cannot_read (store : List Record) (id : Nat) (r : Record)
    (h : store[id]? = some r) (u : UserId) (hu : u ≠ r.owner) :
    readRecord store u id = none := by
  simp [readRecord, canRead, h, hu]

/-- Stronger negative, no record mentioned: if `read` returns data, requester owned it. -/
theorem read_some_implies_owner (store : List Record) (u : UserId) (id : Nat) (s : String)
    (h : readRecord store u id = some s) :
    ∃ r, store[id]? = some r ∧ r.owner = u ∧ r.payload = s := by
  unfold readRecord at h
  split at h
  · exact absurd h (by simp)
  · rename_i r hr
    simp [canRead] at h
    exact ⟨r, hr, h.1.symm, h.2⟩

#print axioms read_some_implies_owner
