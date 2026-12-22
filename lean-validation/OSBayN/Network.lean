import Mathlib.Data.Real.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring
import Mathlib.Tactic.Positivity
import Mathlib.Algebra.BigOperators.Field
import Mathlib.Algebra.Order.BigOperators.Ring.Finset
import Mathlib.Data.Fintype.BigOperators

/-! # A Bayesian network is a genuine probability distribution

The nodes are numbered so that parents come before children. `cpt i x` is the chance that node `i` has the state
`x i` when the nodes before it have the states given in `x`. -/

open Finset

namespace OSBayN

variable {n : ℕ} {α : Fin n → Type} [∀ i, Fintype (α i)] [∀ i, DecidableEq (α i)] [∀ i, Nonempty (α i)]

/-- A network: every row of every table is nonnegative and adds up to 1, and a node looks only at earlier nodes. -/
structure Net (n : ℕ) (α : Fin n → Type) [∀ i, Fintype (α i)] where
  cpt : (i : Fin n) → ((j : Fin n) → α j) → ℝ
  nonneg : ∀ i x, 0 ≤ cpt i x
  row : ∀ i x, ∑ a, cpt i (Function.update x i a) = 1
  earlier : ∀ i x y, (∀ j, j ≤ i → x j = y j) → cpt i x = cpt i y

/-- The joint probability: the product of all the conditional probabilities. -/
def Net.joint (N : Net n α) (x : (j : Fin n) → α j) : ℝ := ∏ i, N.cpt i x

