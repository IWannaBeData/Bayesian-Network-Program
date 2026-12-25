# Changelog

## 1.11.2 (25 December 2026)

- **What you decide in Excel goes into the Playground with one click.** A list of papers can belong to a workbook in the same folder (its setting
  `choices` names it). Whatever says *Put it in* there, in a column whose heading ends in *decision*, goes in with one button above the list: "Put in the
  12 you chose in Excel". The column can also stand in the list itself. Such a list opens straight in the Playground, on an empty page.
- **Papers stand in the order of their list**, and the number that comes in is the first one of that order. The list sets how papers rank; article types
  that count the same can stand on one line, with ; between them.
- Each paper says what its number compares (a column *What was compared*). One that is only about some people (*Only about*) waits until it is picked.
- Several connections that are put on the page together stand in their order from the top down, and more than two columns hold in frames by type.
- A share says what it is the share of where that is not a plain yes ("male 48.3%"), and the window of a paper says whether its number is the one in use.
- What everything leads to stays in sight when the numbers come in: the card beside it is short and names many missing numbers when one asks for them,
  in a small box its whole name stands above it, and from far out its number stands beside its name. The mark of a missing number is easier to see.
- Fixed: the mark in front of a paper could stand on another one than the paper whose number was on the arrow.
- Fixed: the boxes of a network made from a page could stand further apart after it was closed and opened again.

## 1.11.1 (25 December 2026)

- **What has no number is left out, and the answer says so.** An arrow nobody has a number for changes nothing until it has one; until now
  everything behind it lost its answer. When a finding could reach an answer along such an arrow only, the answer waits and says for which number.
  A box in the list of gaps turns this off.
- **How common something is stays what was said.** In a network made from a page of the Playground, another cause, another paper, or typing how
  common a cause is no longer moves how common the outcome is in everybody. Only its chance without any cause moves, and a line says so.
- Quicker where a page is very densely linked: with 390 nodes, bringing the numbers in again after one more arrow takes a second, not one minute.
- The Playground's bar never hides its last buttons. In a window of medium width "Bring in the real numbers" could slide out of sight.
- A paper whose number compares something else than an arrow does ("per 5 km more") can be marked so in a list of papers, in a column called
  *Does not fit the arrow*. It stays in the list, says why it cannot be used, and never gives the number.
- The papers of a connection tell under the pointer whom they looked at, what they compared and what they adjusted for.
- Selecting everything in a large network takes 0.01 seconds; with 400 nodes it took 2.
- Looking for a node moves the page no more than needed.
- Fixed: the first finding after opening a network did not always show which boxes it changed.
- Fixed: a command from the menu, used while a name was still being typed, could stop with an error. The name is kept first now.
- Fixed: a ratio that is typed lets go of the paper the one before came from, and one that is typed on an arrow without a number counts at once.
- Fixed: a relative risk that has to stand as an odds ratio is worked out again when the chance without any cause is typed.
- Fixed: an arrow that is drawn in the network itself gets its paper's number the next time the numbers are brought in, and a paper's number that
  is refused leaves nothing behind.

## 1.11.0 (24 December 2026)

- The **Playground** (the button above the canvas, or Ctrl+P): a page with names and arrows and nothing else, to think through what leads to what.
  Type `Rain, Roadworks > Late delivery` and it is there. It stays quick with tens of thousands of nodes: with 50,000 nodes and 150,000 arrows a
  step of dragging takes 0.015 seconds, tidying 0.1 and undo 0.02 on a 4-core machine without a graphics card.
- A **known confounder** (a filled triangle) and a **suspected** one (dashed, kept but never counted): click the button, an arrow, and the third thing.
- **By type** puts everything into a frame per type and keeps it in order while the page grows. **Isolate**, **Tidy**, folding, moving and undo work on
  thousands of nodes at once. A list or two columns from a spreadsheet can be pasted.
- **Papers** shows the connections of any network or workbook as a list to pick from, and which paper's number is to be used.
- **Lock** the page, or single nodes, when the logic is settled, and **bring in the real numbers**: only from the network one started with or from a paper
  on that very connection. Where there is none a red ! says so. The network one started from is never changed.
- A node with very many causes is **calculated exactly**. When every cause has its own ratio the table is not written down any more, so 15, 100 or 400
  causes make no difference; until now 25 causes were too many and the answer was an estimate.
