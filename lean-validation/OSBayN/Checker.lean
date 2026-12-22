/-
  An exact checker for Bayesian networks, in plain Lean 4 (no libraries).

  Every number is a fraction, so nothing is ever rounded. `total` is what runs. `total_eq_bruteForce`
  proves that it always equals the textbook definition: go through every possible combination of all
  nodes, multiply the conditional probabilities, and add up.
-/
namespace OSBayN.Checker

/-- A node as the checker sees it: how many states it has, and the chance of each state given the states
    of the nodes before it. `x` lists those states, the most recent node first. -/
structure Node where
  card : Nat
  prob : List Nat → Nat → Rat

/-- Sum of `f 0 + f 1 + ... + f (n-1)`. -/
def sumTo (n : Nat) (f : Nat → Rat) : Rat :=
  match n with
  | 0 => 0
  | n + 1 => sumTo n f + f n

/-- What the program runs: nested sums, skipping branches whose chance is zero. -/
def total (g : List Nat → Rat) : List Node → List Nat → Rat
  | [], x => g x
  | nd :: rest, x => sumTo nd.card fun a =>
      let p := nd.prob x a
      if p = 0 then 0 else p * total g rest (a :: x)

/-- Every combination of states of the nodes in the list, put in front of `x`, with its joint probability:
    the product of all the conditional probabilities. -/
def combos : List Node → List Nat → Rat → List (List Nat × Rat)
  | [], x, w => [(x, w)]
  | nd :: rest, x, w => (List.range nd.card).flatMap fun a => combos rest (a :: x) (w * nd.prob x a)

/-- The textbook definition: add up (joint probability × g) over all combinations. -/
def bruteForce (g : List Nat → Rat) (nodes : List Node) (x : List Nat) (w : Rat) : Rat :=
  ((combos nodes x w).map fun c => c.2 * g c.1).sum

theorem sumTo_eq (n : Nat) (f : Nat → Rat) : sumTo n f = ((List.range n).map f).sum := by
  induction n with
  | zero => simp [sumTo]
  | succ n ih => simp [sumTo, List.range_succ, ih, Rat.add_zero]

theorem mul_sumTo (w : Rat) (n : Nat) (f : Nat → Rat) : w * sumTo n f = sumTo n fun a => w * f a := by
  induction n with
  | zero => simp [sumTo]
  | succ n ih => simp [sumTo, Rat.mul_add, ih]

theorem sum_flatMap (l : List Nat) (f : Nat → List (List Nat × Rat)) (h : List Nat × Rat → Rat) :
    ((l.flatMap f).map h).sum = (l.map fun a => ((f a).map h).sum).sum := by
  induction l with
  | nil => simp
  | cons a t ih => simp [ih, List.sum_append]

/-- **The checker is right**: for every network, every g and every starting point, the number it computes is
    the full sum over all combinations. -/
theorem total_eq_bruteForce (g : List Nat → Rat) (nodes : List Node) :
    ∀ (x : List Nat) (w : Rat), w * total g nodes x = bruteForce g nodes x w := by
  induction nodes with
  | nil => intro x w; simp [total, bruteForce, combos, Rat.add_zero]
  | cons nd rest ih =>
    intro x w
    simp only [total, bruteForce, combos, sum_flatMap]
    rw [mul_sumTo, sumTo_eq]
    congr 1
    apply List.map_congr_left
    intro a _
    have h := ih (a :: x) (w * nd.prob x a)
    simp only [bruteForce] at h
    rw [← h]
    by_cases hp : nd.prob x a = 0
    · simp [hp]
    · simp [hp, Rat.mul_assoc]

/-- The chance of `event` given `finding` = P(event and finding) / P(finding). -/
def conditional (nodes : List Node) (event finding : List Nat → Bool) : Rat :=
  total (fun x => if event x && finding x then 1 else 0) nodes [] /
  total (fun x => if finding x then 1 else 0) nodes []

theorem conditional_right (nodes : List Node) (event finding : List Nat → Bool) :
    conditional nodes event finding =
      bruteForce (fun x => if event x && finding x then 1 else 0) nodes [] 1 /
      bruteForce (fun x => if finding x then 1 else 0) nodes [] 1 := by
  simp only [conditional, ← total_eq_bruteForce, Rat.one_mul]

/-! ### How a node's chances are made from the numbers that were typed in -/

/-- The state of node `i` when `k` nodes have been decided (`x` has the most recent first). -/
def stateOf (x : List Nat) (k i : Nat) : Nat := x.getD (k - 1 - i) 0

/-- A table: one row per combination of the parents (last parent fastest), scaled so that a row adds up to 1. -/
def tableProb (card : Nat) (cells : Array Rat) (k : Nat) (parents : List (Nat × Nat)) (x : List Nat) (a : Nat) : Rat :=
  let row := parents.foldl (fun r p => r * p.2 + stateOf x k p.1) 0
  let s := sumTo card fun b => cells.getD (row * card + b) 0
  cells.getD (row * card + a) 0 / s

/-- Product of the parents' ratios that apply to outcome state `a`. `fac` holds for each parent: its position, its
    number of states, and a ratio for every (parent state, outcome state except the last). -/
def ratioProd (card k : Nat) (fac : List (Nat × Nat × Array Rat)) (x : List Nat) (a : Nat) : Rat :=
  fac.foldl (fun r f => r * f.2.2.getD (stateOf x k f.1 * (card - 1) + a) 1) 1

/-- "Risk factors" with odds ratios: odds = starting odds × the odds ratios. The last state is the reference. -/
def oddsProb (card : Nat) (base : Array Rat) (k : Nat) (fac : List (Nat × Nat × Array Rat)) (x : List Nat) (a : Nat) : Rat :=
  let odds := fun b => base.getD b 0 / base.getD (card - 1) 1 * ratioProd card k fac x b
  let den := 1 + sumTo (card - 1) odds
  if a = card - 1 then 1 / den else odds a / den

/-- "Risk factors" with relative risks: chance = starting chance × the relative risks, held at 100%. -/
def riskProb (card : Nat) (base : Array Rat) (k : Nat) (fac : List (Nat × Nat × Array Rat)) (x : List Nat) (a : Nat) : Rat :=
  let p := fun b => base.getD b 0 * ratioProd card k fac x b
  let s := sumTo (card - 1) p
  let top := if s > 1 then s else 1
  if a = card - 1 then 1 - s / top else p a / top

/-- "Independent causes" (noisy-OR; noisy-MAX with more states): each cause gives its own state, the strongest wins.
    `z` holds for each parent the row of chances for every parent state. -/
def noisyProb (card : Nat) (leak : Array Rat) (k : Nat) (z : List (Nat × Nat × Array Rat)) (x : List Nat) (a : Nat) : Rat :=
  let cum := fun (y : Nat) =>   -- chance that no cause gives a state stronger than y
    (sumTo card fun b => if b ≥ y then leak.getD b 0 else 0) *
    z.foldl (fun r f => r * sumTo card fun b => if b ≥ y then f.2.2.getD (stateOf x k f.1 * card + b) 0 else 0) 1
  cum a - (if a + 1 < card then cum (a + 1) else 0)

end OSBayN.Checker
