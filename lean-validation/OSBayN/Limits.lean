import OSBayN.Formulas
import Mathlib.Tactic.NormNum

/-! # What is NOT valid: counterexamples with exact numbers

Each one is a small made-up population, worked out exactly. One counterexample is enough to show that the shortcut
it describes is wrong in general. -/

namespace OSBayN

/-- **A relative risk is not an odds ratio.** Starting chance 20%, true relative risk 3: the chance is 60%. Entered as an
    odds ratio it would come out as 3/7 (43%). -/
theorem RR_is_not_OR : (1/5 : ℝ) * 3 = 3/5 ∧ chance (odds (1/5) * 3) = 3/7 := by
  unfold chance odds; norm_num

/-- **Relative risks can run past 100%**, and then the held value no longer has the reported ratio: 40% × 2 × 2 is held
    at 100%, which is 1.25 times 80%, not 2 times. -/
theorem capped_RR_loses_ratio : min 1 ((2/5 : ℝ) * (2 * 2)) = 5/4 * min 1 ((2/5 : ℝ) * 2) := by norm_num

/-- **Unadjusted odds ratios of overlapping risk factors count the same thing twice.**
    1000 people; shares: both A and B 40%, only A 10%, only B 10%, neither 40%. Only A matters: the chance is 1/2 with A
    and 1/10 without; B does nothing at all. Then: B's unadjusted odds ratio is 287/87 (about 3.3), and the app's rule fed
    with the two unadjusted odds ratios gives a person with both 77% instead of the true 50%. -/
theorem crude_ORs_double_count :
    let withB := ((2/5 : ℝ) * (1/2) + (1/10) * (1/10)) / (1/2)      -- chance among people with B
    let withoutB := ((1/10 : ℝ) * (1/2) + (2/5) * (1/10)) / (1/2)   -- chance among people without B
    let crudeB := odds withB / odds withoutB
    let crudeA := odds (1/2 : ℝ) / odds (1/10)
    3 < crudeB ∧ 3/4 < chance (odds (1/10) * (crudeA * crudeB)) := by
  unfold chance odds; norm_num

/-- **Even without any overlap, an unadjusted odds ratio is not the adjusted one** ("noncollapsibility"). A and B are
    independent, each in half the people, each multiplies the odds by exactly 9, starting chance 1/10. The odds ratio of A
    that a study ignoring B would find is 49/9, about 5.4, not 9. -/
theorem OR_not_collapsible :
    let p := fun k : ℕ => chance (odds (1/10 : ℝ) * 9 ^ k)     -- k of the two factors present
    odds ((p 1 + p 2) / 2) / odds ((p 0 + p 1) / 2) = 49/9 := by
  unfold chance odds; norm_num

/-- **The rate in everybody is not the rate in people without the risk factor.** Half the people have a factor with odds
    ratio 4. Starting from 20% (the whole-population rate, wrongly used as the unexposed rate) gives 35% overall. -/
theorem overall_rate_is_not_the_start : (chance (odds (1/5 : ℝ) * 4) + 1/5) / 2 = 7/20 := by
  unfold chance odds; norm_num

end OSBayN