- Quicker: a network of 400 nodes opens in 2 seconds instead of 7, and while answers are estimated the error bars are worked out beside the window, which
  used to stand still for them after every click.
- Linked files, recent files and the folders of the file windows are found again after their folder was moved together with the network.
- Fixed: with a hundred causes the program said that no arrow makes a difference, and with 64 or more the arrows lost their colors and thickness.
- Fixed: typing how common something is after its risk factors were there gave slightly different numbers from one time to the next.
- Fixed: opening another network while marks of changed answers were still showing could stop with an error. "Odds ratio (OR)" written out was not
  understood as an odds ratio, and "adjusted for age" counted for a node called "Age at first ...".

## 1.10.2 (23 December 2026)

- Test accuracy: a column of exact numbers ("Age") is put into the ranges of a node ("Age group": 18 to 24, 25 to 34, ...), also when the file has
  coarser groups of its own.
- Fixed: a group without a single case, such as the youngest, no longer makes the test leave out the whole column.
- A share given in percent reads "15.8%".

## 1.10.1 (23 December 2026)

- Isolate shows the number that holds with what is known: "now OR 11.5" once a place, for example, is chosen. Corrections of several numbers
  at once are written as ranges, and a relative risk that is used as an odds ratio says so.
- The picture appears at once in very large networks; the panels beside it follow.
- A paper whose number is only in its sentence shows the sentence instead of "No number".

## 1.10.0 (23 December 2026)

- Isolate (Ctrl+I): click a node and see only what leads to it and what it leads to, with the number of each connection on its line. A corrected
  number is purple; click it for the paper and the reason. Mark each connection as Makes sense, Not sure or Wrong, and step to the next one. The
  picture can be copied or saved. On from the start in networks of more than 60 nodes.
- Test accuracy, person by person: everything known about somebody is set, the outcome is left unknown, and the chance is compared with what is
  real: calibration curve, regression line, and how well people are told apart. Columns that give the answer away are left out by themselves.
- Test accuracy, what goes together: how often every two things are found in the same person, really and in the network.

## 1.9.0 (22 December 2026)

- Data > Test accuracy replaces "Test against cases": add one or more tables of real people (or a whole folder), choose the outcome, and see for each
  table how far the network is off, how well it ranks people, and a picture of the real share and the network's answer per group.
- Survey weights are used, a yes/no column can stand for one state of a node, columns can be matched by hand, and the results can be saved
  as a workbook.

## 1.8.1 (22 December 2026)

- Fixed: "Open" (the button, File > Open and Ctrl+O) stopped with an error since 1.6.0. No button or menu entry can hand its command a wrong value
  this way any more, and opening is now tested with the real file window.

## 1.8.0 (22 December 2026)

- An arrow's number can depend on another node: it counts only in some situations, is another number there, or one number stands for two causes
  together ("both", "either or both"), or an interaction term is multiplied on top. Open an arrow and click "Depends on another node…".
- The arrow shows the number that counts with the findings as they are, and "no effect now" when it is switched off.
- Click a node: the nodes it is directly connected to and their arrows stand out, the next ones less, and the rest fades step by step. A click
  beside it brings everything back.
- Workbooks: the sheet "Model numbers" has the columns "Only when", "Source ID" and "Note".

## 1.7.3 (22 December 2026)

- "These findings together" at the bottom of the window (and the conflict measure and the most likely picture, which use the same
  number) no longer count risk factors whose chance nobody gave. Each of them made the findings look twice as rare.
- Marked targets in very large networks: such a risk factor counts as absent there too, as everywhere else.

## 1.7.2 (22 December 2026)

- Estimated answers in very large networks: what the findings leave no choice about is fixed before anything is drawn. Rare
  findings that used to leave 5 of 20,000 simulated cases usable, with answers of exactly 0%, now leave thousands.
- When fewer than 400 simulated cases are usable, up to ten times as many are drawn. When fewer than 100 are usable even then,
  the bar at the bottom says "Too few usable samples" and why.

## 1.7.1 (22 December 2026)

- The double-counting check compares an arrow with its study's number also when the measure has a remark, as in "OR (matched
  case-control)". Before, a number that was corrected by hand passed for the study's own, and could be corrected twice.

## 1.7.0 (22 December 2026)

Double counting

