import Mathlib.Analysis.Convex.SpecificFunctions.Basic
import Mathlib.Analysis.SpecialFunctions.Pow.Real

/-! Hazard ratios. Under proportional hazards the chance of staying free of the event is `(1 - p) ^ h`,
where `p` is the chance over the same period without the factor and `h` is the hazard ratio. -/
namespace OSBayN

/-- Chance of the event with hazard ratio `h`, from the starting chance `p`. -/
noncomputable def hazardChance (p h : ℝ) : ℝ := 1 - (1 - p) ^ h

/-- The chance never reaches 100%, however large the hazard ratio. -/
theorem hazardChance_lt_one {p : ℝ} (h : ℝ) (hp : p < 1) : hazardChance p h < 1 := by
  have := Real.rpow_pos_of_pos (sub_pos.mpr hp) h
  unfold hazardChance; linarith

/-- The chance is never negative. -/
theorem hazardChance_nonneg {p h : ℝ} (h0 : 0 ≤ p) (h1 : p ≤ 1) (hh : 0 ≤ h) : 0 ≤ hazardChance p h := by
  have := Real.rpow_le_one (sub_nonneg.mpr h1) (by linarith : 1 - p ≤ 1) hh
  unfold hazardChance; linarith

/-- Two factors: their hazard ratios multiply, in either order. -/
theorem hazardChance_mul {p : ℝ} (a b : ℝ) (h1 : p ≤ 1) :
    hazardChance (hazardChance p a) b = hazardChance p (a * b) := by
  unfold hazardChance; rw [sub_sub_cancel, ← Real.rpow_mul (sub_nonneg.mpr h1)]

/-- Using a hazard ratio of 1 or more as a relative risk never gives too low a chance: it can only overstate it. -/
theorem hazardChance_le_risk {p h : ℝ} (h1 : p ≤ 1) (hh : 1 ≤ h) : hazardChance p h ≤ h * p := by
  have := one_add_mul_self_le_rpow_one_add (s := -p) (by linarith) hh
  unfold hazardChance; rw [sub_eq_add_neg 1 p]; linarith

end OSBayN
