import Mathlib.Data.Real.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring
import Mathlib.Tactic.Positivity
import Mathlib.Algebra.BigOperators.Field
import Mathlib.Algebra.Order.BigOperators.Ring.Finset

/-! # The formulas OSBayN uses to turn study numbers into chances -/

open Finset

namespace OSBayN

/-- odds of a chance -/
noncomputable def odds (p : ℝ) : ℝ := p / (1 - p)
/-- chance from odds -/
noncomputable def chance (o : ℝ) : ℝ := o / (1 + o)

theorem chance_odds {p : ℝ} (h : p < 1) : chance (odds p) = p := by
  have : 1 - p ≠ 0 := by linarith
  unfold chance odds; field_simp; ring

theorem odds_chance {o : ℝ} (h : 0 ≤ o) : odds (chance o) = o := by
  have h1 : 1 + o ≠ 0 := by linarith
  have h2 : 1 - o / (1 + o) = 1 / (1 + o) := by field_simp; ring
  unfold chance odds; rw [h2]; field_simp

theorem chance_mem {o : ℝ} (h : 0 ≤ o) : 0 ≤ chance o ∧ chance o < 1 := by
  unfold chance; constructor
  · positivity
  · rw [div_lt_one (by linarith)]; linarith

theorem chance_strictMono {a b : ℝ} (ha : 0 ≤ a) (h : a < b) : chance a < chance b := by
  unfold chance; rw [div_lt_div_iff₀ (by linarith) (by linarith)]; nlinarith

/-! ## Odds ratios -/

section OddsRatios
variable {ι : Type} [DecidableEq ι]

/-- The app's rule: starting odds × the odds ratio of every risk factor that is present. -/
noncomputable def oddsRule (p0 : ℝ) (OR : ι → ℝ) (present : Finset ι) : ℝ := chance (odds p0 * ∏ i ∈ present, OR i)

variable {p0 : ℝ} {OR : ι → ℝ}

theorem odds_nonneg {p : ℝ} (h0 : 0 ≤ p) (h1 : p < 1) : 0 ≤ odds p := div_nonneg h0 (by linarith)

/-- It is always a proper chance, however many risk factors there are. -/
theorem oddsRule_mem (h0 : 0 ≤ p0) (h1 : p0 < 1) (hOR : ∀ i, 0 < OR i) (s : Finset ι) :
    0 ≤ oddsRule p0 OR s ∧ oddsRule p0 OR s < 1 :=
  chance_mem (mul_nonneg (odds_nonneg h0 h1) (Finset.prod_nonneg fun i _ => (hOR i).le))

/-- With no risk factor it is the starting chance. -/
theorem oddsRule_none (h1 : p0 < 1) : oddsRule p0 OR ∅ = p0 := by simp [oddsRule, chance_odds h1]

/-- **It reproduces the study's odds ratio exactly**: adding risk factor `i` multiplies the odds by `OR i`,
    whichever other risk factors are present. -/
theorem oddsRule_reproduces (h0 : 0 ≤ p0) (h1 : p0 < 1) (hOR : ∀ i, 0 < OR i) (s : Finset ι) (i : ι) (hi : i ∉ s) :
    odds (oddsRule p0 OR (insert i s)) = OR i * odds (oddsRule p0 OR s) := by
  have hn : ∀ t : Finset ι, 0 ≤ odds p0 * ∏ i ∈ t, OR i := fun t =>
    mul_nonneg (odds_nonneg h0 h1) (Finset.prod_nonneg fun i _ => (hOR i).le)
  unfold oddsRule
  rw [odds_chance (hn _), odds_chance (hn _), Finset.prod_insert hi]; ring

/-- **It is the only rule that can do that.** If the truth is any function `p` whose odds are multiplied by `OR i` when
    factor `i` is added (the same whatever else is present: "no interaction"), then `p` IS the app's rule. -/
theorem oddsRule_unique (p : Finset ι → ℝ) (hp : ∀ s, p s < 1) (start : p ∅ = p0)
    (noInteraction : ∀ s i, i ∉ s → odds (p (insert i s)) = OR i * odds (p s)) (s : Finset ι) : p s = oddsRule p0 OR s := by
  have key : odds (p s) = odds p0 * ∏ i ∈ s, OR i := by
    induction s using Finset.induction_on with
    | empty => simp [start]
    | insert i s hi ih => rw [noInteraction s i hi, ih, Finset.prod_insert hi]; ring
  rw [oddsRule, ← key, chance_odds (hp s)]

end OddsRatios

/-! ## An outcome or risk factor with several states (such as age groups)

`o j` is (starting chance of state `j` / starting chance of the reference state) × the ratios that apply. -/

section ManyStates
variable {κ : Type} [Fintype κ]

