"""Your own networks and the app's answers, for the Lean checker.

    python app_check/your_networks.py answers.txt FILE_OR_FOLDER ...     (.dwm files and Excel workbooks)
"""
import random
import sys
from pathlib import Path

from export import write

import dwm

if __name__ == "__main__":
    files = []
    for a in map(Path, sys.argv[2:]):
        files += sorted(f for f in a.rglob("*") if f.suffix in (".dwm", ".xlsx")) if a.is_dir() else [a]
    with open(sys.argv[1], "w") as out:
        for j, path in enumerate(files):
            net = dwm.load(str(path))
            net = net[0] if isinstance(net, tuple) else net
            rng, ids = random.Random(j), list(net.nodes)
            questions = [({}, i) for i in ids]
            questions += [({i: s}, q) for i in ids for s in range(net.nodes[i].n) for q in ids if q != i]
            if len(questions) > 1500:
                questions = questions[:len(ids)] + rng.sample(questions[len(ids):], 1400)
            for _ in range(40 if len(ids) > 1 else 0):          # several findings at once
                q, *found = rng.sample(ids, rng.randint(2, min(9, len(ids))))
                questions.append(({i: rng.randrange(net.nodes[i].n) for i in found}, q))
            asked, skipped = write(net, path.stem.replace(" ", "_"), questions, out)
            print(f"{path.name}: {asked} questions, skipped {skipped}")
