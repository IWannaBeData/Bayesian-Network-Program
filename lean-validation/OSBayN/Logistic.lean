import OSBayN.Formulas
import Mathlib.Analysis.Complex.Exponential

/-! # Logistic regression in a node -/

open Finset

namespace OSBayN

/-- The app's `logistic(x)`. -/
noncomputable def logistic (x : ℝ) : ℝ := 1 / (1 + Real.exp (-x))

theorem logistic_eq_chance (x : ℝ) : logistic x = chance (Real.exp x) := by
  have h : Real.exp x ≠ 0 := (Real.exp_pos x).ne'
  have h2 : 1 + Real.exp x ≠ 0 := by have := Real.exp_pos x; linarith
  unfold logistic chance; rw [Real.exp_neg]; field_simp; ring

/-- Whatever numbers are typed in, the answer is a proper chance, never 0 and never 1. -/
theorem logistic_mem (x : ℝ) : 0 < logistic x ∧ logistic x < 1 := by
  have := Real.exp_pos (-x)
  unfold logistic
  exact ⟨by positivity, by rw [div_lt_one (by linarith)]; linarith⟩

theorem odds_logistic (x : ℝ) : odds (logistic x) = Real.exp x := by
  rw [logistic_eq_chance, odds_chance (Real.exp_pos x).le]

theorem logistic_mono : StrictMono logistic := fun a b h => by
  rw [logistic_eq_chance, logistic_eq_chance]; exact chance_strictMono (Real.exp_pos a).le (Real.exp_lt_exp.mpr h)

/-- **Odds ratios and logistic regression are the same thing.** The app's odds-ratio rule is the logistic regression with
    intercept `log odds` of the starting chance and coefficient `log OR` for every risk factor. -/
theorem oddsRule_is_logistic {ι : Type} (b0 : ℝ) (b : ι → ℝ) (s : Finset ι) :
    logistic (b0 + ∑ i ∈ s, b i) = oddsRule (logistic b0) (fun i => Real.exp (b i)) s := by
  rw [oddsRule, odds_logistic, logistic_eq_chance, Real.exp_add, Real.exp_sum]

/-- **A number such as age.** One more unit multiplies the odds by exp(b), at every age and whatever the rest is;
    `u` more units multiply them by exp(b)^u. This is how a coefficient "per year" has to be used. -/
theorem per_unit (b0 b rest x : ℝ) (u : ℕ) :
    odds (logistic (b0 + b * (x + u) + rest)) = Real.exp b ^ u * odds (logistic (b0 + b * x + rest)) := by
  rw [odds_logistic, odds_logistic, ← Real.exp_nat_mul, ← Real.exp_add]; congr 1; ring

/-- If only an age range is given, the app uses its middle. The true chance and the app's both lie between the chances at
    the two ends of the range, so the error is at most their difference. -/
theorem age_range_error (b0 b : ℝ) (hb : 0 ≤ b) {lo hi age : ℝ} (h : lo ≤ age ∧ age ≤ hi) :
    |logistic (b0 + b * age) - logistic (b0 + b * ((lo + hi) / 2))| ≤ logistic (b0 + b * hi) - logistic (b0 + b * lo) :=
  range_error (f := fun x => logistic (b0 + b * x))
    (fun x y hxy => logistic_mono.monotone (by nlinarith [mul_le_mul_of_nonneg_left hxy hb])) h
    ⟨by linarith [h.1.trans h.2], by linarith [h.1.trans h.2]⟩

end OSBayN
