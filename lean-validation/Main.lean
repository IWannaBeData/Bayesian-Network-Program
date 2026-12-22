import OSBayN.Checker
open OSBayN.Checker

/- Reads networks and the app's answers, recomputes every answer with exact fractions, prints the largest difference. -/
def rat (s : String) : Rat :=
  match s.splitOn "/" with
  | [a, b] => mkRat a.toInt! b.toNat!
  | _ => (s.toInt! : Rat)

def rats (s : String) : Array Rat := if s = "-" then #[] else ((s.splitOn ",").map rat).toArray
def pars (s : String) : List (Nat × Nat) :=
  if s = "-" then [] else (s.splitOn ",").map fun t => match t.splitOn ":" with
    | [a, b] => (a.toNat!, b.toNat!) | _ => (0, 0)

def node (k : Nat) (w : Array String) : Node :=
  let card := w[1]!.toNat!; let kind := w[2]!; let ps := pars w[3]!; let base := rats w[4]!
  let fac := (ps.zip (w.toList.drop 5)).map fun (p, t) => (p.1, p.2, rats t)
  { card, prob := match kind with
      | "T" => tableProb card base k ps
      | "O" => oddsProb card base k fac
      | "R" => riskProb card base k fac
      | _ => noisyProb card base k fac }

def toF (r : Rat) : Float := Float.ofInt (r.num * 10^25 / r.den) / 1e25

def main (args : List String) : IO Unit := do
  let mut nodes : Array Node := #[]
  let mut worst : Rat := 0
  let mut name := ""; let mut worstAt := ""; let mut nets := 0; let mut answers := 0; let mut badRows := 0
  for line in (← IO.FS.lines args.head!) do
    let w := (line.splitOn " ").toArray
    match w[0]! with
    | "NET" => name := line.drop 4 |>.toString; nodes := #[]; nets := nets + 1
    | "N" => nodes := nodes.push (node nodes.size w)
    | "Q" =>      -- Q node evidence answers
      let q := w[1]!.toNat!; let ev := pars w[2]!; let ans := rats w[3]!
      let k := nodes.size
      let l := nodes.toList
      let find := fun x => ev.all fun e => stateOf x k e.1 == e.2
      let pe := total (fun x => if find x then 1 else 0) l []
      let mut sum : Rat := 0
      for a in [0:ans.size] do
        let v := total (fun x => if stateOf x k q == a && find x then 1 else 0) l [] / pe
        sum := sum + v
        answers := answers + 1
        let d := if v ≥ ans[a]! then v - ans[a]! else ans[a]! - v
        if d > worst then worst := d; worstAt := name ++ " | " ++ line
        if args.length > 1 then IO.println s!"{name} node {q} state {a} given {w[2]!}: exact {v} = {toF v}, app {toF ans[a]!}"
      if sum != 1 then badRows := badRows + 1; IO.println s!"does not add up to 1 (sum {sum}, chance of the findings {pe}): {name} {line}"
    | _ => pure ()
  IO.println s!"largest difference x 10^18: {toF (worst * 10^18)}"
  IO.println s!"networks {nets}, answers {answers}, answers that do not add up to exactly 1: {badRows}"
  IO.println s!"largest at: {worstAt}"