- Analyze > Check for double counting (also in the Sensitivity panel) lists every arrow whose number may be in the network
  twice: the arrow A -> C beside a way A -> B -> C, two causes that share a cause, two causes joined by a dotted "maybe
  connected" line. Each is marked "Accounted for", "Not accounted for" or "Can't tell", with the reason, from what its study says
  it adjusted for, was mediated for, and whom it looked at. The arrows light up on the network. Looking changes no number.
- What can be done, one line at a time and only when asked: use one study that reports the groups (only A, only B, both); take
  out of the arrow what goes through the others, so that the whole network gives the study's number once; say how often two
  causes go together, so that a dotted line can be counted. "Put the paper's number back" and Ctrl+Z undo it. Numbers that were
  already adjusted are never corrected again.
- "Give every cause its own chance": relative risks no longer multiply past 100%. One cause alone gives exactly what it gave
  before. In a workbook: Defined by = "risk factors, own chances".
- A study has three new fields, also in the workbook: "Mediated for", "Not mediated for" and "Methods section".
- Saying how often two causes go together keeps how common everything after them is, and works the other arrows into the
  same node out again, so that each still gives its study's number.

Nodes with very many arrows

- A node defined by ratios, by a chance for each cause or by an equation can have 50 arrows and more, be saved and opened
  again, also as a workbook. A table with no room for one more arrow says so before anything changes.

## 1.6.0 (22 December 2026)

Medical mode

- View > Medical mode, or a click on the mode at the bottom of the window, sorts the nodes the way a visit note is laid
  out: Demographics, Signs, Symptoms, Vital signs, Lab work, Imaging and other tests, Medications, Allergies,
  Immunizations, Medical history, Procedures, Family history, Social history, Risk scores, Diagnoses, Complications,
  Outcomes. The type is worked out from the evidence type and the name until you pick one. No number changes.
- Import and Export to Excel show the switch, and how many nodes each type gets. In the workbook the type is the new
  column "Diagnostic type". A workbook that has it opens in medical mode.
- Without medical mode the list of types is general: cause, condition, measurement, action…

Grouped by type

- The Outline lists the nodes under their types. A click on a type folds it.
- Network > Group by type puts the nodes of one type together on the canvas, in a light frame with a name. A medical
  workbook that comes from elsewhere opens this way.

More room

- The side panels start narrower and can be dragged much narrower. The strips beside the canvas fold them away.

## 1.5.2 (22 December 2026)

- Build a regression has a graph: the curve moves while the numbers are typed. Data points with error bars can be typed,
  pasted or dragged beside it, a line is fitted through them, and "Use my line" fills in the coefficients. Nothing in the
  network changes before "Use this equation". "Hide graph" is remembered.
- The program opens on an empty canvas. The start card, the example networks, the example workbook and the "Show me" links
  are gone. Recent files are under File > Open recent.

## 1.5.1 (22 December 2026)

- A quantity cut into just two ranges, with an equation: the equation's number is now the quantity itself and falls in one
  of the ranges, as it always did with three ranges or more. It used to be read as a chance and held between 0 and 1.
  logistic(...), noisy_or(...), clip(x) and other formulas that say they are a chance still are one, and yes/no nodes are
  as they were.
- Graph: no guide line left behind after a point is dragged.

## 1.5.0 (22 December 2026)

One number, one paper

- A node says how common it is; an arrow says what it does. Each number comes from one selected paper, and while a paper is
  selected there is nothing else to fill in. Pick another from the list, write a new one down, or just guess: the number
  stays and the box opens.
- An equation from a paper is shown as an equation. Selecting another paper and coming back brings it back.
- On a node with causes, a paper's share is the share in everybody; the chance without any cause is worked out from it.
- The panel has three pages: Numbers (or Effect), Papers, and More.

Maybe connected

- A pale band between two nodes that may have something to do with each other. It has no direction and no number and never
  changes a result. Its page keeps why, the papers, and what came of it; one click makes it an arrow.
- An Excel workbook lists them on the sheet "Maybe connected". Analyze > Gaps lists the ones still to check.

A plain look

- New standard look, "Plain": white, thin gray lines, one blue, yellow only for what you set. The earlier looks stay under
  View > Look > Theme.
