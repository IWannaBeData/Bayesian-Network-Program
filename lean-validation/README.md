# Lean validation

Machine-checked proofs, in [Lean 4](https://lean-lang.org), that the rules this program uses to calculate chances are
valid, and an exact checker that recomputes the program's own answers with fractions, so nothing is rounded.

There are 62 theorems. None uses `sorry` (Lean's word for a skipped proof), and they rest only on Lean's standard axioms.

## What is proven

| Rule in the program | Theorem | File |
| --- | --- | --- |
| All chances of a network add up to exactly 1 | `joint_sums_to_one` | `Network.lean` |
| The network gives each node exactly the chances in its table | `table_is_respected` | `Network.lean` |
| Odds ratios: the rule reproduces every odds ratio, and is the only rule that does when factors do not interact | `oddsRule_reproduces`, `oddsRule_unique` | `Formulas.lean` |
| Relative risks: exact until the product passes 100%, where it is held | `riskRule_reproduces` | `Formulas.lean` |
| Independent causes (noisy-OR) equal "at least one cause succeeds" | `noisyOr_is_the_mechanism` | `Formulas.lean` |
| Nodes with several states: chances add up to 1 and each state keeps its own ratio | `states_sum_to_one`, `states_ratio` | `Formulas.lean` |
| Straight-line regression, and quantities split into ranges | `line_exact`, `ranges_sum_to_one`, `range_error` | `Formulas.lean` |
| Bayes' rule in odds form | `bayes_odds` | `Formulas.lean` |
| Logistic regression is the same thing as the odds ratio rule | `oddsRule_is_logistic` | `Logistic.lean` |
| A number such as age: each unit multiplies the odds by the same factor | `per_unit` | `Logistic.lean` |
| A hazard ratio of 1 or more, used as a relative risk, can only overstate the chance | `hazardChance_le_risk` | `Hazard.lean` |
| Relative risks where every cause has its own chance (planned for version 1.7): one cause alone gives exactly its relative risk, the chance never passes 100%, and it is never more than multiplying gives | `ownChance_one_raises`, `ownChance_one_lowers`, `ownChance_mem`, `ownRaise_le_mul` | `OwnChance.lean` |
| Correcting unadjusted odds ratios for risk factors that occur together has at most one answer (a method being tried out, not in the program yet) | `overlap_unique` | `Overlap.lean` |
| The exact checker equals the full sum over every combination | `total_eq_bruteForce` | `Checker.lean` |

`Limits.lean` holds counterexamples: what is **not** valid. A relative risk is not an odds ratio, relative risks lose
their meaning once they pass 100%, and unadjusted odds ratios of overlapping risk factors count the same thing twice.

## What is not proven

- That the numbers typed into a network are right, or that its arrows point the right way.
- That the Python code has no bugs. The checker compares particular answers; it does not cover every possible network.
  `app_check/export.py`, which hands the networks to the checker, is ordinary code too.
- Sampling, time steps, uncertainty runs, and nodes defined by an equation are not covered by the checker.

## Check the proofs

Install Lean with [elan](https://github.com/leanprover/elan), then in this folder:

```
lake exe cache get
lake build
```

`lake exe cache get` downloads the ready-made Mathlib library; without it the first build takes much longer. If
`lake build` ends without an error, every proof has been checked.

## Check the program's answers

With the program's Python requirements installed, in this folder:

```
python app_check/random_networks.py answers.txt
lake exe check answers.txt
```

If the checker cannot be compiled on your machine, `lake env lean --run Main.lean answers.txt` does the same, only slower.

Use `python app_check/your_networks.py answers.txt FILE_OR_FOLDER` for your own networks. The checker prints the largest
difference between the program's answers and the exact ones.

"Answers that do not add up to exactly 1" are normal: the program's numbers are rounded at about the 16th digit, and it
gives no answer when a finding cannot happen. Those lines must read `chance of the findings 0`.

Result for version 1.5.2: 17,958 answers on the 400 random networks agree with the exact ones to within 0.0000000000000005.
