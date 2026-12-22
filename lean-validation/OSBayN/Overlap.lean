import OSBayN.Logistic

/-! # Correcting for risk factors that occur together

Studies often report an odds ratio that is not adjusted for the other risk factors. Multiplying such ratios counts the
shared part twice (`crude_ORs_double_count` in `Limits.lean`). The correction looks for direct effects `b` with which the
network, using how often each combination of factors really occurs, gives back the overall chance and every study's own ratio.

`k` runs over the combinations of factors that occur, `w k` is how common a combination is, and `f k i` is 1 if factor `i`
is present in it (one extra column that is always 1 holds the starting chance). `off k` holds effects that are already
adjusted and stay as they are. Matching a study's ratio means matching the share of people who have both the factor and the
outcome: with the factor's own share and the overall chance known, `calibration_unique` shows that one fixes the other. -/

open Finset

namespace OSBayN

/-- **The correction has at most one answer.** Two sets of direct effects that give back the same study results give the
    same chance for every combination of factors that occurs. -/
theorem overlap_unique {κ ι : Type} [Fintype κ] [Fintype ι] (w : κ → ℝ) (hw : ∀ k, 0 < w k) (f : κ → ι → ℝ)
    (off : κ → ℝ) (b c : ι → ℝ)
    (h : ∀ i, ∑ k, w k * f k i * logistic (off k + ∑ j, f k j * b j) =
              ∑ k, w k * f k i * logistic (off k + ∑ j, f k j * c j)) (k : κ) :
    logistic (off k + ∑ j, f k j * b j) = logistic (off k + ∑ j, f k j * c j) := by
  set B := fun k => off k + ∑ j, f k j * b j with hB
  set C := fun k => off k + ∑ j, f k j * c j with hC
  have diff : ∀ k, B k - C k = ∑ i, f k i * (b i - c i) := by
    intro k; simp only [hB, hC, mul_sub, Finset.sum_sub_distrib]; ring
  have zero : ∑ k, w k * ((logistic (B k) - logistic (C k)) * (B k - C k)) = 0 := by
    calc ∑ k, w k * ((logistic (B k) - logistic (C k)) * (B k - C k))
        = ∑ k, ∑ i, (b i - c i) * (w k * f k i * logistic (B k) - w k * f k i * logistic (C k)) := by
          refine Finset.sum_congr rfl fun k _ => ?_
          rw [diff, Finset.mul_sum, Finset.mul_sum]
          exact Finset.sum_congr rfl fun i _ => by ring
      _ = ∑ i, (b i - c i) * (∑ k, w k * f k i * logistic (B k) - ∑ k, w k * f k i * logistic (C k)) := by
          rw [Finset.sum_comm]
          refine Finset.sum_congr rfl fun i _ => ?_
          rw [← Finset.sum_sub_distrib, Finset.mul_sum]
      _ = 0 := Finset.sum_eq_zero fun i _ => by rw [h i]; ring
  have nonneg : ∀ k ∈ univ, 0 ≤ w k * ((logistic (B k) - logistic (C k)) * (B k - C k)) := by
    intro k _
    refine mul_nonneg (hw k).le ?_
    rcases le_total (B k) (C k) with hk | hk
    · exact mul_nonneg_of_nonpos_of_nonpos (sub_nonpos.mpr (logistic_mono.monotone hk)) (sub_nonpos.mpr hk)
    · exact mul_nonneg (sub_nonneg.mpr (logistic_mono.monotone hk)) (sub_nonneg.mpr hk)
  have hk := (Finset.sum_eq_zero_iff_of_nonneg nonneg).mp zero k (Finset.mem_univ k)
  rcases mul_eq_zero.mp ((mul_eq_zero.mp hk).resolve_left (hw k).ne') with h1 | h1
  · exact sub_eq_zero.mp h1
  · exact congrArg logistic (sub_eq_zero.mp h1)

end OSBayN