- Arrows run in straight pieces with corners, out of the side of one box and into the side of the next. Causes of one node
  share the last stretch. An arrow goes around a box that is in its way. Tidy layout sets causes left and effects right.
- Error bars are on from the start, drawn on the bars, and move with them.
- A number nobody gave: an ordinary box with empty bars and a small red "!" in the corner.

Graphs with your own data points

- "Show graph" beside an equation opens its curve next to a small table. Type points, paste them from a spreadsheet, or drag
  them in the graph; Low and High are error bars (a 95% interval or a standard error).
- A straight line or an S-curve is fitted through the points with its 95% interval. With an error bar on every point, short
  bars count more. "Use my line in the node" puts it into the network, as one step to undo.
- Points are kept in the file. Points read off the equation are drawn as open circles, so they never pass for measurements.

## 1.4.0 (22 December 2026)

Not known is not 50/50

- A number nobody gave is shown as "not known", and so is every answer that needs it. It used to be an even split that
  looked like a result. Each such answer says what it waits for and, where it can be told, between which chances it lies.
  A table can be partly known: how common something is with a cause, but not without it.
- Every number can say where it stands: reported, worked out, a guess, or not known. Answers that rest on a guess say so.
- A cause nobody has a rate for counts as absent until it is set, and the answers below it say "Assumes: no ...". The
  state that is assumed can be chosen per node, and the rule can be switched off.
- Analyze > Gaps lists everything that is missing or a guess, the most useful to fix first.

Entering findings

- Type an exact number on a node with numeric states (42.5). Equations use the number itself. A value outside the
  studied range is accepted with a warning.
- A node that depends on such values has a place to type them, with the chance, about 1 in how many, the odds, and the
  equation with the numbers filled in.
- The search box enters findings: "heavy traffic yes", "mileage 90", several with commas between. The nodes it finds
  have a button for each state.

Studies

- Every node and arrow says how many papers it has, whether they agree, and which one is in use and why.
- The first order for ranking is corrections, impact factor, publication year. An estimated impact factor has its own box
  and is always shown as an estimate.
- Pictures of a study show on its card. Evidence type can be set on nodes and studies; the Outline and the Sources tab
  can show one type at a time.
- New Excel columns: Evidence type, Baseline status, Baseline from, Baseline population, What is missing, Unit, Studied
  range, Reference state (Nodes); Number status and the like (Connections); Impact factor (estimate), Compare group,
  Why this one (Sources). An equation may name its parents by name as well as by ID.

Large and real files

- Nodes and arrows with hundreds of studies or pictures open at once: long lists open in parts, and a picture is read when
  it comes into view. The study in use stands on top of its list and says why it was chosen when others rank above it.
- Sections and nodes that a workbook gives no place are laid out instead of lying on top of each other.
- The window after opening a workbook says in one line how many pictures or PDFs were not found; the rest is under
  Show Details. Pictures adding up to more than 50 MB are linked instead of copied, so the workbook opens quickly.
- The value of a yes/no node in an equation is picked by name. Empty inputs of a calculator are not listed as gaps.

Fixed

- Long tables of risk factors and long equations pushed the right-hand panel wider than the window.
- The number on a closed study card could be cut off at the right edge.
- Files saved by 1.3 and earlier did not tell missing numbers from even ones. Nodes that hold only even numbers open as
  not known, with a notice; "50/50 is right" sets that straight.
- The key lies under the network, no longer over it. The overview map opens from the Map button beside the key, in the
  corner where it hides the fewest nodes.
- No arrow runs through the label of another one: a label without a free spot shows when its arrow is pointed at.
- Fields show small numbers with three figures: 0.00537, no longer 0.0054.
- A right-click on a node while its name, or another one, was being typed could fail.
- Resizing the window no longer closes the name box.
- "How a parent changes this node" showed the middle of the range an equation's answer falls in (13 for 11.1). It now shows
  the equation's own value, and it uses the exact values that were entered for the other parents.
- With many other parents the line in that graph could run beside its dots.
- A finding that cannot happen is always refused. When relative risks or an equation reached 100%, rounding could leave a
  crumb (1e-16) for a state that has become impossible, and a finding of that state got an answer. A starting chance of 0
  stays 0 with odds ratios.

## 1.3.0 (22 December 2026)

Simpler to use

