import Mathlib.Algebra.BigOperators.Field
import Mathlib.Algebra.Order.BigOperators.Ring.Finset
import Mathlib.Data.Real.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.FieldSimp

/-! # Relative risks where every cause has its own chance

Multiplying relative risks can pass 100%. Here every cause that raises the chance works by itself: it brings the outcome
about in some of the people the others missed. `b` is the starting chance, `r i` the relative risks of the causes that are
present and raise the chance, `s j` those of the present causes that lower it (`_own_dist` in `dwm/core/definitions.py`). -/

open Finset

namespace OSBayN

/-- The chance with the causes in `I` that raise it: 1 minus the share that the starting chance and every cause missed. -/
noncomputable def ownRaise {ι : Type*} (b : ℝ) (I : Finset ι) (r : ι → ℝ) : ℝ :=
  1 - (1 - b) * ∏ i ∈ I, (1 - b * r i) / (1 - b)

/-- The whole rule: what lowers the chance multiplies. -/
noncomputable def ownChance {ι κ : Type*} (b : ℝ) (I : Finset ι) (r : ι → ℝ) (J : Finset κ) (s : κ → ℝ) : ℝ :=
  ownRaise b I r * ∏ j ∈ J, s j

/-- No cause present: the starting chance. -/
theorem ownChance_none {ι κ : Type*} (b : ℝ) (r : ι → ℝ) (s : κ → ℝ) : ownChance b ∅ r ∅ s = b := by
  simp [ownChance, ownRaise]

/-- **One raising cause alone gives exactly the paper's relative risk.** -/
theorem ownChance_one_raises {ι κ : Type*} {b : ℝ} (hb : b < 1) (i : ι) (r : ι → ℝ) (s : κ → ℝ) :
    ownChance b {i} r ∅ s = b * r i := by
  have h : (1 - b) ≠ 0 := by linarith
  simp only [ownChance, ownRaise, prod_singleton, prod_empty, mul_one]
  field_simp
  ring

/-- **One lowering cause alone gives exactly the paper's relative risk.** -/
theorem ownChance_one_lowers {ι κ : Type*} (b : ℝ) (r : ι → ℝ) (j : κ) (s : κ → ℝ) :
    ownChance b ∅ r {j} s = b * s j := by
  simp [ownChance, ownRaise]

theorem ownRaise_le_one {ι : Type*} {b : ℝ} (hb : b < 1) (I : Finset ι) (r : ι → ℝ) (h : ∀ i ∈ I, b * r i ≤ 1) :
    ownRaise b I r ≤ 1 := by
  have hp : 0 ≤ ∏ i ∈ I, (1 - b * r i) / (1 - b) :=
    prod_nonneg fun i hi => div_nonneg (by linarith [h i hi]) (by linarith)
  have := mul_nonneg (by linarith : 0 ≤ 1 - b) hp
  unfold ownRaise; linarith

/-- Raising causes never bring the chance below the starting chance. -/
theorem le_ownRaise {ι : Type*} {b : ℝ} (h0 : 0 ≤ b) (hb : b < 1) (I : Finset ι) (r : ι → ℝ)
    (h1 : ∀ i ∈ I, 1 ≤ r i) (h : ∀ i ∈ I, b * r i ≤ 1) : b ≤ ownRaise b I r := by
  have hp : ∏ i ∈ I, (1 - b * r i) / (1 - b) ≤ 1 := by
    refine prod_le_one (fun i hi => div_nonneg (by linarith [h i hi]) (by linarith)) fun i hi => ?_
    rw [div_le_one (by linarith)]
    nlinarith [h1 i hi]
  have := mul_le_mul_of_nonneg_left hp (by linarith : 0 ≤ 1 - b)
  unfold ownRaise; linarith

/-- **The rule always gives a chance**: never below 0, never above 1, however many causes are present. -/
theorem ownChance_mem {ι κ : Type*} {b : ℝ} (h0 : 0 ≤ b) (hb : b < 1) (I : Finset ι) (r : ι → ℝ) (J : Finset κ) (s : κ → ℝ)
    (h1 : ∀ i ∈ I, 1 ≤ r i) (h : ∀ i ∈ I, b * r i ≤ 1) (hs : ∀ j ∈ J, 0 ≤ s j) (hs1 : ∀ j ∈ J, s j ≤ 1) :
    0 ≤ ownChance b I r J s ∧ ownChance b I r J s ≤ 1 := by
  have a := h0.trans (le_ownRaise h0 hb I r h1 h)
  have p0 := prod_nonneg hs
  exact ⟨mul_nonneg a p0, mul_le_one₀ (ownRaise_le_one hb I r h) p0 (prod_le_one hs hs1)⟩

/-- **It stays below 100%** as long as no cause reaches 100% by itself. -/
theorem ownRaise_lt_one {ι : Type*} {b : ℝ} (hb : b < 1) (I : Finset ι) (r : ι → ℝ) (h : ∀ i ∈ I, b * r i < 1) :
    ownRaise b I r < 1 := by
  have hp : 0 < ∏ i ∈ I, (1 - b * r i) / (1 - b) :=
    prod_pos fun i hi => div_pos (by linarith [h i hi]) (by linarith)
  have := mul_pos (by linarith : 0 < 1 - b) hp
  unfold ownRaise; linarith

/-- **It never gives more than multiplying does.** -/
theorem ownRaise_le_mul {ι : Type*} [DecidableEq ι] {b : ℝ} (h0 : 0 ≤ b) (hb : b < 1) (I : Finset ι) (r : ι → ℝ)
    (h1 : ∀ i ∈ I, 1 ≤ r i) (h : ∀ i ∈ I, b * r i ≤ 1) : ownRaise b I r ≤ b * ∏ i ∈ I, r i := by
  have hb' : 0 < 1 - b := by linarith
  suffices H : 1 ≤ ∏ i ∈ I, r i ∧ 1 - b * ∏ i ∈ I, r i ≤ (1 - b) * ∏ i ∈ I, (1 - b * r i) / (1 - b) by
    unfold ownRaise; linarith [H.2]
  induction I using Finset.induction_on with
  | empty => simp
  | insert a I ha ih =>
    obtain ⟨i1, i2⟩ := ih (fun i hi => h1 i (mem_insert_of_mem hi)) fun i hi => h i (mem_insert_of_mem hi)
    have ra := h1 a (mem_insert_self a I)
    have ha1 := h a (mem_insert_self a I)
    rw [prod_insert ha, prod_insert ha]
    set R := ∏ i ∈ I, r i
    set Q := ∏ i ∈ I, (1 - b * r i) / (1 - b)
    refine ⟨by nlinarith, ?_⟩
    have e : (1 - b) * ((1 - b * r a) / (1 - b) * Q) = (1 - b * r a) * Q := by field_simp
    rw [e]
    have k : (1 - b * r a) * (1 - b * R) ≤ (1 - b * r a) * ((1 - b) * Q) :=
      mul_le_mul_of_nonneg_left i2 (by linarith)
    have g : 0 ≤ b * ((R - 1) * (r a - 1)) := mul_nonneg h0 (mul_nonneg (by linarith) (by linarith))
    refine le_of_mul_le_mul_left ?_ hb'
    nlinarith

end OSBayN