theorem states_sum_to_one (o : κ → ℝ) (h : ∀ j, 0 ≤ o j) :
    ∑ j, o j / (1 + ∑ i, o i) + 1 / (1 + ∑ i, o i) = 1 := by
  have : 0 < 1 + ∑ i, o i := by have := Finset.sum_nonneg fun i (_ : i ∈ univ) => h i; linarith
  rw [← Finset.sum_div, ← add_div, add_comm, div_self this.ne']

/-- Against the reference state, each state keeps exactly its own odds. -/
theorem states_ratio (o : κ → ℝ) (h : ∀ j, 0 ≤ o j) (j : κ) :
    (o j / (1 + ∑ i, o i)) / (1 / (1 + ∑ i, o i)) = o j := by
  have : 0 < 1 + ∑ i, o i := by have := Finset.sum_nonneg fun i (_ : i ∈ univ) => h i; linarith
  field_simp

/-- One node per age group would be wrong; one node with several states is right: exactly one state applies, so
    exactly one ratio is used. -/
theorem one_level_applies [DecidableEq κ] (OR : κ → ℝ) (a : κ) : ∏ j, (if j = a then OR j else 1) = OR a := by simp

end ManyStates

/-! ## Relative risks -/

/-- Chance = starting chance × relative risks, held at 100%. -/
noncomputable def riskRule {ι : Type} (p0 : ℝ) (RR : ι → ℝ) (present : Finset ι) : ℝ := min 1 (p0 * ∏ i ∈ present, RR i)

theorem riskRule_mem {ι : Type} {p0 : ℝ} {RR : ι → ℝ} (h0 : 0 ≤ p0) (h : ∀ i, 0 ≤ RR i) (s : Finset ι) :
    0 ≤ riskRule p0 RR s ∧ riskRule p0 RR s ≤ 1 :=
  ⟨le_min zero_le_one (mul_nonneg h0 (Finset.prod_nonneg fun i _ => h i)), min_le_left _ _⟩

/-- It reproduces the relative risk exactly, as long as the product has not passed 100%. -/
theorem riskRule_reproduces {ι : Type} [DecidableEq ι] {p0 : ℝ} {RR : ι → ℝ} (s : Finset ι) (i : ι) (hi : i ∉ s)
    (h1 : p0 * ∏ j ∈ s, RR j ≤ 1) (h2 : p0 * ∏ j ∈ insert i s, RR j ≤ 1) :
    riskRule p0 RR (insert i s) = RR i * riskRule p0 RR s := by
  unfold riskRule; rw [min_eq_right h1, min_eq_right h2, Finset.prod_insert hi]; ring

/-! ## Independent causes (noisy-OR) -/

/-- **Noisy-OR is not a made-up formula.** If cause `i` would produce the effect with chance `q i`, independently of the
    others, then the chance that at least one of them does (the sum over every nonempty set of successful causes) is
    `1 - ∏ (1 - q i)`, which is what the app calculates. -/
theorem noisyOr_is_the_mechanism {ι : Type} [DecidableEq ι] (s : Finset ι) (q : ι → ℝ) :
    ∑ t ∈ s.powerset.erase ∅, (∏ i ∈ t, q i) * ∏ i ∈ s \ t, (1 - q i) = 1 - ∏ i ∈ s, (1 - q i) := by
  have all : ∑ t ∈ s.powerset, (∏ i ∈ t, q i) * ∏ i ∈ s \ t, (1 - q i) = 1 := by
    rw [← Finset.prod_add]; simp
  have := Finset.add_sum_erase s.powerset (fun t => (∏ i ∈ t, q i) * ∏ i ∈ s \ t, (1 - q i)) (Finset.empty_mem_powerset s)
  simp only [Finset.prod_empty, one_mul, Finset.sdiff_empty] at this
  linarith

/-! ## Regressions -/

/-- A straight line for a yes/no node, held between 0 and 1: always a proper chance ... -/
theorem line_mem (x : ℝ) : 0 ≤ min 1 (max 0 x) ∧ min 1 (max 0 x) ≤ 1 :=
  ⟨le_min zero_le_one (le_max_left _ _), min_le_left _ _⟩

/-- ... and exactly the line wherever the line itself is a chance. Outside that, it is not the regression any more. -/
theorem line_exact {x : ℝ} (h0 : 0 ≤ x) (h1 : x ≤ 1) : min 1 (max 0 x) = x := by rw [max_eq_right h0, min_eq_right h1]

/-- A straight line for a measured quantity, spread over ranges: with `F` any cumulative curve (such as the normal one)
    that is 0 below the lowest range and 1 above the highest, the ranges' chances are nonnegative and add up to 1. -/
theorem ranges_sum_to_one (F : ℕ → ℝ) (m : ℕ) (mono : Monotone F) (lo : F 0 = 0) (hi : F m = 1) :
    (∀ i, 0 ≤ F (i + 1) - F i) ∧ ∑ i ∈ range m, (F (i + 1) - F i) = 1 :=
  ⟨fun i => sub_nonneg.mpr (mono i.le_succ), by rw [Finset.sum_range_sub, lo, hi, sub_zero]⟩

/-- Working with a range instead of the exact number (age 50 to 60 instead of 57): for any rule that only goes up,
    the error is at most the difference between the two ends of the range. -/
theorem range_error {f : ℝ → ℝ} (hf : Monotone f) {lo hi x m : ℝ} (hx : lo ≤ x ∧ x ≤ hi) (hm : lo ≤ m ∧ m ≤ hi) :
    |f x - f m| ≤ f hi - f lo := by
  rw [abs_le]; constructor <;> linarith [hf hx.1, hf hx.2, hf hm.1, hf hm.2]

/-! ## Starting chances worked out from published numbers -/

/-- The chance without a risk factor from the chance with it and the odds ratio: putting it back gives both reported numbers. -/
theorem p0_from_OR {p1 OR : ℝ} (h0 : 0 ≤ p1) (h1 : p1 < 1) (hOR : 0 < OR) :
    chance (odds (chance (odds p1 / OR)) * OR) = p1 := by
  rw [odds_chance (div_nonneg (odds_nonneg h0 h1) hOR.le), div_mul_cancel₀ _ hOR.ne', chance_odds h1]

theorem p0_from_RR {p1 RR : ℝ} (hRR : 0 < RR) : p1 / RR * RR = p1 := div_mul_cancel₀ _ hRR.ne'

/-- The chance without a risk factor from the chance in everybody (`d` is how common the factor is). -/
theorem p0_from_everybody {g p1 d : ℝ} (hd : d < 1) : d * p1 + (1 - d) * ((g - d * p1) / (1 - d)) = g := by
  have : 1 - d ≠ 0 := by linarith
  field_simp; ring

/-- Solving for the starting chance so that the whole population comes out as reported: the total only goes up with
    the starting odds, so there is never more than one answer. `w j` is how common combination `j` of risk factors is
    and `r j` the product of its odds ratios. -/
theorem calibration_unique {κ : Type} [Fintype κ] [Nonempty κ] (w r : κ → ℝ) (hw : ∀ j, 0 < w j) (hr : ∀ j, 0 < r j)
    {a b : ℝ} (ha : 0 ≤ a) (hb : 0 ≤ b) (h : ∑ j, w j * chance (a * r j) = ∑ j, w j * chance (b * r j)) : a = b := by
  have lt : ∀ {a b : ℝ}, 0 ≤ a → a < b → ∑ j, w j * chance (a * r j) < ∑ j, w j * chance (b * r j) := by
    intro a b ha hab
    refine Finset.sum_lt_sum_of_nonempty univ_nonempty fun j _ => mul_lt_mul_of_pos_left ?_ (hw j)
    exact chance_strictMono (mul_nonneg ha (hr j).le) (mul_lt_mul_of_pos_right hab (hr j))
  rcases lt_trichotomy a b with hab | hab | hab
  · exact absurd h (lt ha hab).ne
  · exact hab
  · exact absurd h (lt hb hab).ne'

/-! ## Reasoning backwards -/

/-- Bayes' rule in odds form: the odds of the disease are multiplied by the likelihood ratio of the finding. -/
theorem bayes_odds {d s f : ℝ} (hd0 : 0 < d) (hd1 : d < 1) (hs : 0 < s) (hf : 0 < f) :
    odds (d * s / (d * s + (1 - d) * f)) = odds d * (s / f) := by
  have h1 : 0 < 1 - d := by linarith
  have h2 : 0 < d * s + (1 - d) * f := by positivity
  have h3 : 1 - d * s / (d * s + (1 - d) * f) = (1 - d) * f / (d * s + (1 - d) * f) := by field_simp; ring
  unfold odds; rw [h3]; field_simp

/-- **An odds ratio may be used in either direction.** With `a b c e` the shares of people with both, only the first, only
    the second and neither, the odds ratio of the second given the first equals that of the first given the second. -/
theorem OR_symmetric {a b c e : ℝ} (ha : 0 < a) (hb : 0 < b) (hc : 0 < c) (he : 0 < e) :
    odds (a / (a + b)) / odds (c / (c + e)) = odds (a / (a + c)) / odds (b / (b + e)) := by
  have h : ∀ {x y : ℝ}, 0 < x → 0 < y → odds (x / (x + y)) = x / y := by
    intro x y hx hy
    have : 1 - x / (x + y) = y / (x + y) := by field_simp; ring
    unfold odds; rw [this]; field_simp
  rw [h ha hb, h hc he, h ha hc, h hb he]; field_simp

/-- **An odds ratio survives a case-control study.** Such a study picks sick people with rate `s` and healthy ones with
    rate `t`; its odds ratio is still the one in the population. (Its shares are not, and nor is a relative risk.) -/
theorem OR_case_control {a b c e s t : ℝ} (hb : 0 < b) (hc : 0 < c) (he : 0 < e) (hs : 0 < s) (ht : 0 < t) :
    ((s * a) / (t * b)) / ((s * c) / (t * e)) = (a / b) / (c / e) := by field_simp

end OSBayN