- Click a node, then a state, to enter a finding; or use the yes / no / Unknown buttons on the right.
- Drawing an arrow asks for two numbers (the chance of the outcome without and with the cause, or a ratio from a study),
  so an arrow does something as soon as it is drawn. It can be skipped, and switched off.
- When a finding moves nothing, the program says why and offers a button that fixes it.
- "Use this number" on a study puts its number into the calculation. Ticking "Used in the model" is only a mark.
- The Analysis panel starts closed and the toolbar holds only what drawing a network needs.

Studies

- New fields: journal, journal impact factor, number of citations, corrections/retractions, notice, my rank, longer
  quote. Studies that report on the same link are sorted in an order you choose. Ranking never changes a number.
  Retracted papers are marked in red wherever they appear.
- "Show everything" opens one window with all there is about a study: both quotes, pictures with captions, the PDF,
  every detail.
- The PDF column of a workbook links to the paper and copies nothing. Pictures adding up to more than 200 MB are linked
  as well. A file that was moved can be pointed at again, and the others in its folder are found with it.
- A library of thousands of reported associations opens as a table to choose from, whatever other sheets the workbook has:
  type a condition, then build a web from those rows. Quotes, journal, citations, the picture on the row, the PDF and
  every other column come along.
- Columns of the Sources sheet that the program does not know are kept as fields of your own; they used to be dropped.

Fixed

- Moving, adding or renaming a state now carries along everything that depends on it: the numbers of "Risk factors" and
  "Independent causes" children, state names in equations, uncertain findings and saved scenarios. Before, some of these
  silently kept the old order and gave wrong answers.
- "Targets only" calculations no longer reuse an outdated plan after the arrows changed.
- Deleting a parent named in an equation no longer blanks the rest of the network.
- Tables that do not add up to 100% and ratios that push a chance past 100% are reported.
- Numbers of risk factors fitted from a table keep full precision (they were rounded to six decimals).
- Two files with the same name in different folders are both kept when a workbook is read, and a comma in a file name
  no longer splits it in two.
- A file saved by a newer version of the program says so when it is opened.
- Undo takes the color of a new tag back together with the tag.
- A long measure no longer hides the name of the study in the list.
- Automatic layout follows reference arrows and puts separate groups side by side instead of in one long strip.
- Edits in networks with thousands of arrows are about four times faster, and large workbooks open about twice as fast.

## 1.2.0 (17 December 2026)

After the hands-on test on Windows (same version, 17 December)

- Second hands-on pass: a file for another program (.net, .bif, .dne) now brings back an arrow kept for reference
  beside its reverse, with its studies, and the names of states as they were typed. A right-click on a node that is not
  selected opens its menu at once. The name box closes when another box is selected or Esc is pressed on the canvas.
  Space for moving the view no longer stays held when the window loses focus. A narrow window keeps every toolbar
  button (icons only), hides the overview map when the canvas is small and lets the side panels go narrower. A change
  of look repaints at once, the open node page included. Axis labels stay short at any number of decimals; small
  errors are written out ("0.000024"); "1 node", "1 point". Undoing back to the saved state leaves nothing to save.
  Analyze > Run all tests. Every built-in example with invented numbers says so in its title.
- On Windows two parts of the node page were shown for an instant before they sat in the page, each as a tiny
  window of its own. The program lost the focus for that instant, and a menu opened by a right-click just then closed
  again. Nothing is shown outside its page any more; a right-click also opens its menu when the system's request for
  it goes missing, and a drag of the background ends when the button came up over a closing menu.
- A sampled percentage shows only the digits that are settled and gains one as the run goes on (98%, 98.8%, 98.86%), up
  to the number of decimals chosen under View > Look. A state that no sample has shown yet gets an error of one over
  the number of samples instead of a flat 0.
- View > Look: six accent colors, four canvas colors, 0 to 5 decimals in percentages.
- The Inspector is shorter: States, Parents and "Before and after" (what the findings changed, per state) are one line
  each until clicked, and stay as you leave them.
- The examples moved from the start card to Help > Examples.
- "Run all tests" now opens the results with how far off each failed test is.
- The sixth-parent question says how far each short form is from the numbers you have; when they do not fit, the full
  table is kept unless you choose otherwise. The conversion to risk factors is now a fit to the whole table.
- Hugin, BIF, XMLBIF and Netica files reopened next to their .info.json get their names, sections and places back;
  without it, boxes are laid out afresh instead of lying on top of each other.
