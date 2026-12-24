# Open Source Bayesian Network

OSBayN for short: a free desktop program for building and using Bayesian networks, where every number can carry the
evidence behind it.

Draw how things influence each other, put probabilities on the arrows, and ask questions in both directions: what
happens downstream when you observe something, and what probably caused what you see. Every node and every arrow can
hold its studies, citations, quotes, pictures and files, so a network stays something you can check and defend. It
reads and writes Excel workbooks and the formats of GeNIe, Hugin, Netica and BIF, and exports to Python and R, so
your work never depends on this program.

It runs entirely on your own computer. It is not a web page, needs no account, and sends nothing anywhere.

![The main window with the Late delivery example: the arrow from Heavy traffic to Late delivery is selected, and the Inspector shows its three studies as a forest plot and what the model gives for the pair](docs/images/main-window.png)

## Contents

- [Why another Bayesian network program](#why-another-bayesian-network-program)
- [Features](#features)
- [Getting started](#getting-started)
- [Excel workbooks](#excel-workbooks)
- [Using a network from code](#using-a-network-from-code)
- [File formats](#file-formats)
- [Building the Windows folder](#building-the-windows-folder)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Limitations](#limitations)
- [License](#license)

## Why another Bayesian network program

Tools such as GeNIe, Hugin and Netica calculate well, but the reasons behind the numbers usually live somewhere
else: in a spreadsheet, a folder of PDFs, or someone's memory. This program keeps them together.

- **Evidence lives where it is used.** A study about how heavy traffic affects late deliveries is filed on the arrow
  between those two nodes, with its measure exactly as reported, its interval, the page it came from, a quote and a
  screenshot of the table. The node shows every study on every arrow that touches it.
- **Uncertainty is part of the model.** Any number can have a 95% interval, and the program shows how wide the answers
  become.
- **Nothing is locked in.** The native file is a zip archive with readable JSON inside. A whole network, sources
  included, can go out as an Excel workbook and come back.
- **It explains itself.** A built-in Guide has a page for every feature, each with a worked example.

## Features

### The Playground: the logic first

![The Playground: names in frames by type, all leading to one node, and a filled triangle for a known confounder](docs/images/playground.png)

- A page with names and arrows and no numbers, to think through what leads to what. Type `Rain, Roadworks > Late delivery`, paste a list, or draw.
- It stays quick with **tens of thousands of nodes**: moving, zooming, tidying, undoing and finding take a few hundredths of a second.
- **Known and suspected confounders** as triangles, frames **by type** that keep themselves in order, **isolate** for one node and what it is
  connected to.
- **Lock** it when it is settled and **bring in the real numbers**, each from the network you started with or from a paper on that very
  connection. What has no number says so.

### Building a network

- Nodes with any number of states, arrows, and **sections** (submodels) that fold a group of nodes into one box. Sections
  can sit inside sections, and the Outline, search (Ctrl+K) and a minimap keep large networks navigable.
- **Four ways to fill in a node**, chosen per node:
  - a **probability table**, typed cell by cell, with an optional 95% interval in any cell (`0.9 (0.8-0.95)`,
    `90% (80% to 95%)`, `0.9 ± 0.05` or a count such as `27/30`);
  - **independent causes** (noisy-OR and noisy-MAX): one number per cause plus a background chance;
  - **risk factors**: a baseline risk and the odds ratio or relative risk reported for each factor, with intervals;
  - an **equation** in the parents, such as `logistic(-3.5 + 2.4*late_delivery + 0.012*distance)`. "Build a regression"
    writes a linear or logistic regression from coefficients or odds ratios, so one node does the work of a huge table.
- **Time steps**: nodes that change, a next-step copy that says how a node carries over, any step length, and the
  answer as a curve. For other programs the steps are written out as ordinary nodes.
- **Guards while you build**: an arrow that would close a loop opens a choice (reference-only arrow, one direction, a
  shared cause, time steps); a table node that gets its sixth parent is offered a form with one number per parent; the
  checks list warns when ratios from differently adjusted studies meet in one node.
- Fill a table from a reported measure: sensitivity and specificity, an odds ratio, a relative risk, or counts.
- A **test of a node** models measurement error: a result node built from sensitivity and specificity, separate from
  the truth it measures.
- **Ordered and numeric states** (a scale, or ranges such as 0–10 km), which equations and charts use as numbers.
- **Decision and utility nodes** for comparing options by expected value.
- **Reference-only arrows** record a reported link and its studies without changing any result.
- **Saved nodes**: a personal library of nodes with their numbers and sources, to drop into any network.
- Tidy layout, line-up and spacing tools, undo for every step, and recovery of unsaved work after a crash.

### Evidence and information

- **Sources on everything**: the network, each section, each node and each arrow. A source holds the citation, DOI,
  PMID or link, study type, population, size and follow-up, the measure exactly as reported with its interval and
  p-value, what it was adjusted for, where in the paper it is, a quote, notes, and whether the model uses it.
- **What an arrow holds**: how its two nodes relate in words, any number of studies drawn together on a forest plot,
  which study the model's number comes from, and what the model gives for the pair (risk difference, risk ratio and
  odds ratio worked out from the model, next to the reported values).
- **One study, several places**: a source can be filed on a node and on several arrows at once, and each copy links to
  the others.
- **Pictures and files** (a screenshot of a figure or table, the PDF, a data file) attach to a node, an arrow or a
  single study by button, drag and drop or paste. They are stored inside the network file, or linked when too large.
- Notes, tags with colours, a review status, an evidence grade, a code field (a part number, a category code, an
  ICD-10 code) and **your own fields** on every node and arrow.
- **Evidence Library import**: rows of a findings spreadsheet (one row per reported association) come in as sources and
  draft reference-only arrows, optionally sorted into sections by ICD-10 chapter.
- **Everything about one study in one window**: the number, the quote and the longer passage around it, the pictures with
  their captions, the paper's PDF and every other detail.
- **Study ranking**: when studies disagree you decide what counts most (corrections/retractions, article type, year,
  citations, journal impact factor, sample size, or your own order). Ranking only sorts; retracted papers are marked in
  red everywhere. **Use this number** puts the study you choose into the calculation.
- A **printable report** with one section per node: its numbers, its sources and its figures.

### Asking questions

- Click a node, then click a state to observe it (or double-click the state at once), or use the **yes / no / Unknown**
  buttons on the right. Every other node updates, **forward** (what follows) and **backward** (what probably
  caused it). Answers are exact, from a junction tree. When a network is too dense for that, the nodes marked as
  targets are still calculated exactly, the rest are estimated by sampling (likelihood weighting), and the status bar
  says which is which.
- When a finding moves nothing, the program says why (for example, an arrow whose numbers say it has no effect) and
  offers the fix.
- **Test cases**: a scenario can hold the answers it should give, and one button reruns them all.
- A mark on every arrow, **could something else explain this link?**, that stays silent until a node is set by
  intervention; the answer then lists the arrows on the way that are not marked clean.
- **Uncertain evidence** (an 80/20 reading instead of a certain one), **interventions** ("set" a value, which is not
  the same as observing it), targets and a watch list, the **most likely explanation**, and named **scenarios** compared
  side by side.
- **What to ask next**: unobserved nodes ranked by how much each would tell you about the target.
- **Sensitivity analysis**, **goal seek**, **evidence impact** (how much each finding moved the target), a **conflict**
  measure for findings that do not fit together, and **why are these two connected?** (the open paths between two nodes).
- **Error bars**: the intervals on the numbers are carried through to every answer and drawn on its bar.

### Seeing what is going on

- Nodes as bars, pies or names. Arrow **thickness and colour** show how strongly and in which direction a parent moves
  its child, and arrows can carry a label such as "OR 3.2 · 3 studies".
- **How a parent changes a node**: a chart of the child's probability at each value of the parent, with a smooth curve
  for an equation and a numeric parent.
- **Heat maps** by probability, by change, by what a node tells about the target, by review status or by tag; a view that
  dims what is already verified; focus on a node's neighbourhood.

### Working with data

- **Update from new data**: blend a file of cases into the tables, treating the current numbers as prior knowledge worth a
  number of cases you choose. Rows with missing values are used through expectation-maximization. The change is shown
  before it is applied, can be limited to some nodes, and leaves verified nodes alone.
- **Test the model against cases** (accuracy, calibration, ROC), **score a file of cases**, and **generate cases** from
  the model.

### Files and code

- **Excel workbooks** in and out, with everything in them (see below).
- Open and save GeNIe, Hugin, BIF, XMLBIF and Netica files; export UAI, GraphML and DOT; export the canvas as PNG, SVG
  or PDF.
- **Export to code**: a standalone Python script that needs only NumPy and answers queries by itself, a pgmpy script,
  or an R script for bnlearn.
- **Merge** another network or a workbook into the open one, or take a selection out as a network of its own.
- Every node has a short identifier (`late_delivery`) for use in equations, in the built-in Python console and from
  your own code.

### Scale

Networks of thousands of nodes open, calculate and stay navigable. Exact calculation is used whenever the network
allows it. Denser networks are sampled in batches that keep only running totals, so memory does not grow with the
number of samples and stays under a limit you set (15 GB to start with). On a 4-core test machine a network of 3,000
nodes and 4,460 arrows that is too dense for exact calculation took about 2 seconds and 115 MB per answer, 30,000 nodes
about 25 seconds, and 200,000 nodes about three minutes within 3.5 GB. Large networks are calculated in the
background, and their answers are saved with the file.

A node may have hundreds of causes. When each of them comes with a ratio, the chance depends on one sum, and that is
calculated exactly through a few hundred waves instead of a table that doubles with every cause (`dwm/core/waves.py`):
138 linked causes take a few hundredths of a second.

Rare events are estimated from the chance in each sample, not by counting, each sampled answer says how well it is
known, and **Calculate until precise** runs on until the answers are known as closely as you ask.

![The Sources tab of the node Late delivery: one study about the node itself, then the studies grouped by the arrow they belong to, each with its reported measure and interval, a picture attached to one of them, and links to the other places that cite the same paper](docs/images/sources.png)

## Getting started

### On Windows, without installing anything

A ready-to-run Windows folder contains its own Python, NumPy and Qt. Put the folder anywhere and double-click
`Start OSBayN.bat`. On its first start the program puts a shortcut called OSBayN, with its icon, into the folder; use
that from then on. The Help menu can add a desktop shortcut and a Start menu entry, and make `.dwm` files open with the
program.

The program deliberately has no `.exe` of its own: it runs under the signed `pythonw.exe` in the folder, so Windows
Smart App Control does not block it. See [Building the Windows folder](#building-the-windows-folder) to make the folder
yourself.

### From source, on any system

You need Python 3.11 or newer.

```
git clone https://github.com/IWannaBeData/Bayesian-Network-Program.git
cd Open-Source-Bayesian-Network
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # on Windows: .venv\Scripts\pip install -r requirements.txt
.venv/bin/python -m dwm                          # on Windows: .venv\Scripts\python -m dwm
```

`python -m dwm some-network.dwm` opens a file directly. `pip install .` also works and adds an
`open-source-bayesian-network` command.

### First steps

1. Press **F1** for the Guide.
2. Open `examples/Late delivery (made-up numbers).dwm` from this repository. It is a made-up example with everything in it: sections, an equation node,
   risk factors with intervals, independent causes, and arrows that hold several studies.
3. Click *Late delivery*, then click **yes** on it. *Heavy traffic* rises from 32.4% to 57.1%: the network reasons backward from what
   you observed.
4. Click the arrow from *Heavy traffic* to *Late delivery* to see its studies and what the model gives for the pair.
5. Double-click empty canvas to add a node (its name is typed straight into the node), drag from one node to another
   to draw an arrow, and type the two numbers it asks for (how likely the outcome is without the cause, and with it, or a
   ratio from a study). Drag the empty background to move around;
   scroll to zoom.

![The equation node Customer complaint: its formula, the table it works out to, and a chart of how the chance of a complaint changes with whether the delivery was late](docs/images/equation.png)

## Excel workbooks

A workbook holds a whole network as plain tables, one sheet per kind of thing, so a network can be built or changed in
Excel and brought back with everything attached. Drop a workbook on the window, or use File > Open.

| Sheet | One row per | Holds |
| --- | --- | --- |
| Read me | | What every sheet and column means |
| Network | | Name, description, notes, your own fields |
| Nodes | node | Name, identifier, section, states, how it is defined, its equation, notes, tags, status, your own columns |
| Connections | arrow | From, To, whether it is used in the calculation, how the two relate, label |
| Sources | study | Filed on a node (Node) or on an arrow (From and To), every field of the source, values exactly as typed, with columns for a longer quote and the PDF (kept as a link) |
| Probabilities | number | Table numbers, each with the parent states it applies to and an optional interval |
| Model numbers | number | Baselines, odds ratios and background chances of nodes not defined by a table; "Only when" holds the situation a ratio is for |
| Files | file | Pictures and files, kept in a folder named after the workbook, next to it |
| Program data | | Layout and settings, so a round trip loses nothing |

Hand-typed workbooks are welcome. Columns are found by their header, in any order. A single sheet with two columns,
**From** and **To**, is already a network: each name becomes a yes/no node and each row an arrow. Add Citation,
Measure, Value, 95% low and 95% high, and each row is also a study on its arrow. A column the program does not know
becomes a field of your own. After reading, a short summary lists what came in and anything that could not be placed,
such as a misspelled node name or an arrow that would close a loop (kept as reference-only).

[examples/Example network workbook.xlsx](examples/Example%20network%20workbook.xlsx) is the Late delivery example written
as a workbook, with its picture in the folder beside it. The same example as a network file is
[examples/Late delivery (made-up numbers).dwm](examples/Late%20delivery%20(made-up%20numbers).dwm).

## Using a network from code

The engine works without the window:

```python
import dwm

net = dwm.load("my network.dwm")           # also .xlsx, .xdsl, .net, .bif, .xml, .dne, .json
net["heavy_traffic"].observe("yes")
print(net.query("late_delivery"))           # {'yes': 0.122..., 'no': 0.877...}
print(net["late_delivery"].p("yes"))

# evidence and interventions can also be passed directly
net.query("late_delivery", {"complaint": "yes"}, do={"breakdown": "yes"})
```

Inside the program, the **Console** panel gives the same access to the open network, where it is called `net`. The
exported Python script answers queries with NumPy alone, so a network can run where this program is not installed.

## File formats

| Format | Open | Save | Notes |
| --- | :---: | :---: | --- |
| `.dwm` (this program) | yes | yes | A zip archive: `model.json` (readable JSON) and the embedded files |
| Excel workbook `.xlsx` | yes | yes | Everything, including sources and files; CSV and TSV tables open too |
| JSON | yes | yes | The same content as `.dwm`, without embedded files |
| GeNIe / SMILE `.xdsl` | yes | yes | |
| Hugin `.net` | yes | yes | Also read by SamIam, pgmpy, bnlearn and pyAgrum |
| BIF, XMLBIF | yes | yes | bnlearn, pgmpy, pyAgrum |
| Netica `.dne` | yes | yes | |
| UAI | | yes | For research solvers |
| GraphML, DOT | | yes | Structure only, for yEd, Gephi, Cytoscape and Graphviz |
| Python script | | yes | Standalone (NumPy only), or a pgmpy script |
| R script | | yes | bnlearn |
| Spreadsheets (CSV) | | yes | Nodes, arrows, tables and sources as separate files |
| Picture | | yes | PNG, SVG or PDF of the canvas |

The other programs' formats cannot hold sources, notes or figures. When exporting to them, the program writes those into
a companion `name.info.json` file beside the export and reads it back if that file is opened again while the companion
is still beside it (the numbers always come from the imported file). Independent-cause, risk-factor and equation nodes are
exported as their full tables, and time steps are written out step by step, so every program works out the same numbers.
Findings are not part of an export.

![The network after observing a late delivery, with arrow strength shown, and the Guide open on the right](docs/images/evidence-and-guide.png)

## Building the Windows folder

`packaging/build_windows.py` assembles the ready-to-run folder on any system with Python 3.10 or newer. It takes the
official Python package for Windows (the `python` package on nuget.org) and the Windows wheels of NumPy,
PySide6-Essentials and shiboken6:

```
python packaging/build_windows.py --nupkg python.3.13.x.nupkg --wheels wheels --out dist
```

The result is one folder of about 130 MB: `runtime\` (Python with NumPy and Qt, unmodified), `app\` (this source, as
readable Python), the start script, a self-check (`runtime\python.exe app\selfcheck.py`), a read-me and the licenses.
The script stops if a bundled file needs a DLL that was left out.

## Tests

```
pip install pytest
QT_QPA_PLATFORM=offscreen python -m pytest tests     # on Windows the variable is not needed
```

There are about 1,300 tests. The engine is checked against hand-worked textbook results and brute-force enumeration; every file
format, the Excel workbook included, makes a round trip; every Guide example runs; and the numbers quoted in the Guide
are recomputed. A sweep (`tests/test_sweep.py`) uses every menu command, every right-click entry and every control of
the Inspector on several networks, with dialogs answered both ways, and makes hundreds of random mouse and keyboard
actions on the canvas. After each step it checks that the canvas agrees with the network, and at the end that undo
and redo go all the way back and forth. `DWM_SWEEP=full` makes the sweep longer. The window tests run without a
screen.

The rules behind the calculations are also proven in Lean 4, and an exact checker recomputes answers with fractions: see
[lean-validation](lean-validation).

## Project layout

| Folder | What it holds |
| --- | --- |
| `dwm/core` | The network model, exact and sampling inference, analysis, learning from data, layout |
| `dwm/io` | The `.dwm` file, the Excel workbook, GeNIe, Hugin, BIF, XMLBIF, Netica, UAI, JSON, CSV, and the code export |
| `dwm/gui` | The window: canvas, Inspector, panels, Evidence Library, Guide |
| `dwm/examples.py` | The example networks used by the Guide |
| `dwm/winshell.py` | Windows shortcuts, taskbar relaunch and the `.dwm` file association, through ctypes |
| `tests` | Automated checks of the math, the file formats and the window |
| `lean-validation` | Proofs in Lean 4 that the calculation rules are valid, and an exact checker of the answers |
| `packaging` | The start script, the self-check and the script that assembles the Windows folder |
| `examples` | The Late delivery example as an Excel workbook |

The package is called `dwm` and the file extension is `.dwm` for historical reasons: the program began as
"Diagnostic Web Modeler", a tool for networks of diagnoses and risk factors. Its health features (the health example,
tests with sensitivity and specificity, ICD-10 codes and sorting) are still here, alongside the general ones.

## Limitations

- Descriptions and notes are plain text.
- UAI, GraphML, DOT, Python and R are export only.
- The ready-to-run folder is for Windows. On macOS and Linux the program runs from source.
- Very dense networks fall back to sampling, which gives approximate answers (marked as such, each with how well it is
  known).
- Sampling uses one processor core and no graphics card.
- Undo and redo of a network with its numbers slow down with size: well under a second at 5,000 nodes, about 8 seconds at
  30,000, longer above. (In the Playground they do not.)
- A sampled answer for a rare result that needs two rare parents at once, when those two go together, stays rough; its
  error bar says so. Exact calculation (targets only, or a less tangled network) gives the sharp number.
- Time steps are calculated by writing every step out, so the size is the number of changing nodes times the steps.

## License

The program is released under the [MIT License](LICENSE). It is built on Python, [Qt for Python
(PySide6)](https://doc.qt.io/qtforpython/) under the LGPL, and [NumPy](https://numpy.org) under the BSD license. The
licenses of the bundled components are in `packaging/LICENSES.txt` and travel with the Windows folder.