/-- Averaging one coordinate out and summing over everything is the same as summing over everything. -/
theorem sum_update (k : Fin n) (f : ((j : Fin n) → α j) → ℝ) :
    ∑ x, ∑ a, f (Function.update x k a) = (Fintype.card (α k) : ℝ) * ∑ x, f x := by
  rw [← Fintype.sum_prod_type' (f := fun x a => f (Function.update x k a))]
  have e : ∑ p : ((j : Fin n) → α j) × α k, f (Function.update p.1 k p.2) = ∑ p : ((j : Fin n) → α j) × α k, f p.1 := by
    refine Finset.sum_nbij' (fun p => (Function.update p.1 k p.2, p.1 k)) (fun p => (Function.update p.1 k p.2, p.1 k))
      ?_ ?_ ?_ ?_ ?_ <;> simp
  rw [e, Fintype.sum_prod_type]
  simp [Finset.mul_sum]

/-- The network in which every node from number `k` on is replaced by an even split. -/
noncomputable def Net.upTo (N : Net n α) (k : ℕ) (x : (j : Fin n) → α j) : ℝ :=
  ∏ i : Fin n, if (i : ℕ) < k then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹

theorem upTo_step (N : Net n α) (g : ((j : Fin n) → α j) → ℝ) (k : Fin n)
    (hg : ∀ x a, g (Function.update x k a) = g x) :
    ∑ x, g x * N.upTo (k + 1) x = ∑ x, g x * N.upTo k x := by
  have hc : (Fintype.card (α k) : ℝ) ≠ 0 := by exact_mod_cast Fintype.card_ne_zero
  have split : ∀ (m : ℕ) (x : (j : Fin n) → α j), N.upTo m x =
      (if (k : ℕ) < m then N.cpt k x else (Fintype.card (α k) : ℝ)⁻¹) *
        ∏ i ∈ univ.erase k, if (i : ℕ) < m then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹ := by
    intro m x
    exact (Finset.mul_prod_erase univ _ (Finset.mem_univ k)).symm
  -- the other factors: the same for `k` and `k + 1`, and blind to the state of node `k`
  let R := fun x : (j : Fin n) → α j => ∏ i ∈ univ.erase k, if (i : ℕ) < k then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹
  have hR1 : ∀ x, (∏ i ∈ univ.erase k, if (i : ℕ) < k + 1 then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹) = R x := by
    intro x
    refine Finset.prod_congr rfl fun i hi => ?_
    have hik : (i : ℕ) ≠ k := fun h => (Finset.ne_of_mem_erase hi) (Fin.ext h)
    have : ((i : ℕ) < k + 1) ↔ ((i : ℕ) < k) := by omega
    simp [this]
  have hR2 : ∀ x a, R (Function.update x k a) = R x := by
    intro x a
    refine Finset.prod_congr rfl fun i hi => ?_
    split_ifs with h
    · refine N.earlier i _ _ fun j hj => ?_
      have : j ≠ k := by
        rintro rfl
        exact absurd (Fin.le_def.mp hj) (by omega)
      simp [Function.update_of_ne this]
    · rfl
  have key : (Fintype.card (α k) : ℝ) * ∑ x, g x * N.upTo (k + 1) x = (Fintype.card (α k) : ℝ) * ∑ x, g x * N.upTo k x := by
    rw [← sum_update k (fun x => g x * N.upTo (k + 1) x), Finset.mul_sum]
    refine Finset.sum_congr rfl fun x _ => ?_
    have : ∀ a, g (Function.update x k a) * N.upTo (k + 1) (Function.update x k a) = (g x * R x) * N.cpt k (Function.update x k a) := by
      intro a
      rw [split, hR1, hR2, hg]
      simp
      ring
    simp_rw [this]
    rw [← Finset.mul_sum, N.row, split]
    have hRx : (∏ i ∈ univ.erase k, if (i : ℕ) < k then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹) = R x := rfl
    rw [hRx]
    simp
    field_simp
  exact mul_left_cancel₀ hc key

/-- **Later nodes nobody asked about do not matter.** If a question `g` only looks at nodes before `k`, every node from
    `k` on can be replaced by an even split (or left out) without changing the answer. -/
theorem later_nodes_drop (N : Net n α) (g : ((j : Fin n) → α j) → ℝ) (k : ℕ)
    (hg : ∀ x y : (j : Fin n) → α j, (∀ j : Fin n, (j : ℕ) < k → x j = y j) → g x = g y) :
    ∑ x, g x * N.joint x = ∑ x, g x * N.upTo k x := by
  have top : ∀ x, N.joint x = N.upTo (max n k) x := by
    intro x
    refine Finset.prod_congr rfl fun i _ => ?_
    have := i.isLt
    rw [if_pos (by omega)]
  simp_rw [top]
  have down : ∀ d : ℕ, ∑ x, g x * N.upTo (k + d) x = ∑ x, g x * N.upTo k x := by
    intro d
    induction d with
    | zero => rfl
    | succ d ih =>
      rw [← ih]
      by_cases h : k + d < n
      · have := upTo_step N g ⟨k + d, h⟩ (fun x a => hg _ _ fun j hj => by
          have : j ≠ ⟨k + d, h⟩ := by rintro rfl; simp at hj
          simp [Function.update_of_ne this])
        simpa [Nat.add_assoc] using this
      · refine Finset.sum_congr rfl fun x _ => ?_
        congr 1
        refine Finset.prod_congr rfl fun i _ => ?_
        have := i.isLt
        rw [if_pos (by omega), if_pos (by omega)]
  have : max n k = k + (max n k - k) := by omega
  rw [this]
  exact down _

/-- **All chances add up to exactly 1**, whatever the network. -/
theorem joint_sums_to_one (N : Net n α) : ∑ x, N.joint x = 1 := by
  have h := later_nodes_drop N (fun _ => 1) 0 (fun _ _ _ => rfl)
  simp only [one_mul] at h
  rw [h]
  simp only [Net.upTo, Nat.not_lt_zero, if_false]
  rw [Finset.sum_const, Finset.card_univ, Fintype.card_pi, nsmul_eq_mul, Nat.cast_prod, ← Finset.prod_mul_distrib]
  refine Finset.prod_eq_one fun i _ => ?_
  have : (Fintype.card (α i) : ℝ) ≠ 0 := by exact_mod_cast Fintype.card_ne_zero
  field_simp

theorem joint_nonneg (N : Net n α) (x : (j : Fin n) → α j) : 0 ≤ N.joint x := Finset.prod_nonneg fun i _ => N.nonneg i x

/-- **The network means what its tables say.** For any finding `h` about nodes before `k`:
    P(h and node k = a) is the sum of P(h, everything before k) × (the table's chance of `a`). So the chance of node `k`
    given everything before it is exactly the number in its table. -/
theorem table_is_respected (N : Net n α) (k : Fin n) (a : α k) (h : ((j : Fin n) → α j) → ℝ)
    (hh : ∀ x y : (j : Fin n) → α j, (∀ j, j < k → x j = y j) → h x = h y) :
    ∑ x, (if x k = a then h x else 0) * N.joint x = ∑ x, h x * N.cpt k (Function.update x k a) * N.joint x := by
  have hc : (Fintype.card (α k) : ℝ) ≠ 0 := by exact_mod_cast Fintype.card_ne_zero
  have hupd : ∀ x b, h (Function.update x k b) = h x := fun x b => hh _ _ fun j hj => by
    simp [Function.update_of_ne (ne_of_lt hj)]
  rw [later_nodes_drop N (fun x => if x k = a then h x else 0) (k + 1) (fun x y hxy => by
        rw [hxy k (by omega), hh x y fun j hj => hxy j (by have := Fin.lt_def.mp hj; omega)]),
      later_nodes_drop N (fun x => h x * N.cpt k (Function.update x k a)) k (fun x y hxy => by
        rw [hh x y fun j hj => hxy j (Fin.lt_def.mp hj)]
        congr 1
        refine N.earlier k _ _ fun j hj => ?_
        rcases eq_or_lt_of_le hj with rfl | hlt
        · simp
        · simp [Function.update_of_ne (ne_of_lt hlt), hxy j (Fin.lt_def.mp hlt)])]
  have split : ∀ (m : ℕ) (x : (j : Fin n) → α j), N.upTo m x =
      (if (k : ℕ) < m then N.cpt k x else (Fintype.card (α k) : ℝ)⁻¹) *
        ∏ i ∈ univ.erase k, if (i : ℕ) < m then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹ := fun m x =>
    (Finset.mul_prod_erase univ _ (Finset.mem_univ k)).symm
  let R := fun x : (j : Fin n) → α j => ∏ i ∈ univ.erase k, if (i : ℕ) < k then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹
  have hR1 : ∀ x, (∏ i ∈ univ.erase k, if (i : ℕ) < k + 1 then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹) = R x := by
    intro x
    refine Finset.prod_congr rfl fun i hi => ?_
    have hik : (i : ℕ) ≠ k := fun h => (Finset.ne_of_mem_erase hi) (Fin.ext h)
    have : ((i : ℕ) < k + 1) ↔ ((i : ℕ) < k) := by omega
    simp [this]
  have hR2 : ∀ x b, R (Function.update x k b) = R x := by
    intro x b
    refine Finset.prod_congr rfl fun i hi => ?_
    split_ifs with hl
    · refine N.earlier i _ _ fun j hj => ?_
      have : j ≠ k := by
        rintro rfl
        exact absurd (Fin.le_def.mp hj) (by omega)
      simp [Function.update_of_ne this]
    · rfl
  apply mul_left_cancel₀ hc
  rw [← sum_update k, Finset.mul_sum]
  refine Finset.sum_congr rfl fun x _ => ?_
  have : ∀ b, (if (Function.update x k b) k = a then h (Function.update x k b) else 0) * N.upTo (k + 1) (Function.update x k b)
      = if b = a then h x * N.cpt k (Function.update x k a) * R x else 0 := by
    intro b
    rw [split, hR1, hR2, hupd]
    by_cases hb : b = a
    · subst hb; simp; ring
    · simp [hb]
  simp_rw [this]
  rw [Finset.sum_ite_eq' univ a, split]
  have hRx : (∏ i ∈ univ.erase k, if (i : ℕ) < k then N.cpt i x else (Fintype.card (α i) : ℝ)⁻¹) = R x := rfl
  rw [hRx]
  simp
  field_simp

end OSBayN