- Marking a target with "targets only" on recalculates at once. Nodes that were not calculated show a dash in the
  Inspector too.
- Messages lie over the top of the canvas instead of pushing it down (a click after a message could land beside its
  target). A right-click on a node that is not selected opens its menu the first time.
- A bare number above 1 typed into a probability cell is read as a percentage, and the program now says so.
- One paper filed in several places: a change to its citation, year, study type or setting is made in all of them.
- Smaller: uncertain evidence reads "80 / 20", not "1e+02 / 25"; an automatic layout no longer hides a long arrow behind
  a box; nodes added by the shared-cause and time-step helpers land on a free spot; the About box names the right
  repository; file dialogs start in the last folder used (or Documents); search ranks whole-word matches first.

Very large networks and rare events

- Sampling runs in batches and keeps only running totals, one byte per value, so memory no longer grows with the number
  of samples. A memory limit (15 GB to start with, Network > Calculation settings) is never exceeded; a larger network
  takes longer instead. 3,000 nodes need about a fifth of the memory they did, and 200,000 nodes can be calculated.
- Findings steer the samples (likelihood weighting with one step of look-ahead) and every answer is an average of
  chances, not a count, so events far rarer than one in the number of samples get a usable answer. Each sampled answer
  says how well it is known, and chances under 0.1% are written out ("1 in 250,000", a small percentage or scientific
  notation).
- The error bars of sampled rare events hold: a node next to a target has its rare states drawn on purpose more often
  (and weighted back), an answer resting on a handful of samples gets a wide error bar, and a rare state of a parent
  that was hardly drawn is filled in from that parent's own estimate, so a rare effect of a rare cause comes out right
  link after link. Checked against exact answers on 1,300 random networks (tests/external).
- Analyze > Calculate until precise keeps sampling in the background until the answers are known to within the share you
  choose. It can be paused, stopped with the answers kept, and continued later, also after saving and reopening.
- Networks above 2,500 nodes are calculated in the background with a progress bar; earlier answers stay on screen
  meanwhile, and finished answers are saved inside the file so it opens with them.
- "Calculate: targets only" skips everything the targets and findings do not depend on.
- Editing stays quick on very large networks: undo steps record only what changed, and the outline, the node pickers
  and the checks list fill in on demand.

Building a model that holds up

- Each arrow has a mark, "Could something else explain this link?": not set, no (clean), or maybe something else. It
  changes no number. When a node is set by intervention, the answer lists the arrows on the way that are not marked
  clean. "Maybe" offers to add the something else as a node pointing at both ends.
- Drawing an arrow that would close a loop opens a choice of four ways to say what is meant: a reference-only arrow,
  one direction is enough, a shared cause, or time steps.
- When a table node gets its sixth parent the app offers risk factors or independent causes in place of the table.
- Sources have a Setting (where the cases came from), including "Whole-population statistic" for figures counted over
  everyone.
- The Checks list warns when several arrows into one node carry ratios from studies that adjusted for different
  things, which can count one effect twice.
- A scenario can hold expected answers and so becomes a test case; Run all tests says which still pass.
- Time steps: nodes can be fixed or change at every step, a next-step copy says how a node carries over, the step can be
  any length in any unit, and the answer is a curve (Analyze > Time steps). A helper turns a rate into a chance per
  step. For other programs a network with time steps is written out with every step as its own node.

Easier to use

- The source form is in parts that open and close with a click (the paper, what it reports, how the study was done,
  quote and notes, pictures and files); a closed part shows one line of what it holds. Sources in the list fold the
  same way, and so do the groups per arrow.
- "Build a regression" starts with the linear form (each parent adds to the chance); logistic is the second choice,
  and switching carries the numbers across.
- Everything new travels in the file, in the Excel workbook (new columns: Setting, Could something else explain it,
  Over time) and, for formats that cannot hold it, in the .info.json written next to an export. Importing such an
  export reads the companion back while it is still beside the file.
- The Excel workbook keeps two nodes of the same name apart (it then points at them by ID).
- A node and its next-step copy keep the same states: renaming, adding, removing or moving a state on one does it on
  the other.
- An equation with normal(): a value below the lowest range or above the highest one counts in that end state (a mean
  far outside the ranges used to leave the node, and with it the whole network, uncalculated).
- The window can be made as narrow as about 1,080 pixels (it used to need 1,500).

## 1.1.2 (15 December 2026)

- The program is called OSBayN for short: window titles, the shortcut, the start screen and About. The project keeps
  its full name, Open Source Bayesian Network. Shortcuts made under the earlier names are renamed on first start;
  settings stay where they were.
- Dragging a node while its name box was open (for example right after making the node, or after double-clicking its
  name) left the name behind where the node had been. The name box now moves with its node, so typing can go on. The
  same was true of Undo pressed while a name was being typed.
- Removing a state from a node with a probability table raised an error while the table was redrawn.
- Renaming a decision node raised an error in the Watch panel.
- Quitting after copying nodes could crash the program on its way out (the copied node names stay on the clipboard).
- Zoomed far out, with the whole web centred in the window, the name box could sit beside its node after another node
  was dragged or the window changed size. It now stays on the name.
- Show connection ignored arrows cut by an intervention ("set to", rather than observed): a node that is set no longer
  passes influence back to its causes.
- A mistake typed in the Console is reported in the Console, not as a program error.
- Dialogs are freed from memory when they close.
- Found by running the tests on Windows: a CSV file attached to a node came back from an Excel workbook labelled as
  an Excel file on a computer with Excel installed, because file types were asked of Windows. File types now come
  from the program's own fixed table, so they are the same on every computer.
- The Windows program folder includes Qt's small test module, so the tests in app\tests run with the program's own
  Python. The tests print to a PDF file, never to a real printer.
- A new automated sweep (tests/test_sweep.py) uses every menu command, every right-click entry and every control of
  the Inspector on several networks, plus hundreds of random mouse and keyboard actions on the canvas, and checks after
  each step that the canvas agrees with the network and that undo and redo go all the way back and forth.

## 1.1.1 (15 December 2026)

Fixes from using the program by hand on Windows:

- Deleting a node while its name was being typed left the name floating on the canvas. The name box now goes with the
  node, and Delete pressed in a new node's name box (before typing anything) removes the node.
- Dragging the empty background moves the view. Shift-drag (or Ctrl-drag) draws a box to select several nodes.
- A single click on a node only selects it. Observing a state is a double-click on it (again to clear), so picking a
  node up never enters a finding by accident.
- Arrows are easier to click.
- A new state is added at the end of the list with its name open for typing.
- The measure list in a source spells out its abbreviations (OR: odds ratio, RR: relative risk, and so on).
- A source card no longer repeats its citation when the citation is its title.
- Edit > Delete shows its key (Del), and File has Exit.
- A network opened from the examples or a file opens in a window the same size as the current one.

## 1.1.0 (15 December 2026)

- New name: Open Source Bayesian Network (formerly Diagnostic Web Modeler). Settings, saved nodes and shortcuts made
  under the old name are carried over on first start.
- Excel workbooks in and out, with nodes, connections, sources, probabilities, model numbers and files. A workbook
  dropped on the window opens as a network; a sheet with only From and To columns is already one; workbooks can be
  merged into an open network. File > Excel example workbook saves a filled-in template.
- Arrows hold their own information: how the two nodes relate, any number of studies on a forest plot, which study the
  model uses, and what the model gives for the pair.
- A node's Sources tab lists the studies about the node and, grouped by arrow, the studies about its links. One study can
  be filed in several places at once.
- Pictures and files attach to a single source, by button, drag and drop or paste.
- Regression in one node: "Build a regression" writes a logistic or linear regression as the node's equation, and a
  panel shows how each parent changes the node.
- The name of a new node is typed inside the node.
- Table cells and interval fields accept `0.9 (0.8-0.95)`, `90% (80% to 95%)`, `0.9 ± 0.05` and `27/30`, and say why an
  entry was refused. Version 1.0 failed on a refused entry.
- Wording made general throughout, with a new made-up main example (Late delivery). The health example and features
  remain. Submodels are called sections.
- 143 automated tests.

## 1.0.0 (15 December 2026)

- First version: network editor with sections, four ways to define a node, intervals and error bands, sources and
  figures on nodes and arrows, exact and sampling inference, analysis tools, learning from data, a Guide with a worked
  example on every page, and GeNIe, Hugin, BIF, XMLBIF, Netica, Python and R formats.
