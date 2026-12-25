"""The built-in guide: one short page per idea, each with a worked example.

Every "?" button in the app opens one of these pages. Pages are plain data so they are easy to
edit: (id, group, title, one-line summary, body)."""
from __future__ import annotations


def ex(text: str) -> str:
    return ('<table width="100%" cellpadding="9" cellspacing="0" style="margin-top:6px; margin-bottom:6px">'
            f'<tr><td bgcolor="#EEF3FD"><b>Example.</b> {text}</td></tr></table>')


def here(text: str) -> str:
    return ('<table width="100%" cellpadding="9" cellspacing="0" style="margin-top:6px; margin-bottom:6px">'
            f'<tr><td bgcolor="#F1F3F6"><b>In this app.</b> {text}</td></tr></table>')


def note(text: str) -> str:
    return ('<table width="100%" cellpadding="9" cellspacing="0" style="margin-top:6px; margin-bottom:6px">'
            f'<tr><td bgcolor="#FBF0DE"><b>Keep in mind.</b> {text}</td></tr></table>')


GROUPS = ["Start here", "Building a network", "Ways to fill in a node", "Asking questions",
          "Embedding information", "Seeing what is going on", "Analysis", "Working with data",
          "Files and code"]

TOPICS = [
    # ------------------------------------------------------------------ start here
    ("start", "Start here", "Getting started in three minutes",
     "Draw nodes, connect them, fill in numbers, click what you observe.",
     "<p>A Bayesian network is a picture of how things influence each other, with numbers behind the picture. "
     "Each box (a <b>node</b>) is something that can be true or false, or take a few values. Each <b>arrow</b> says "
     "that one thing changes the chance of another. The subject can be anything: machines, deliveries, weather, people, markets.</p>"
     "<ol><li><b>Add a node:</b> double-click an empty spot on the canvas and type a name.</li>"
     "<li><b>Draw an arrow:</b> point at a node, grab one of the small blue dots on its edge, and drag to another node.</li>"
     "<li><b>Fill in the numbers:</b> a short form asks for the arrow's two numbers. Or click a node and type "
     "probabilities into its table on the right (0.28 and 28% both work).</li>"
     "<li><b>Ask a question:</b> click a node, then click one of its states to say “this is the case”. Every other node "
     "updates immediately. The buttons on the right do the same; <b>Unknown</b> takes it back.</li></ol>"
     + ex("In a made-up network about parcels, click <i>Heavy traffic</i>, then its <i>yes</i>: the chance of a late "
          "delivery rises from 6.9% to 12.2%. Now also set <i>Customer complaint</i> to <i>yes</i>: it rises to 49.2%, because "
          "a complaint is a sign that the delivery was late.")
     + here("Everything can be undone with Ctrl+Z. Every panel has a small “?” that opens the matching page of this guide. "
            "A whole network can also come from an Excel workbook: see <i>Excel workbooks</i> under Files and code.")),

    ("words", "Start here", "The words used here",
     "Node, state, arrow, table, evidence, prior, posterior.",
     "<table cellpadding='5' cellspacing='0'>"
     "<tr><td><b>Node</b></td><td>One variable: a cause, an outcome, a measurement.</td></tr>"
     "<tr><td><b>State</b></td><td>A value the node can take, such as <i>yes</i> / <i>no</i> or <i>low</i> / <i>medium</i> / <i>high</i>.</td></tr>"
     "<tr><td><b>Arrow</b></td><td>A direct influence. The node at the tail is the <i>parent</i>, the node at the head is the <i>child</i>.</td></tr>"
     "<tr><td><b>Table</b></td><td>The numbers of a node: the chance of each state, for each combination of its parents. "
     "Textbooks call it a conditional probability table (CPT).</td></tr>"
     "<tr><td><b>Evidence</b></td><td>Something you know for the case in front of you: “the traffic is heavy today”. Also called a finding or an observation.</td></tr>"
     "<tr><td><b>Prior</b></td><td>The chance of something before any evidence.</td></tr>"
     "<tr><td><b>Posterior</b></td><td>The chance after taking the evidence into account. This is what the bars on each node show.</td></tr>"
     "<tr><td><b>Target</b></td><td>A node you care most about: the thing you are trying to work out.</td></tr>"
     "</table>"
     + ex("In a made-up network about parcels, <i>Heavy traffic</i> and <i>Late delivery</i> are <b>nodes</b>, each with the <b>states</b> <i>yes</i> and "
          "<i>no</i>. The <b>arrow</b> from Heavy traffic to Late delivery makes Heavy traffic a parent. The <b>table</b> of Heavy traffic has one "
          "column for each combination of its own two parents, bad weather and rush hour. Before anything is known, the <b>prior</b> of a "
          "late delivery is 6.9%. Click Heavy traffic and then <i>yes</i> (<b>evidence</b>) and the <b>posterior</b> of a late delivery becomes 12.2%.")),

    ("playground", "Start here", "The Playground: the logic first",
     "Think through what leads to what, without a single number. When it is settled, lock it and bring the numbers in.",
     "<p>A page with names and arrows and nothing else, which stays quick with tens of thousands of nodes.</p>"
     "<ul><li><b>Type</b> at the top: <i>Heavy traffic, Storm &gt; Late delivery</i> puts three nodes and two arrows on the page. "
     "Double-click an empty spot for a single node, and drag from the blue dot at its side to draw an arrow.</li>"
     "<li><b>Click</b> a node to see what leads to it and what it leads to. Names typed there are connected at once.</li>"
     "<li><b>Known confounder</b>: a third thing that leads to both ends of an arrow, so it can make them go together. Click the button, "
     "the arrow, then the third thing: a filled triangle. A <b>suspected</b> one is dashed. It is kept, and never counts.</li>"
     "<li><b>Papers</b> opens a file of connections with their papers. Tick the ones you want. The mark in front of a paper says that "
     "its number is the one to use. A paper that is only about some people waits until you pick it. What says <i>Put it in</i> in an "
     "Excel list that belongs to the file goes onto the page with one click.</li>"
     "<li><b>By type</b> puts everything in a frame per type and keeps it there while you add more, <b>Tidy</b> lays it out from left to right, "
     "and <b>Isolate</b> leaves one node with what it is connected to.</li></ul>"
     "<p><b>Lock</b> says that the logic is settled: nothing can be added, removed or turned around until you unlock it. Then <b>Bring in the real "
     "numbers</b> makes the network. A number only ever comes from the network you started with or from a paper on that very connection. "
     "Where there is none, a red ! says so. A network you started from is never changed: the result opens in a window of its own. "
     "Unlock the page and it is without numbers again; they come back with the lock or, when the logic is another one by then, when "
     "you bring them in again.</p>"
     "<p><b>How common</b> something is in everybody stays what you or its paper said, whatever leads to it. Another cause, or another number "
     "for one, only moves its chance without any cause.</p>"
     "<p><b>Several numbers on one node.</b> Relative risks multiply for as long as that cannot pass 100%. Past that they stand as odds "
     "ratios, which make the same change when no other cause is there. In everybody, who can have the other causes too, one cause by "
     "itself then changes less than its paper says.</p>"
     + ex("Type <i>Heavy traffic, Storm &gt; Late delivery &gt; Customer complaint</i>: 4 nodes and 3 arrows. A storm slows the traffic too, so click "
          "<b>Known confounder</b>, the arrow from Heavy traffic to Late delivery, and <i>Storm</i>. The triangle adds a fourth arrow, from Storm to "
          "Heavy traffic. Lock the page and bring in the numbers from a file with papers on three of the four: those three carry "
          "the number of their paper, and the fourth shows a red !. On numbers: 10% of deliveries are late, a storm comes on one day in five and "
          "doubles that chance. If nothing else led to it, the chance without a storm would be 8.33%, because 0.8 × 8.33% + 0.2 × 16.67% = 10%.")
     + here("The <b>Playground</b> button above the canvas, or Ctrl+P. <b>‹ Network</b> takes you back. The page is saved with the network. "
            "To paste a list, copy names from anywhere, or two columns from a spreadsheet (from, to), and press Ctrl+V on the page.")),

    # ------------------------------------------------------------------ building
    ("node", "Building a network", "Nodes and states",
     "A node is one variable. Its states are the values it can take.",
     "<p>Many nodes have two states, <i>yes</i> and <i>no</i>. You can have as many states as you need, "
     "for example <i>none</i>, <i>mild</i>, <i>severe</i>, or <i>short</i>, <i>medium</i>, <i>long</i>.</p>"
     "<p>Two rules keep things simple: the states must not overlap, and together they must cover every possibility. "
     "Each case is in exactly one state of each node.</p>"
     + ex("A node <i>Distance</i> with states <i>short</i> (under 10 km), <i>medium</i> (10 to 50 km) and <i>long</i> (over 50 km). "
          "Every delivery falls in exactly one.")
     + here("A new node appears with its name ready to type, inside the box. Edit states in the Inspector under <b>States</b>. "
            "By convention the <b>last state is the “absent” or reference state</b> "
            "(for example <i>no</i>). The independent-causes and risk-factor editors rely on that. Each node also has a short "
            "<b>identifier</b> (like <code>late_delivery</code>) used in equations, in the console and in exported code.")
     + "<p>There are three kinds of node. A <b>chance</b> node is uncertain (almost everything). A <b>decision</b> node is a choice "
       "you control. A <b>utility</b> node scores outcomes so decisions can be compared.</p>"),

    ("arrow", "Building a network", "Arrows",
     "An arrow says the parent directly changes the chance of the child.",
     "<p>Draw an arrow from A to B when knowing A changes how likely B is, and that link is direct, not just through other "
     "nodes already in the picture. Arrows usually run from cause to effect: from bad weather to heavy traffic, from a worn "
     "part to a failure.</p>"
     "<p>The direction does not limit which way you can reason. With an arrow <i>Heavy traffic → Late delivery</i> you can ask "
     "“traffic is heavy: how likely is a late delivery?” and also “the delivery was late: how likely is it that traffic was heavy?”.</p>"
     + ex("<i>Heavy traffic → Late delivery</i> with a reported odds ratio of 3.2. The arrow holds the studies about that link; "
          "the child’s definition holds the numbers the calculation uses.")
     + here("Drag from a blue dot on a node’s edge to another node. Click an arrow to see everything it holds: how the two relate, "
            "its studies, figures and notes (see <i>What an arrow holds</i>). Arrows may never form a loop: if A leads to B, B cannot "
            "lead back to A. When a relationship is reported in both directions, keep one as a normal arrow and add the other as a "
            "<b>reference-only</b> arrow.")
     + note("Each extra parent multiplies the size of the child’s table. A node with six yes/no parents has 64 columns. "
            "The independent-causes, risk-factor and equation definitions avoid that.")),

    ("arrownumbers", "Building a network", "An arrow's two numbers",
     "How common is it without the parent, and what does the parent change?",
     "<p>After you draw an arrow, a short form asks for the two numbers that make it work:</p>"
     "<ol><li>How common is the child when the parent is absent?</li>"
     "<li>And when the parent is there? Give the chance itself, an odds ratio or a relative risk, whichever you have.</li></ol>"
     "<p>The bars below show what your numbers come to. Until an arrow has numbers it has no effect, and setting one end moves "
     "nothing at the other.</p>"
     + ex("Made-up numbers. Arrow <i>Rain → Late bus</i>. The bus is late 10% of the time when it is dry, and the relative risk of rain is 3. "
          "The form draws two bars: 30.0% for Rain: yes, 10.0% for Rain: no.")
     + here("The form opens when an arrow is drawn, or later with <b>Type a number…</b> on the arrow's page. <b>Not now</b> skips it, and the "
            "tick box at the bottom stops it from opening by itself. With a second arrow into the same node, a ratio is added "
            "on top of the first one. For anything more detailed use the node's own table.")),

    ("depends", "Building a network", "A number that depends on another node",
     "Only with X, another number with X, or one number for both.",
     "<p>An arrow's ratio normally counts whatever the other causes are. When a study says otherwise, open the arrow and click "
     "<b>Depends on another node…</b>:</p>"
     "<ul><li><b>Counts only when</b>: the study looked at one group only. Everywhere else the arrow has no effect.</li>"
     "<li><b>Another number when</b>: the ratio is different in one group.</li>"
     "<li><b>One number for both, together with</b>: the study gives a ratio for having both, against having neither. It takes the "
     "place of the two separate ratios.</li>"
     "<li><b>One number for either or both, with</b>: the same for having at least one of them.</li>"
     "<li><b>Multiplied further when</b>: the study gives an interaction term, which goes on top of the arrow's own ratio.</li></ul>"
     + ex("Made-up numbers. Rain has an odds ratio of 2 for a traffic jam, roadworks 3. With both, the two multiply to 6. A study counted "
          "both together and found 4. Add “One number for both, together with Roadworks”, 4. Rain alone stays 2 and roadworks alone stays 3.")
     + here("The arrow shows the number that counts with what is set now, and “no effect now” when it is switched off. While the other node "
            "is not set, the numbers are weighed by how likely each situation is. When several fit, the one with the most conditions counts.")),

    ("reference", "Building a network", "Reference-only arrows",
     "An arrow that holds sources and notes but takes no part in the calculation.",
     "<p>Sometimes you want to record a relationship without using it in the mathematics: because it runs “backwards” "
     "compared with an arrow you already have, because the evidence is weak, because the effect already acts through "
     "another node, or because you have not decided yet.</p>"
     "<p>A reference-only arrow is drawn dashed. It can hold everything a normal arrow holds (studies, figures, the reported "
     "measure, notes), and it may point in any direction, even against another arrow.</p>"
     + ex("In a made-up network about parcels the model has <i>Rush hour → Heavy traffic → Late delivery</i>. Two studies also report "
          "rush hour against late delivery directly. The dashed arrow <i>Rush hour → Late delivery</i> keeps those two studies on "
          "the map without counting rush hour twice. (On the canvas it leaves the box <i>Road conditions</i>, because Rush hour is "
          "inside that section.)")
     + here("Right-click an arrow and choose <b>Use in calculation</b> to switch it on or off, or tick the box in the Inspector. "
            "A table of reported associations opened as a workbook, and the Evidence Library, create reference-only arrows, "
            "so nothing changes your results until you decide.")),

    ("twoway", "Building a network", "When two things affect each other",
     "A network cannot have a loop. Four ways to say what you mean instead.",
     "<p>Sometimes A changes B and B changes A. Drawn as two arrows that would be a loop, and the calculation cannot go round a "
     "loop. When you draw the second arrow the app asks what you mean:</p>"
     "<ul><li><b>A reference-only arrow.</b> The second direction is drawn and keeps its studies and notes, and changes no result.</li>"
     "<li><b>One direction is enough.</b> An arrow already works both ways for questions: knowing either end changes the "
     "chance of the other. Often nothing more is needed.</li>"
     "<li><b>A shared cause.</b> The two go together because a third thing drives both. The app adds that node with an arrow "
     "to each.</li>"
     "<li><b>Time steps.</b> A now affects B later, and B now affects A later. The app adds a next-step copy and switches "
     "time steps on (see <a href=\"guide:time\">Time steps</a>).</li></ul>"
     + ex("In a made-up network about parcels <i>Late delivery</i> leads to <i>Customer complaint</i>. Drag an arrow from Customer "
          "complaint back to Late delivery: the dialog opens. Choosing <b>reference-only</b> draws a dashed arrow that holds "
          "its own studies; the chance of a late delivery stays 6.9%. Choosing <b>time steps</b> adds "
          "<i>Late delivery (next step)</i> with arrows from Late delivery and from Customer complaint: complaints now can "
          "change lateness one step later.")
     + here("Just draw the arrow. The dialog appears only when the new arrow would close a loop. Nothing is added if you cancel.")),

    ("manyparents", "Building a network", "A node with many parents",
     "A table doubles with every parent. From six parents on, the app offers a shorter way.",
     "<p>A probability table needs a row for every combination of the parents. With yes/no parents that is 2 rows for one "
     "parent, 4 for two, 64 for six and 1,024 for ten, and no study reports that many numbers. When a table node gets its "
     "sixth parent the app asks how you want to fill it in:</p>"
     "<ul><li><b>Risk factors</b>: a baseline chance and one ratio per parent (see <a href=\"guide:effects\">Risk factors</a>).</li>"
     "<li><b>Independent causes</b>: one chance per parent (see <a href=\"guide:noisy\">Independent causes</a>).</li>"
     "<li><b>Keep the full table</b>.</li></ul>"
     "<p>Under each short form the question says how far it is from the numbers you have now. A table that was never "
     "filled in, or one that already has the form, fits exactly and no answer changes. A table of numbers that do not have "
     "that form cannot be squeezed into one number per parent without moving: the question then says by how many "
     "percentage points the closest fit moves the table, and <b>Keep the full table</b> is the choice already ticked.</p>"
     + ex("A node with six yes/no parents: the full table has 64 rows. As risk factors it needs 7 numbers: the baseline and "
          "six odds ratios. With a hundred parents the table could not exist at all (more rows than atoms in a glass of water), "
          "while risk factors needs 101 numbers.")
     + here("The question comes once, when the sixth arrow is drawn into a table node. You can switch at any time under "
            "<b>Defined by</b> in the Inspector.")
     + note("Both short forms assume each parent acts in its own right. If two parents only matter together, keep a table for "
            "those two in a node of their own and feed that node in.")),

    ("time", "Building a network", "Time steps",
     "Things that change: draw “now and later” once, and the app repeats it for as many steps as you want.",
     "<p>An ordinary network is one snapshot. With time steps a node can have a value at every step, and its value can depend on "
     "the step before.</p>"
     "<ul><li><b>Fixed</b> nodes have one value for the whole run (a trait that does not change).</li>"
     "<li><b>Changing</b> nodes have a value at every step. Tick <i>Has a value at every step</i>; a node that depends on a "
     "changing node changes too.</li>"
     "<li>A <b>next-step copy</b> says how a node carries over. It is an ordinary node named “… (next step)” with an arrow "
     "from the node itself. Its table holds the chance of each state <i>given the state one step before</i>. An arrow into the "
     "copy from another changing node means that node's value one step earlier; an arrow from another next-step copy means "
     "the same step.</li></ul>"
     "<p>The step can be any length in any unit (0.5 hours, 1 day, 5 years), and the number of steps can be changed at any "
     "time. Findings on the canvas count at the start; findings at later steps are added in the dialog. The answer is a curve: "
     "the chance of each state at each step.</p>"
     + ex("Made-up numbers. <i>Worn part</i> starts at 10%. Its next-step copy says: a worn part stays worn (100%), a sound "
          "part becomes worn with chance 5% per step. Over four steps the chance of a worn part is 10%, 14.5%, 18.8% and 22.8%. "
          "A rate turns into a chance per step as 1 − e^(−rate × step length): 0.02 per year with a step of 5 years is 9.5% per "
          "step. A chance of 5% per step of 1 becomes 46.0% per step of 12.")
     + here("<b>Analyze → Time steps…</b>, or right-click a node → <b>Over time</b>. Set the number of steps and the step "
            "length, add next-step copies, pick a node and click <b>Calculate</b>. <b>Open the written-out network</b> shows every "
            "step as its own node. Exports to other programs are written out the same way, so they work out the same numbers; "
            "findings are not part of an export and are entered in the other program.")
     + note("The tables are yours: changing the step length does not rewrite them. Use the rate helper in the dialog to work out "
            "the numbers for the new length. The size grows with the number of steps (nodes that change × steps).")),

    ("submodels", "Building a network", "Sections (submodels)",
     "Group nodes into sections so a large web stays readable.",
     "<p>A section is a folder for nodes (other programs call it a submodel). On the canvas it shows as one box; double-click it to go inside. Arrows that cross "
     "its border are drawn to the box, with a count when several are bundled.</p>"
     + ex("A made-up network about parcels keeps <i>Bad weather</i> and <i>Rush hour</i> in a section "
          "<i>Road conditions</i>, and the driver and the vehicle in <i>Driver and vehicle</i>. The top level shows two boxes, "
          "the six remaining nodes, and the arrows between them. Double-click <i>Road conditions</i> to see its two nodes.")
     + here("Select nodes, then <b>Network → Group into section</b> (Ctrl+G). The trail above the canvas shows where you are; "
            "click <i>Home</i> to go back up. The Outline on the left lists everything in every section, and search (Ctrl+K) "
            "jumps to any node wherever it lives. Sections can sit inside sections.")),

    ("layout", "Building a network", "Tidy layout",
     "Arrange nodes automatically, parents to the left of children.",
     "<p><b>Network → Tidy layout</b> places nodes in layers so arrows mostly point downward and cross as little as possible. "
     "With nodes selected it only rearranges those.</p>"
     + ex("Drag a few boxes of a network about parcels out of place. Choose <b>Network → Tidy layout</b> (Ctrl+L): "
          "the section <i>Road conditions</i>, which nothing points into, goes to the left, <i>Refund requested</i> goes to the "
          "right, and every arrow points to the right. Sections are placed along with the nodes. Ctrl+Z puts the boxes back where "
          "you had them.")
     + here("Drag the empty background to move around (Shift-drag draws a box that selects several nodes). Scroll to zoom. Press F to fit everything in view. Turn on "
            "<b>View → Snap to grid</b> to keep things aligned as you drag.")),

    ("arrange", "Building a network", "Lining up and spacing boxes",
     "Put selected boxes in a straight line, or make the gaps between them equal.",
     "<p>When you have placed a few nodes by hand, these commands tidy just those, without rearranging anything else.</p>"
     "<ul><li><b>Line up left, right, top or bottom edges</b>: the boxes move until those edges are in one line.</li>"
     "<li><b>Line up in a column</b> or <b>in a row</b>: the boxes are centered one above the other, or side by side at the same height.</li>"
     "<li><b>Space evenly across</b> or <b>down</b>: the two outermost boxes stay where they are and the ones between are moved so "
     "every gap is the same. This needs at least three boxes.</li></ul>"
     + ex("Five causes sit in a ragged line above <i>Late delivery</i>. Drag a rectangle around the five, choose "
          "<b>Line up in a row</b>, then <b>Space evenly across</b>: they now form one straight, evenly spaced row.")
     + here("Select two or more boxes (drag a rectangle around them, or hold Shift and click each), then use "
            "<b>Network → Arrange</b> or right-click one of them and choose <b>Arrange</b>. Sections can be lined up the same way. "
            "Ctrl+Z puts everything back.")),

    # ------------------------------------------------------------------ ways to fill in a node
    ("table", "Ways to fill in a node", "Probability table",
     "The chance of each state for every combination of the parents.",
     "<p>The table is the full, explicit way to describe a node. Each <b>column</b> is one combination of the parents; the numbers "
     "in it are the chances of the node’s states in that situation, and add up to 100%.</p>"
     + ex("<i>Heavy traffic</i> has two parents, <i>Bad weather</i> and <i>Rush hour</i>, so four columns: 90% with both, 50% with "
          "bad weather only, 60% in rush hour only, 10% with neither (made-up numbers).")
     + here("Type a number in any cell: <code>0.1</code>, <code>10%</code> and <code>12/120</code> all work. For a yes/no node the other "
            "cell fills itself in. A fraction such as 12/120 also records a 95% interval from the counts. To give an interval yourself, "
            "type it after the value: <code>0.9 (0.8-0.95)</code>, <code>0.9 [0.8, 0.95]</code>, <code>90% (95% CI 80%-95%)</code> or "
            "<code>0.9 ± 0.05</code>. If an entry cannot be used, the cell says why and keeps its old value. You can copy and paste "
            "blocks of cells to and from Excel. A column that does not add up to 100% is marked in red; <b>Normalize</b> rescales it. "
            "Right-click selected cells for more: <b>Spread evenly</b> makes every state equally likely (the honest starting point when "
            "you know nothing yet), and <b>Random numbers</b> fills them with arbitrary probabilities, which is only useful for "
            "trying out a structure before the real numbers are in.")
     + note("A node with no parents has a single column. That is its <b>prior</b>: how common each state is before anything is known.")),

    ("noisy", "Ways to fill in a node", "Independent causes (noisy-OR)",
     "Give one number per cause instead of a number for every combination.",
     "<p>When several causes can each produce an effect on their own, you can describe each cause separately: "
     "“if only this cause were present, how often would the effect appear?”. The app combines them, assuming the causes act "
     "independently. This is called noisy-OR (noisy-MAX when the node has more than two states).</p>"
     "<p>The <b>background</b> number (also called the leak) is the chance of the effect when none of the listed causes is present.</p>"
     + ex("An <i>Alarm</i> has parents <i>Smoke</i> (sets it off 60% of the time) and <i>Steam</i> (40%), background 5%. "
          "With both present the chance of no alarm is 0.95 × 0.40 × 0.60 = 22.8%, so the alarm sounds 77.2% of the time. "
          "Three numbers replace a four-column table; with ten causes, eleven numbers replace 1,024 columns.")
     + here("In the Inspector choose <b>Independent causes</b>. You can switch back to a table at any time; the table is then "
            "filled with the combined numbers. Each number can carry a 95% interval: type the low and the high end in the two small "
            "fields beside it.")),

    ("effects", "Ways to fill in a node", "Risk factors (odds ratios or relative risks)",
     "Enter a baseline risk and the reported ratio for each risk factor.",
     "<p>Studies usually report how much a factor multiplies risk: an odds ratio (OR), a relative risk (RR) or a hazard ratio (HR). "
     "This definition lets you enter those numbers as they were reported.</p>"
     "<ul><li><b>Baseline</b>: the chance of the outcome when every factor is at its reference level (for example no worn part, "
     "no overheating).</li><li><b>Ratio per factor</b>: the OR or RR for each non-reference level, with its 95% interval if you have it.</li></ul>"
     "<p>On the <b>odds</b> scale, ratios multiply the odds (this is what a logistic regression does). On the <b>risk</b> scale, "
     "they multiply the probability directly, capped at 100%.</p>"
     + ex("Baseline risk of a machine failure 8%. Worn part: OR 1.37. Odds at baseline are 0.08 / 0.92 = 0.087; times 1.37 gives 0.119; "
          "back to a probability: 10.6%.")
     + here("Choose <b>Risk factors</b> in the Inspector. The ratio stays stored exactly as you typed it, next to its source, "
            "and it is never converted to something else behind your back. The implied full table is shown underneath for checking.")
     + note("Multiplying ratios assumes the factors do not interact. If a study reports an interaction, use a table or an equation for that node.")),

    ("formula", "Ways to fill in a node", "Equation (formula)",
     "Work out the node’s probability from its parents with one equation.",
     "<p>An equation is evaluated for every combination of the parents, so one line can stand for a table of any size. "
     "In the equation a parent is written by its identifier. A yes/no parent counts as 1 when it is in its first state and as 0 "
     "otherwise. A parent whose states have numbers or ranges counts as that number (the middle of the range).</p>"
     "<p>For a yes/no node the result is the probability of the first state. For a node with more states, return a list "
     "with one number per state, or use <code>normal(mean, sd)</code> when the states are number ranges. When every state is a range, a plain number is "
     "the quantity itself and falls in one of them.</p>"
     + ex("<code>logistic(-3.5 + 2.4*late_delivery + 0.012*distance)</code> &nbsp;a regression<br>"
          "<code>0.9 if (smoke and steam) else 0.05</code><br>"
          "<code>m_from_n(2, alarm_a, alarm_b, alarm_c) * 0.8</code> &nbsp;(at least two of the three)<br>"
          "<code>odds_ratio(0.08, 1.37 if worn_part else 1, 2.1 if overheating else 1)</code>")
     + here("Choose <b>Equation</b> in the Inspector. <b>Build a regression…</b> writes the equation for you from coefficients or "
            "odds ratios (see <i>A regression in one node</i>). The list under the editor shows every function with an example; click one "
            "to insert it. The resulting table is previewed live, mistakes are explained under the box, and the chart "
            "<i>How a parent changes this node</i> draws what the equation does.")),

    ("regression", "Ways to fill in a node", "A regression in one node",
     "Type the coefficients of a regression and one node does the work of a huge table.",
     "<p>A regression says how each input moves the outcome. Put that equation in the node and you need one node with one "
     "line, not a table with a column for every combination of the inputs. Ten yes/no inputs would need a table of 1,024 "
     "columns; the equation needs eleven numbers.</p>"
     "<ul><li><b>Linear</b> (the form the dialog starts with). For a yes/no node each coefficient is <b>added to the chance</b>: "
     "0.10 means ten percentage points more for one step of that parent. For a node whose states are number ranges the equation "
     "gives the expected value, and a spread (standard deviation) says how far actual values scatter around it; a value "
     "below the lowest range or above the highest counts in that end state.</li>"
     "<li><b>Logistic</b> (for a yes/no node, when a paper reports a logistic regression or odds ratios): each coefficient adds to "
     "the log-odds; its odds ratio is e raised to the coefficient, and you may type either.</li></ul>"
     + ex("Linear, made-up numbers: <code>clip(0.05 + 0.30*late_delivery + 0.001*distance)</code>. The chance of a complaint "
          "starts at 5%, being late adds 30 points and each kilometre adds 0.1 point: 5.5% for an on-time 5 km trip, 35.5% when "
          "late, 47.5% for a late 125 km trip. <code>clip</code> only keeps the sum between 0% and 100%.")
     + ex("In a made-up network about parcels, <i>Customer complaint</i> is "
          "<code>logistic(-3.5 + 2.4*late_delivery + 0.012*distance)</code>. Being late adds 2.4 to the log-odds (an odds ratio of "
          "about 11); each kilometre adds 0.012. On a short trip (5 km) the chance of a complaint is 3.1% on time and 26.1% when "
          "late; on a long trip (125 km) it is 11.9% and 59.9%. Two parents with 2 and 3 states are covered, and so would be a "
          "Distance with a hundred ranges.")
     + here("Select the node, choose <b>Equation</b>, then <b>Build a regression…</b>. Each parent gets a row: one number for a "
            "yes/no or numeric parent, one per level for a parent with named levels. For a yes/no node pick <b>Linear</b> or "
            "<b>Logistic</b> at the top. In the logistic form you can switch between <b>coefficients</b> and <b>odds ratios</b> and "
            "type the intercept or the baseline chance it stands for. The dialog shows the equation it "
            "will write, and it can read an equation it wrote before, so you can come back and change one number. The graph beside "
            "the form moves as you type; your own data points go in the table below it, and <b>Use my line</b> fills the form in.")
     + note("A numeric parent needs numbers on its states (Inspector, States: a value or a range for each). Without them a parent "
            "only counts as 1 or 0.")),

    ("measure", "Ways to fill in a node", "Fill in from a reported measure",
     "Turn sensitivity and specificity, an OR, an RR or counts into table numbers.",
     "<p>The helper takes the number as the study reports it and works out the probabilities a table needs. "
     "The reported number itself is stored unchanged in the source.</p>"
     "<table cellpadding='4' cellspacing='0'>"
     "<tr><td><b>Events / total</b></td><td>37 of 120 gives 30.8%, with a 95% interval (Wilson).</td></tr>"
     "<tr><td><b>Sensitivity and specificity</b></td><td>For a test node whose parent is the thing tested for: P(positive | present) and "
     "P(negative | absent).</td></tr>"
     "<tr><td><b>LR+ and LR−</b></td><td>Converted to the sensitivity and specificity they imply.</td></tr>"
     "<tr><td><b>OR or RR with a baseline</b></td><td>Risk with the factor from the risk without it.</td></tr>"
     "</table>"
     + ex("A test with sensitivity 90% and specificity 95%: the column “present” becomes 90% positive, 10% negative; "
          "the column “absent” becomes 5% positive, 95% negative.")
     + here("In a table node click <b>From a reported measure</b> above the table.")),

    ("testnode", "Ways to fill in a node", "A test of a node (measurement error)",
     "Tests, sensors, inspections and records are sometimes wrong. Model the result separately from the truth.",
     "<p>A node such as <i>Vehicle breakdown</i> stands for what is really the case. What you actually see is a warning light, "
     "an inspection report, a lab result or an entry on a form, and each of those is wrong some of the time. The way to say so is a "
     "second node, a child of the first, for <b>what the test reports</b>. Two numbers describe it:</p>"
     "<ul><li><b>Sensitivity</b>: of the cases where the thing is present, the share the test finds.</li>"
     "<li><b>Specificity</b>: of the cases where it is absent, the share the test correctly clears.</li></ul>"
     "<p>You then enter the finding on the test node, not on the thing itself. The thing moves by the right amount: a lot for a "
     "good test, little for a poor one.</p>"
     + ex("Something present in 2% of cases and a test with 90% sensitivity and 95% specificity. A positive result raises "
          "it from 2% to 26.9%, not to 90%: most positives still come from the many cases where it is absent. "
          "A negative result lowers it to 0.2%.")
     + here("Right-click a node and choose <b>Add a test of this node…</b>, give the sensitivity and specificity, and a new node "
            "with the states positive and negative appears under it. The dialog shows what a positive and a negative result would do "
            "before you add it. The first state of the node counts as “present”. The two numbers are stored as sources "
            "on the test node, ready for you to add the study they come from.")
     + note("Entering a finding directly on a node says you are certain of it. If the finding is a test result, enter it "
            "on a test node instead. For a one-off doubt without adding a node, use <b>Uncertain evidence</b>.")),

    ("ordered", "Ways to fill in a node", "Ordered and numeric states",
     "Tell the app that states form a scale, or stand for numbers.",
     "<p>Tick <b>States form a scale</b> for nodes like <i>none / mild / severe</i>. The app then knows which direction is “more”, "
     "which lets arrows be colored by whether they raise or lower the child.</p>"
     "<p>You can also give each state a number or a range (for example 10 to 50). Equations then use the parent as a number, "
     "and <code>normal(mean, sd)</code> spreads probability over the ranges of the node itself.</p>"
     + ex("In a made-up network about parcels <i>Distance</i> has the ranges 0–10, 10–50 and 50–200 km, and <i>Customer complaint</i> "
          "uses it in <code>logistic(-3.5 + 2.4*late_delivery + 0.012*distance)</code>: the three states count as 5, 30 and 125.")),

    ("decision", "Ways to fill in a node", "Decisions and utilities",
     "Compare options by their expected outcome.",
     "<p>A <b>decision</b> node is a choice you control, such as <i>repair</i> or <i>wait</i>. A <b>utility</b> node gives a score to each "
     "outcome (cost, benefit, time saved; any scale you like, higher is better). The app shows the <b>expected utility</b> of each "
     "option: the average score you would get, weighting each outcome by its chance.</p>"
     + ex("Repairing costs 10 and removes a fault that would otherwise cost 100. If the chance of a fault is 30%, repairing scores −10 "
          "and waiting scores −30, so repairing is better. After a negative inspection the chance is 4.5%: waiting scores −4.5 and is better.")
     + here("Add a decision node and a utility node from the toolbar, draw arrows into the utility node from the decision and from the "
            "outcomes that matter, and fill in the utility table. The best option is marked on the decision node, and it changes "
            "as you enter evidence.")),

    # ------------------------------------------------------------------ asking questions
    ("evidence", "Asking questions", "Observing: forward and backward",
     "Click a node, then a state, to say what you know. Everything else updates.",
     "<p>Setting evidence means telling the network a fact about the case in front of you. The network then recalculates every "
     "other node.</p>"
     "<p><b>Forward</b> (prediction): you know a cause and ask about its effects. <b>Backward</b> (explanation): you know an effect and ask "
     "about its causes. Both happen at once, and they combine: findings in different parts of the web all bear on each node.</p>"
     + ex("A made-up network about parcels. Forward: set <i>Heavy traffic = yes</i>; <i>Late delivery</i> rises from 6.9% to 12.2%. Backward: clear "
          "that and set <i>Late delivery = yes</i>; <i>Heavy traffic</i> rises from 32.4% to 57.1%, because heavy traffic makes "
          "lateness more likely. Inside <i>Driver and vehicle</i>, <i>Vehicle breakdown</i> rises from 2% to 11.8% for the same reason.")
     + here("Click a node to select it, then click one of its states, on the node itself or on the right. (A first click only "
            "selects, so moving a node never sets it; a double-click on a state does both at once.) Observed nodes get an amber outline. "
            "Click the state again, or <b>Unknown</b>, to take it back; <b>Clear</b> on the toolbar takes back everything. "
            "When nothing moves, a line above the canvas says why, with a button that fixes it. The thin gray tick on each bar shows where the value was before any evidence.")),

    ("notknown", "Asking questions", "Not known, guesses and gaps",
     "A number nobody gave is shown as not known. It never becomes 50/50.",
     "<p>A new node has no numbers, so it says <b>not known</b>, and so does every answer that needs its number. Type the number and "
     "they all fill in. Answers that do not need it are shown as usual.</p>"
     "<p><b>These numbers are</b> (under Probabilities) says where a number stands: reported in a study, worked out from studies, a guess, "
     "or not known. Every answer that rests on a guess says so, with the node the guess is in.</p>"
     "<p><b>Assumes.</b> When nobody knows how common a cause is, the chance of its effect without that cause can still be known. "
     "Until you set the cause, it counts as absent, and the answer says <i>Assumes: no …</i>. The cause itself stays not known. Pick another state "
     "under <i>Until it is set, assume</i>.</p>"
     "<p><b>Leaves out.</b> An arrow without a number changes nothing until it has one, and the answer names it. When what you entered could "
     "reach an answer along that arrow only, the answer waits for the number.</p>"
     "<p><b>Gaps</b> (Analyze menu) lists everything that is missing or a guess. The lines at the top unlock the most answers. Clear "
     "<b>Leave out what has no number</b> there, and an answer that needs a missing number shows as not known instead.</p>"
     + ex("Made-up numbers. <i>Late delivery</i> is 5% without heavy traffic and the odds are 3 times higher with it, but nobody knows how "
          "often traffic is heavy. <i>Heavy traffic</i> shows <i>not known</i>; <i>Late delivery</i> shows 5% and <i>Assumes: no Heavy traffic</i>. "
          "Set <i>Heavy traffic = yes</i> and it shows 13.6%: odds of 5% are 0.0526, times 3 is 0.158, and 0.158 / 1.158 = 13.6%. No rate of heavy traffic was needed for either.")
     + here("Click a node that is not known: the page on the right says which number is missing, offers <b>Enter its number</b>, and, when it can be "
            "told, between which two chances the answer must lie. If the states really are equally likely, like a coin, click <b>50/50 is right</b>.")),

    ("values", "Asking questions", "Typing an exact value",
     "Type a number such as 42.5 and see the chance and odds that follow.",
     "<p>A node whose states are numbers or ranges has a box <b>Exact value</b>. The node shows the range the number falls in; an equation "
     "below it works with the number itself, not with the middle of the range.</p>"
     "<p>On a node with an equation, <b>Type the values it depends on</b> puts all its inputs in one place, with the answer under them: the chance, "
     "about 1 in how many, the odds, and the equation with your numbers in it.</p>"
     + ex("Made-up numbers. <i>Breakdown</i> has the equation <i>logistic(-6 + 0.05*mileage)</i>, with mileage in thousands. Type 90: "
          "-6 + 0.05 × 90 = -1.5, and logistic(-1.5) = 18.2%, about 1 in 5, odds 0.223. Type 100: 26.9%, odds 0.368. Each extra 10 multiplies the odds by e^0.5 = 1.65.")
     + here("Click the node and type under <b>What do you know about it?</b>, or press Ctrl+K and type the name and the number, such as "
            "<i>mileage 90</i>. A value outside the range the study covered is accepted with a warning, because the equation was never tested there. "
            "Empty the box to take the value back.")
     + note("The unit and the studied range come from the Excel columns <i>Unit</i> and <i>Studied range</i>.")),

    ("soft", "Asking questions", "Uncertain evidence",
     "For findings you are not sure about.",
     "<p>Sometimes a finding is not certain: a borderline reading, a second-hand report, a vague recollection. Uncertain (soft) "
     "evidence says how strongly the finding points to each state, without committing fully.</p>"
     "<p>You give one weight per state. Only the ratio between them matters: weights of 80 and 20 say the finding is four times more "
     "likely if the state is the first than if it is the second.</p>"
     + ex("Someone says the roads looked busy, but is not sure. Enter 80 for <i>yes</i> and 20 for <i>no</i> on <i>Heavy traffic</i>. "
          "Late delivery moves up to 9.6%, less than the 12.2% a definite “yes” gives.")
     + here("Right-click a node and choose <b>Uncertain evidence…</b>, or use the Evidence section of the Inspector.")),

    ("do", "Asking questions", "Setting a value (intervention)",
     "“What if we make this happen?” is not the same as “what if we see it?”.",
     "<p><b>Observing</b> a node tells you something about its causes. <b>Setting</b> it (an intervention) does not, because you forced "
     "the value yourself. The app cuts the arrows coming into a node you set, then calculates the effects downstream.</p>"
     + ex("Seeing a late delivery is a clue about the traffic: <i>Heavy traffic</i> rises from 32.4% to 57.1%. Making a delivery "
          "late yourself, say by holding the van at the depot, tells you nothing about the traffic, which stays at 32.4%. Downstream "
          "both do the same: <i>Customer complaint</i> goes to 33.3%.")
     + here("Right-click a node and choose <b>Set by intervention</b>. The node gets a violet outline. Nodes downstream change; "
            "its parents do not.") + note("Interventions only mean something if the arrows really are causal. Each arrow has a mark "
            "for that (<a href=\"guide:confounding\">Confounding</a>); the answer lists the arrows "
            "on the way that are not marked clean.")),

    ("target", "Asking questions", "Targets and the watch list",
     "Mark the nodes you care about so they are always in view.",
     "<p>A <b>target</b> is a node you are trying to work out. Targets appear in the Watch panel with large bars, "
     "and analysis tools such as <i>What to ask next</i> and <i>Sensitivity</i> use the target you pick.</p>"
     "<p>You can also <b>watch</b> any other node to keep its result in the panel without making it a target.</p>"
     + ex("In a made-up network about parcels <i>Late delivery</i> is a target, so the Watch panel shows it with large bars: 6.9%. "
          "Select <i>Customer complaint</i> and press W to keep an eye on it too (6.8%). Set <i>Heavy traffic</i> to <i>yes</i>: without "
          "leaving the panel you see late delivery rise to 12.2% and complaints to 8.3%.")
     + here("Select a node and press T (target) or W (watch), or use the right-click menu. Targets carry a small bullseye.")),

    ("mpe", "Asking questions", "Most likely explanation",
     "The single most probable complete picture given what you know.",
     "<p>The bars show each node’s chance on its own. The most likely explanation instead finds the one combination of states, "
     "across all nodes at once, that best fits the evidence.</p>"
     + ex("Enter <i>Late delivery = yes</i> in a made-up network about parcels. On its own, <i>Heavy traffic</i> is then more likely yes "
          "than no (57.1%). Yet the single most likely complete picture has heavy traffic <i>no</i>, on a day without bad weather "
          "or rush hour: the “yes” cases are spread over several combinations of weather and rush hour, and no one of them beats "
          "the quiet day. Each node’s own most likely state does not always give the same combination.")
     + here("<b>Analyze → Most likely explanation</b>. The result lists each node’s state in that picture, and how probable the whole "
            "picture is.")),

    ("scenarios", "Asking questions", "Scenarios",
     "Save a set of findings under a name and compare several side by side.",
     "<p>A scenario is a saved set of evidence: one case you want to come back to. Saving scenarios lets you switch between cases and "
     "compare how the targets differ.</p>"
     + ex("Scenario A: heavy traffic with a new driver. Scenario B: heavy traffic with an experienced driver. The compare table shows "
          "late delivery at 15.5% in A and 10.1% in B.")
     + here("Open the <b>Scenarios</b> panel, set some evidence, click <b>Save current</b>. Double-click a scenario to load it. "
            "Tick two or more to compare them. <b>Expected…</b> turns a scenario into a "
            "<a href=\"guide:testcases\">test case</a>.")),

    ("testcases", "Asking questions", "Test cases: scenarios with expected answers",
     "Write down what a scenario should give, and let the app tell you when a change breaks it.",
     "<p>A scenario becomes a test case when you add <b>expected answers</b> to it: for chosen nodes, the chance a state "
     "should have with the scenario's findings entered, and how far off it may be (± allowed, in percentage points). "
     "<b>Run all tests</b> runs every such scenario and marks it ✓ (all pass), ✗ (one fails) or ? (cannot tell: a sampled "
     "answer is too rough, or the scenario lost a finding because its node was deleted). The marks are cleared as soon as "
     "the model changes, so a ✓ always belongs to the model you are looking at.</p>"
     "<p>Use them two ways: put in answers you know from elsewhere (a published figure, a hand calculation) to check the model, "
     "or freeze today's answers once you trust them so a later edit cannot change them unnoticed.</p>"
     + ex("In a made-up network about parcels save the scenario <i>Heavy traffic = yes</i> and expect <i>Late delivery = yes</i> "
          "at 12.2% ± 0.5 points (type 0.5 in the allowance box: anything from 11.7% to 12.7% passes). The test passes. Now change the odds ratio of heavy traffic from 3.2 to 4: the model gives 14.7%, "
          "the test fails by +2.5 points, and the list shows ✗ next to the scenario.")
     + here("<b>Scenarios</b> panel: select a scenario, click <b>Expected…</b>, add rows or <b>Fill in from the model as it is "
            "now</b>. <b>Run all tests</b> is at the top of the panel. Expected answers travel with the file and the Excel workbook.")),

    # ------------------------------------------------------------------ embedding information
    ("sources", "Embedding information", "Sources: where the information comes from",
     "Attach the studies and records behind every node and arrow, as many as you have.",
     "<p>Every node, arrow, section and the network itself can carry any number of sources. A source holds the citation, links "
     "(DOI, PubMed, a web address), the measure exactly as reported (type, value, 95% interval, p-value), who or what was studied, "
     "where in the document the number is, a verbatim quote, and its own pictures and files.</p>"
     "<p><b>Several studies, one node.</b> A node’s Sources tab lists the studies about the node itself and then, under a heading "
     "for each arrow that touches it, the studies about that link. So everything known about a node is in one place, while each "
     "arrow still holds only what belongs between its two nodes.</p>"
     "<p><b>One study, several places.</b> When you add or edit a source on a node's Sources tab, the part <b>This study is about</b> lets you tick this "
     "node, any of its arrows, or another node. The study is filed in each place you tick, and each card then says "
     "<i>Same paper in N other places</i>; click that to see them and jump there.</p>"
     "<p>Sources are information. They do not change the calculation until you click <b>Use this number</b> on one "
     "(see <a href=\"guide:usenumber\">Use this number</a>). <b>Used in the model</b> then marks where your numbers came from. "
     "Several studies in one place are listed in the order you choose (see <a href=\"guide:ranking\">Rank studies</a>).</p>"
     + ex("In a made-up network about parcels, click <i>Late delivery</i> and open <b>Sources</b>. It lists 1 study on the node and, by "
          "arrow, 3 on <i>Heavy traffic → Late delivery</i>, 1 on <i>Experienced driver → Late delivery</i> and 2 on the dashed "
          "<i>Rush hour → Late delivery</i>. The entry “depot records 2024” is filed in three places (two nodes and the arrow "
          "between them), and its card says so. Every entry in this example is invented.")
     + here("Select a node or arrow and open the <b>Papers</b> tab. <b>Add source</b> opens the form; <b>Paste citation</b> makes "
            "a source from text you copied. The form is in parts that open and close with a click (the paper, what it reports, "
            "how much it counts, how the study was done, quote and notes, pictures and files), and so is each source in the list, so a long list stays "
            "short until you open an entry. <b>Picture or file</b> adds a picture or document to a study you pick, or as a new "
            "source. Drop a file on a source card to attach it to that study. A small badge on the node shows how many sources it has. Sources travel with the file and go out to Excel with "
            "everything else.")),

    ("onepaper", "Embedding information", "One number, one paper",
     "A node says how common it is. An arrow says how much it changes the next node. Each number comes from one paper, or from a guess.",
     "<p>The list under the title says where the number comes from. While a paper is selected you see what that paper gives and nothing "
     "else: a share, a ratio, or an equation. There is nothing to type beside it, because the paper has said it all.</p>"
     "<ul><li><b>Another paper</b>: pick it from the list. The best ranked one comes first.</li>"
     "<li><b>Just a guess</b>, or the cross: the paper is let go. The number stays, marked as a guess, and you can type your own.</li>"
     "<li><b>New paper…</b>: write one down. The form asks only for what fits here.</li>"
     "<li><b>All papers…</b>: everything that is filed here, also what cannot be used as a number.</li></ul>"
     "<p>On a node with causes the paper's number is the share in everybody. The chance without any cause is worked out from it, and shown "
     "below. When an arrow changes later, the network may no longer show the paper's number; it then says so and offers to match it again.</p>"
     "<p>When a node gets its number from an equation, its arrows have no numbers of their own.</p>"
     + ex("Made-up numbers. A paper says that 20% of all buses are late. <i>Rain → Late bus</i> has an odds ratio of 3, and it rains 30% of the "
          "time. The chance on a dry day is then 14.3%, so that dry and rainy days together come to 20%.")
     + here("Select a node or an arrow. <b>Another way</b>, on a node without a paper, has the full table, causes one by one, and equations.")),

    ("maybe", "Building a network", "Maybe connected",
     "A pale band between two nodes: they may have something to do with each other, and nobody has checked it yet.",
     "<p>It has no direction and no number, and it never changes a result. It is a reminder to look for papers.</p>"
     "<p>Its page keeps why you think so, the papers you found, and what came of it. When you know enough, make it an arrow; its papers come "
     "along. Analyze &gt; Gaps lists the ones still to check.</p>"
     "<p>In an Excel workbook these pairs have a sheet of their own, <b>Maybe connected</b>: Node A, Node B, Why, Status (to check, connected, "
     "not connected) and Notes.</p>"
     + ex("<i>Heavy rain</i> and <i>Roadworks</i> both have an arrow to <i>Late bus</i>. If roadworks stop when it rains, the two are not "
          "separate causes. A pale band between them says: look this up before trusting the sum.")
     + here("Select two nodes and choose <b>Edit &gt; Mark as maybe connected</b>. <b>View &gt; Maybe-connected lines</b> hides or shows "
            "them all.")),

    ("usenumber", "Embedding information", "Use this number",
     "Put the odds ratio, relative risk or prevalence of a study into the calculation.",
     "<p>A study filed on an arrow or a node is a record: it changes nothing. <b>Use this number</b> puts its number to work, and "
     "marks that study as the one used.</p>"
     "<ul><li><b>Odds ratio, relative risk, hazard ratio</b> on an arrow: a ratio only says how many times more, so the form also "
     "asks how common the child is without the parent. It says beforehand what the two numbers come to.</li>"
     "<li><b>Prevalence</b> (or another plain chance) on a node: becomes how common the node is in the whole population. When the node has causes, its chance without any of them is worked out, so that the network shows the paper's number.</li>"
     "<li><b>Sensitivity, specificity</b> on an arrow from a condition to its test: go into the test's table.</li></ul>"
     "<p>Other measures (a correlation, a mean difference, an R²) stay a record, because a table of chances has no place for "
     "them as they are.</p>"
     + ex("Made-up numbers. A study on <i>A → B</i> reports an odds ratio of 2.5, and B occurs in 8% of cases without A. Odds without A: "
          "0.08 / 0.92 = 0.087. Times 2.5 gives 0.217, which is a chance of 17.9%. So B is 8% without A and 17.9% with it.")
     + here("Open the <b>Papers</b> tab of an arrow or node and click <b>Use this number</b> on a study. Ctrl+Z takes it back. "
            "When the only number you have is how common B is in <i>everybody</i>, pick <b>% of population</b>: the chance without A is "
            "worked out so that the whole still comes to your number.")
     + note("A hazard ratio is worked with as a relative risk, which is close when the outcome is not common. The study keeps its "
            "number exactly as reported.")),

    ("ranking", "Embedding information", "Rank studies",
     "You decide which facts about a paper put it first when several disagree.",
     "<p>When several studies report on the same link, they are listed most important first. What counts as important is your choice: "
     "article type, publication year, journal impact factor, number of citations, corrections or retractions, sample size. Tick what "
     "counts and put the most important at the top. Two studies are compared by the first one; only a tie goes on to the next.</p>"
     "<p>For <b>article type</b> you keep your own list, best first (systematic review and meta-analysis, meta-analysis, cohort and "
     "so on), and can add any type you come across. Types on one line with ; between them count the same: <i>Trial; Cohort</i>.</p>"
     "<p>To begin with, the order is: corrections, then journal impact factor, then publication year. An impact factor you only "
     "guessed goes in its own box and is always shown as an estimate; it is used when the real one is missing.</p>"
     "<p>Every node and arrow says how many papers it has, whether they agree, and which one is in use. Two studies <b>disagree</b> when "
     "they report the same kind of number and their 95% intervals do not overlap.</p>"
     "<p><b>My rank</b> on a study (1 = first) goes before the automatic order. A study that does not give a fact comes after those "
     "that do. A <b>retracted</b> paper is marked in red wherever it is shown.</p>"
     + ex("Made-up papers on one arrow: X is a cohort from 2022, Y a meta-analysis from 2019, Z a trial from 2021 that was retracted. "
          "With the order corrections, article type, year, the list reads Y, X, Z. Put year above article type and it reads X, Y, Z.")
     + here("On a list of two or more studies click <b>Change…</b> beside “Order”. The facts are typed under <b>How much it counts</b> in the "
            "source form, or come in through the Excel columns Journal impact factor, Number of citations, Publication year, Article "
            "type, Corrections/retractions and My rank.")
     + note("Ranking only sorts. It never changes a number in the model and never averages studies. The study you pick with "
            "<a href=\"guide:usenumber\">Use this number</a> is the one that counts.")),

    ("arrowinfo", "Embedding information", "What an arrow holds",
     "Each arrow keeps the information about its own pair of nodes.",
     "<p>An arrow is more than a line. Click one and the Inspector shows its <b>Effect</b> page, which gathers what is "
     "known between these two nodes and nothing else:</p>"
     "<ul><li><b>In words</b>: how the two relate, picked or typed: causes, raises the chance of, lowers the chance of, is a "
     "sign of, is measured by, is associated with, and so on, plus a sentence of your own.</li>"
     "<li><b>Studies</b>: every study filed on this arrow, drawn as one row per study with its value and 95% "
     "interval, grouped by measure. Values are shown exactly as reported; nothing is pooled or converted.</li>"
     "<li><b>Effect</b>: how strongly the parent moves the child in the calculation, the child’s chances for each "
     "state of the parent, and the difference, risk ratio and odds ratio those chances imply (labelled as worked out from "
     "the model, so they are never mistaken for a reported number).</li></ul>"
     "<p>The other tabs of an arrow hold its sources, figures, notes and look. The label on the canvas shows the measure of "
     "the study used for the model and how many studies the arrow holds.</p>"
     + ex("In a made-up network about parcels click the arrow <i>Heavy traffic → Late delivery</i>. It reads “raises the chance of” and "
          "holds 3 invented studies: OR 3.2 (2.1 to 4.9), which the model uses, OR 2.6 (1.8 to 3.7) and RR 1.9 (1.4 to 2.6), the two "
          "odds ratios on one chart and the relative risk on another. Below, the model’s own numbers: late delivery is 12.2% with "
          "heavy traffic and 4.4% without. The canvas label reads “OR 3.2 · 3 studies”.")
     + here("Click an arrow, or point at it for a summary. <b>Add a study</b> on the Relationship page files a new source on this "
            "arrow; <b>Type a number…</b> gives the arrow its two numbers, and <b>Use this number</b> on a study takes them from there. A reference-only "
            "arrow has the same page, without the part about the model.")),

    ("setting", "Embedding information", "How a study was done: setting and adjustment",
     "Where a number comes from decides what it can be used for.",
     "<p>The part <b>How the study was done</b> of a source holds the <b>setting</b>, the number studied, who "
     "or what was studied, the follow-up, the comparator and what the number was <b>adjusted for</b>, <b>mediated for</b> (steps in between that the study took out) and "
     "<b>not mediated for</b>. The study's whole <b>methods section</b> can be kept there too.</p>"
     "<p>The <b>setting</b> says where the cases came from: the general population, a place where cases are already selected "
     "(a specialist unit, a claims desk), a registry, a trial. The choice <b>Whole-population statistic</b> is for figures "
     "counted over everyone, such as a national register or a census table, as opposed to a study of a sample. A number "
     "measured among selected cases is usually much higher than the same number among everyone, so the two should not be mixed "
     "in one table without thought.</p>"
     + ex("Made-up numbers. Among all deliveries, 3% lead to a complaint (a whole-population statistic from the company's full "
          "records). Among the deliveries the claims desk looked into, 40% did. Both are true. A node for “complaint” in a model "
          "of all deliveries should start from the 3%; the 40% belongs to a model of the claims desk.")
     + here("In the source form open <b>How the study was done</b> and pick the <b>Setting</b> or type your own. It is shown on "
            "the source card and has its own column in the Excel workbook. It is information: it changes no number.")
     + note("<b>Counting the same thing twice.</b> When several arrows into one node each carry a ratio (OR, RR, HR) from studies "
            "that adjusted for different things, multiplying them can count one effect twice. The Checks list on the network page "
            "warns when the “Adjusted for” entries of such studies differ. Prefer ratios from one study that adjusted for all the "
            "parents. <b>Analyze > Check for double counting</b> looks at each arrow. Example: new drivers mostly work nights. A ratio of 2.0 for new drivers that ignores night work, times a "
            "ratio of 1.8 for night work that ignores experience, gives 3.6, more than the two together really do.")),

    ("confounding", "Embedding information", "Could something else explain this link?",
     "A three-way mark on each arrow. It stays silent until you ask a what-if question.",
     "<p>Two things can go together because one causes the other, or because something else drives both. For questions of the "
     "kind “I see this, what does it tell me?” the difference does not matter, and the arrow works the same either way. It "
     "matters for “what if I <i>make</i> this happen?” (see <a href=\"guide:do\">Setting a value</a>), because forcing A only "
     "changes B if A really causes B.</p>"
     "<p>Each arrow therefore has a mark with three positions:</p>"
     "<ul><li><b>Not set</b> (the start): nothing is claimed.</li>"
     "<li><b>Clean</b>: you are confident nothing else sits behind both nodes.</li>"
     "<li><b>Maybe</b>: something else may move both. The app offers to add that something as a node pointing "
     "at both ends, which puts the other explanation into the model itself.</li></ul>"
     "<p>The mark never changes a number and raises no warning. Only when a node is <b>set by intervention</b>, the answer of "
     "each node downstream lists in one line the arrows on the way that are not marked clean.</p>"
     + ex("In a made-up network about parcels set <i>Heavy traffic</i> by intervention and watch <i>Customer complaint</i>. Two "
          "arrows lie on the way: Heavy traffic → Late delivery and Late delivery → Customer complaint. With both not set, "
          "the Watch card adds: “This intervention answer reads 2 arrows on the way as cause and effect: 2 not set”. Mark the "
          "first as <b>Clean</b> and the line names only the second.")
     + here("Select an arrow; the mark is under <b>More &gt; In words</b>. It has a column in the Excel workbook "
            "(“Could something else explain it”: <i>no: clean</i> or <i>maybe</i>).")),

    ("figures", "Embedding information", "Pictures and files",
     "Keep the figure, table or document a number came from inside the node, the arrow or the study itself.",
     "<p>You can embed images (a screenshot of a figure or table), PDFs and any other file in a node, an arrow, a section or "
     "a single source. Embedded files are stored inside the network file, so they travel with it. Large files can be linked "
     "instead of embedded.</p>"
     "<p>A file attached to a <b>source</b> shows as a thumbnail on that study’s card, so the picture stays with the number it "
     "supports. The <b>Figures</b> tab shows every file of the node or arrow, and says which study each belongs to.</p>"
     "<p><b>Everything about one study.</b> <b>Show everything</b> on a study’s card opens one window with the number, the quote "
     "and the longer passage around it, where it is in the paper, every picture with its caption, the paper’s PDF and all other "
     "details. A PDF that came in through the PDF column of a workbook is linked, not copied: a thousand papers do not make the "
     "network file bigger, but the PDFs have to stay where they are. If you moved them, click <b>Open PDF</b>, then <b>Find it…</b>, "
     "and pick one: the others in that folder are found with it.</p>"
     + ex("Take a screenshot of the chart a ratio was read from, open the study in the <b>Papers</b> tab, and press Ctrl+V. "
          "The picture is stored with that study; add a caption such as “Figure 3, adjusted model”. In a made-up network about parcels "
          "the study used on <i>Heavy traffic → Late delivery</i> carries one made-up chart.")
     + here("In the <b>Papers</b> tab: <b>Attach</b> on a card, drop files on a card, paste with Ctrl+V, or use "
            "<b>Pictures and files</b> in the source form. In the <b>Figures</b> tab: paste, drag files in, or click "
            "<b>Add file</b>. You can also drop a file straight onto a node on the canvas. Double-click a thumbnail to view it "
            "full size; right-click to save it out again.")),

    ("report", "Embedding information", "Printable report",
     "One page per node with its numbers, where they come from, and its figures.",
     "<p>A report gathers what the network holds about a node into a page you can print, save as a PDF or paste into a "
     "document: what the node is, its probabilities now, the table the calculation uses, every source on the node and on the "
     "arrows into it (citation, measure, interval, population, where in the document, the quoted sentence), notes, your own "
     "fields, and the embedded figures.</p>"
     + ex("Select <i>Late delivery</i> and open the report: it shows the current probability, the risk-factor numbers, and "
          "under “Sources on the arrow from Heavy traffic” the three reported measures with their intervals and the chart one "
          "of them was read from.")
     + here("Right-click a node and choose <b>Report…</b>, or <b>File → Export → Report…</b>. With several nodes or a section "
            "selected the report covers those; with nothing selected it covers the whole network. If findings are entered, the "
            "report says which, and shows the probabilities before and after them.")
     + note("The report shows numbers as they are stored. Reported measures appear exactly as you entered them.")),

    ("notes", "Embedding information", "Notes, tags, status and your own fields",
     "Free-form information that travels with each node and arrow.",
     "<ul><li><b>Description</b>: what the node means, in a sentence. Shown as a tooltip.</li>"
     "<li><b>Notes</b>: anything else: definitions, caveats, to-dos.</li>"
     "<li><b>Tags</b>: labels such as <i>cause</i> or <i>needs data</i>. Each tag has a color; you can color and filter by tag.</li>"
     "<li><b>Status</b>: draft, needs review, verified. The status heat map shows at a glance what still needs work.</li>"
     "<li><b>Evidence grade</b>: your own rating of how good the evidence is.</li>"
     "<li><b>Code</b>: a code from any classification you use, such as a part number, a category code or an ICD-10 code.</li>"
     "<li><b>Your own fields</b>: any name and value, for example <i>Owner = Dispatch</i>.</li></ul>"
     + ex("In a made-up network about parcels the node <i>Late delivery</i> carries the tag <i>outcome</i>, the status <i>needs review</i> and "
          "two fields of its own, <i>Owner = Dispatch</i> and <i>Reviewed = not yet</i>. None of it changes the calculation. "
          "Press Ctrl+K and type <i>dispatch</i> to find every node and arrow that mentions it.")
     + here("All of this is in the <b>Notes</b> tab of the Inspector. Search (Ctrl+K) looks inside every one of these fields.")),

    ("evlib", "Embedding information", "Evidence Library import",
     "Bring rows of a findings spreadsheet in as sources and draft arrows.",
     "<p>If you keep extracted findings in a spreadsheet, one row per reported association with the columns "
     "<i>Condition A</i> and <i>Condition B</i>, you can load it and use the rows directly.</p>"
     "<ul><li><b>Attach a row</b> to a node or arrow as a source. All of its columns come along: measure, value, interval, population, "
     "quote, location, journal, the picture on the row and the paper's PDF. A column the program does not know is kept under its own "
     "name. Pictures and PDFs stay where they are, so keep the spreadsheet and the PDF folder.</li>"
     "<li><b>Choose what you need</b>: type a condition above the table to see only its rows.</li>"
     "<li><b>Build a web from the rows shown</b>: create a node for each condition and a reference-only arrow for each association, already carrying "
     "its sources. Nothing is calculated from them until you decide how each node should be defined.</li>"
     "<li><b>Link PDFs</b>: point to your PDF folder and each source links to its paper by Paper ID.</li></ul>"
     + ex("Say one row of the sheet reads: Condition A <i>Heavy traffic</i>, Condition B <i>Late delivery</i>, measure OR, value 2.4, "
          "interval 1.9 to 3.0 (made-up numbers). <b>Build a web from the rows shown</b> makes the nodes <i>Heavy traffic</i> and <i>Late delivery</i> "
          "and a dashed, reference-only arrow between them that carries the row as its source. The OR stays 2.4 exactly as reported. "
          "To use it in the calculation, switch the arrow on and define Late delivery with <i>Risk factors</i>.")
     + here("<b>Data → Evidence Library…</b> Open the spreadsheet saved as .xlsx or .csv. You can also drop such a workbook on "
            "the window: a small one becomes a web at once, and a large one (more than 400 conditions) opens as a table to choose from. Reported measures are stored exactly as they appear in the sheet; nothing is "
            "converted. When the sheet has ICD-10 code columns, new nodes can be sorted into sections by chapter.")),

    ("nodelib", "Embedding information", "Saved nodes",
     "Keep nodes you reuse, with their numbers and sources, and drop them into any network.",
     "<p>Save a node, or a group of connected nodes, to your personal library. A saved node keeps its states, definition, sources, "
     "figures and notes.</p>"
     + ex("Save a carefully sourced <i>Late delivery</i> node once. In a new network, drag it from the Saved nodes list onto the canvas.")
     + here("Right-click a selection and choose <b>Save to library</b>. The <b>Saved nodes</b> tab is next to the Outline.")),

    # ------------------------------------------------------------------ seeing
    ("display", "Seeing what is going on", "Bars, pies and names",
     "Choose how much each node shows.",
     "<p><b>Bars</b> show every state with its probability. <b>Pies</b> show the same as a ring. <b>Names</b> shows only the title, "
     "tinted by the probability of the first state, which is best for large webs.</p>"
     + ex("In a made-up network about parcels, <i>Heavy traffic</i> as <b>Bars</b> shows two bars, yes 32.4% and no 67.6%. As <b>Pies</b> it "
          "shows a ring split the same way. As <b>Names only</b> it is a small box with just the title, tinted lightly; "
          "set <i>Late delivery</i> to <i>yes</i> and the tint deepens as heavy traffic rises to 57.1%.")
     + here("Switch for the whole network under <b>View → Show nodes as</b>, or for one node in the Inspector under "
            "<b>Look</b>. When you zoom far out, nodes simplify automatically.")
     + note("<b>View → Look</b> holds the choices that are a matter of taste: the accent color (blue, teal, green, violet, "
            "rose, graphite), the color of the canvas, and how many decimals a percentage gets (0 to 5; with 2, "
            "<i>Heavy traffic</i> reads 32.40%). They are kept for this computer, not in the file. In the Inspector, "
            "<b>States</b>, <b>Parents</b> and <b>Before and after</b> are one line each until you click them, and stay open "
            "once you do.")),

    ("signs", "Seeing what is going on", "The signs on the canvas",
     "What changed, what is not known, and what relies on what.",
     "<ul><li><b>▲ 12</b> or <b>▼ 3</b> on a node: your last step moved it up 12 or down 3 percentage points. The change runs along "
     "the arrows from the node you set.</li>"
     "<li>A small red <b>!</b> in the corner of a box: a number is not known yet. The bars stay empty, here and on every node that rests on it (gray <b>!</b>).</li>"
     "<li><b>≈</b>, striped bars: the number is a guess, or is worked out from one.</li>"
     "<li>A dashed arrow with a red <b>!</b>: the link is there, its strength is not known.</li>"
     "<li><b>*</b> after a percentage: right if the causes nobody has a rate for are absent. Point at it to see which.</li>"
     "<li><b>3 ≠</b>: three papers, and they disagree.</li>"
     "<li>Click a node: dark arrows lead to it (it relies on them), light arrows lead on from it. The other arrows fade.</li>"
     "<li>The small picture beside a name is its type (see <a href=\"guide:medical\">Medical mode and types</a>).</li></ul>"
     + ex("Made-up numbers. <i>Rain → Late bus → Missed class</i>. Click <i>Late bus</i>: the arrow from Rain turns dark, the one to Missed "
          "class light. Say it rains, and Late bus goes from 14% to 30%: it shows ▲ 16.")
     + here("The key at the bottom left lists the signs in use; click it to fold it away. Movement can be switched off with "
            "<b>View → Look → Motion</b>; the marks stay.")),

    ("medical", "Seeing what is going on", "Medical mode and types",
     "Every node can have a type. The Outline lists the nodes under their types, and <i>Network > Group by type</i> does the same on the canvas.",
     "<p><b>Medical mode</b> sorts the nodes the way a visit note is laid out: demographics, signs, vital signs, lab work, imaging, medications, "
     "history, and so on. Switch it with <i>View > Medical mode</i>, by clicking the mode at the bottom of the window, or while importing or exporting a workbook.</p>"
     "<ul><li>The type is worked out from the evidence type and the name. Pick another one under the node's name, and that one stays.</li>"
     "<li>In a workbook it is the column <i>Diagnostic type</i> on the <i>Nodes</i> sheet.</li>"
     "<li>Switching the mode never changes a number, and the general evidence type is kept.</li></ul>"
     + ex("Add nodes called <i>Age</i>, <i>Current smoking</i> and <i>Hemoglobin A1c</i>. In medical mode the Outline lists them under "
          "Demographics, Social history and Lab work without any typing.")
     + here("The thin strips beside the canvas fold the side panels away. Drag the edge of a panel to make it narrower.")),
    ("strength", "Seeing what is going on", "Arrow strength",
     "Make arrows thicker where the influence is stronger.",
     "<p>With arrow strength on, each arrow’s thickness shows how much the parent can move the child, measured from the child’s "
     "own numbers: the average distance between the child’s probabilities under different states of that parent. Color shows direction: "
     "green raises the child’s first state, red lowers it, gray is mixed.</p>"
     + ex("In a made-up network about parcels, <i>Damaged parcel → Refund requested</i> is the thickest arrow (a refund is 71% likely "
          "with a damaged parcel against 4% without). <i>Distance → Customer complaint</i> is thinner: distance moves complaints "
          "only between 5% and 15%. Inside the line from <i>Driver and vehicle</i>, the arrow from <i>Experienced driver</i> is red, "
          "because an experienced driver lowers the chance of being late.")
     + here("Toggle <b>View → Arrow strength</b>. Arrows also show a label, by default the reported measure of the study "
            "used for the model (for example “OR 3.2”) and the number of studies; you can type your own in the Inspector.")),

    ("response", "Seeing what is going on", "How a parent changes a node",
     "A chart of what different values of X do to Y.",
     "<p>Under the numbers of every node with parents, the panel <b>How a parent changes this node</b> answers one question: as this "
     "parent goes through its values, what happens to the node? Pick the parent; the chart shows the node’s chance (or its expected "
     "value) at each value of that parent, with the other parents averaged at their usual mix. For an equation with a numeric "
     "parent the chart also draws the smooth curve of the equation itself.</p>"
     "<p>It works for every way of filling in a node, so you can read a table, a set of odds ratios and a regression the same way.</p>"
     + ex("In a made-up network about parcels select <i>Customer complaint</i>. With <i>Distance</i> picked, the chance of a complaint is "
          "4.7% for short trips, 6.1% for medium and about 15% for long ones. With <i>Late delivery</i> picked it is 33.3% when late "
          "against 4.8% when on time: lateness matters far more than distance.")
     + here("Select a node and look below its definition on the <b>Numbers</b> tab. The sentence under the chart says the same in "
            "words. To see what a parent does in one exact situation, enter that situation as evidence on the canvas.")),

    ("graph", "Seeing what is going on", "A graph with your own data points",
     "See an equation as a curve and put data points with error bars next to it.",
     "<p>The graph window draws the node's equation along one parent. Beside it is a small table: type or paste points into it and "
     "they appear in the graph. A paper that prints only its finished equation gives no points; the points in the table are "
     "yours, and they change nothing in the network by themselves.</p>"
     "<ul><li><b>Error bars:</b> fill in Low and High, or type ±5 in either of them. 6.6 (6.1–7.1) typed under Y fills all three.</li>"
     "<li><b>From a spreadsheet:</b> copy two columns (X, Y), three (X, Y, ±) or four (X, Y, Low, High) and paste.</li>"
     "<li><b>In the graph:</b> drag a point or the end of its error bar, double-click to add a point.</li></ul>"
     "<p>A dashed line is fitted through your points, with a shaded 95% interval. When every point has an error bar, a point with a "
     "short bar pulls harder than one with a long bar.</p>"
     + ex("Three points, made-up numbers: at X = 0, 1 and 2 the Y values are 0, 1 and 5. Without error bars the line rises 2.5 per step. "
          "Give the first two points a bar of ±1 and the last one ±10: the line now rises 1.09 per step, because the last "
          "point is so uncertain that it hardly counts.")
     + here("Press <b>Show graph</b> beside an equation. <b>Use my line in the node</b> replaces the node's equation by your line; it is "
            "one step to undo, and only possible when the node has one parent. <b>Fill in from the equation</b> gives you "
            "points to play with; they are open circles, because nobody measured them.")
     + note("Low and High can be a 95% interval or one standard error each way; say which under the table. A standard deviation is "
            "neither: it tells how far single cases spread, not how certain their average is.")),

    ("heat", "Seeing what is going on", "Heat maps",
     "Tint nodes by probability, by change, by what they tell about the target, by review status, or by tag.",
     "<ul><li><b>Probability</b>: darker blue means the first state is more likely.</li>"
     "<li><b>Change from evidence</b>: green went up, red went down, compared with before any findings. Shows at a glance what your "
     "evidence did across the whole web.</li>"
     "<li><b>What it tells about the target</b>: darker blue means that knowing this node would remove more of the uncertainty "
     "about the node marked as target (the target itself is shown in amber). It is the same measure as <i>What to ask next</i>, "
     "painted over the whole web, and it changes as you enter findings.</li>"
     "<li><b>Status</b>: draft, needs review, verified.</li>"
     "<li><b>First tag</b>: each node takes the color of its first tag, so categories such as <i>cause</i> or <i>outcome</i> "
     "show as colored groups.</li></ul>"
     + ex("In a made-up network about parcels with <i>Late delivery</i> as the target, <i>Customer complaint</i> is the darkest: knowing it "
          "would remove about 10% of the uncertainty. <i>Heavy traffic</i> and <i>Vehicle breakdown</i> are paler (about 4% each), and "
          "<i>Distance</i> and <i>Damaged parcel</i> stay white, because they say nothing about lateness.")
     + here("<b>View → Color nodes by</b>. A color you set by hand on a node (Look tab) always wins over a heat map.")),

    ("path", "Seeing what is going on", "Why are these two connected?",
     "Trace how information flows between two nodes.",
     "<p>Two nodes influence each other only if there is an open route between them. Evidence can <b>block</b> a route (once you know "
     "the middle node, the ends stop telling you about each other) or <b>open</b> one (two independent causes of the same finding become "
     "linked once that finding is known; this is called explaining away).</p>"
     + ex("In a made-up network about parcels, <i>Late delivery</i> and <i>Distance</i> are unrelated. Once you observe a customer "
          "complaint they become linked: the complaint puts late delivery at 34.2%, but learning that the trip was long explains "
          "part of the complaint, and late delivery drops back to 27.2%.")
     + here("Select two nodes and choose <b>Analyze → Show connection</b>. The open route is highlighted and the rest of the web dims. "
            "If there is none, the app says the two are independent given the current evidence. Press Esc to clear.")),

    ("find", "Seeing what is going on", "Search and commands",
     "One box finds nodes, enters findings, and runs every command.",
     "<p>Press <b>Ctrl+K</b> and start typing. The first nodes found have a button for each state: click one to enter it. Or type the "
     "finding: a name and a state, or a name and a number. Put commas between several to enter them all at once.</p><p> Results include nodes by name or identifier, text inside descriptions, notes, tags and "
     "sources, and commands by name.</p>"
     + ex("Type “traffic yes” and press Enter: <i>Heavy traffic</i> is set to yes and you are taken to it. Type “traffic yes, rush hour no” to set two. Type “traffic” to jump to <i>Heavy traffic</i>. Type a first author’s name to find every node and arrow citing that study. "
          "Type “export” to see every export command.")
     + here("Enter jumps to the first result, wherever it lives, and opens its section if needed.")),

    ("isolate", "Seeing what is going on", "One node by itself",
     "See one node and only what it is connected to, and go through its connections one by one.",
     "<p>Turn on <b>Isolate</b> and click a node. Everything else goes away: on the left is what leads to it, on the right what it leads to, "
     "with the number of each connection on its line. The strongest come first.</p>"
     "<ul><li>Click a neighbor to move on to it, and <b>‹ Back</b> to return.</li>"
     "<li>Click a number to see the paper it comes from. <b>Makes sense</b>, <b>Not sure</b> and <b>Wrong</b> keep your judgment with the "
     "connection, and <b>Next ›</b> takes you to the next one.</li>"
     "<li>Purple is a number that was corrected (3.57 → 5.12: the paper's, then the one used) or that changes with another node. Click it to see why.</li>"
     "<li><b>Copy picture</b> and <b>Save picture…</b> give a clean picture to show other people.</li></ul>"
     "<p>Two percentages, such as 11.6% vs 5.1%, are the share with the first thing and the share without it.</p>"
     + ex("Click <i>Late delivery</i>: heavy traffic and a storm stand on the left, a complaint on the right, and nothing else is on the screen.")
     + here("The <b>Isolate</b> button above the canvas, or Ctrl+I. It is on from the start in a network of more than 60 nodes. Esc or "
            "<b>Show everything</b> brings the whole network back.")),

    ("focus", "Seeing what is going on", "Focus on a neighborhood",
     "Dim everything except a node and what it touches.",
     "<p>In a large web it helps to look at one node with only its direct surroundings: its parents, its children, and the other parents "
     "of its children (together called its Markov blanket: once these are known, nothing else in the web tells you more about the node).</p>"
     + ex("In a made-up network about parcels, focus on <i>Late delivery</i>. Five nodes stay bright with it: <i>Heavy traffic</i>, "
          "<i>Vehicle breakdown</i> and <i>Experienced driver</i> (its parents), <i>Customer complaint</i> (its child) and "
          "<i>Distance</i> (the other parent of Customer complaint). The other four nodes are dimmed.")
     + here("Right-click a node and choose <b>Focus on neighborhood</b>. Press Esc to return.")),

    ("unverified", "Seeing what is going on", "Show what is not verified",
     "Dim the nodes you have signed off, so the unfinished ones stand out.",
     "<p>Each node has a status: draft, needs review or verified (set on its Notes tab). In a web built up over months it is "
     "easy to lose track of which parts were checked against their sources. This view dims every verified node and leaves the "
     "rest at full strength.</p>"
     + ex("A web has 240 nodes, 180 of them verified. With this view on, the 60 that are still drafts or marked “needs review” are "
          "the only ones at full strength, and the message says how many there are.")
     + here("<b>View → Highlight what is not verified</b>. Press Esc to return. <b>View → Color nodes by → Review status</b> shows "
            "the three statuses in color instead, and the Network page of the Inspector (click empty canvas) lists things to check.")),

    # ------------------------------------------------------------------ analysis
    ("voi", "Analysis", "What to ask next",
     "Ranks the unknowns by how much each would tell you about the target.",
     "<p>Given what you already know, which finding would be most worth getting next? For each unobserved node the app works out how much, "
     "on average, learning it would reduce your uncertainty about the target. This is called value of information.</p>"
     "<p>Each row shows the share of the remaining uncertainty that finding would remove, and the range the target could move to "
     "depending on the answer.</p>"
     + ex("Target <i>Late delivery</i>, nothing known yet. <i>Customer complaint</i> ranks first: depending on the answer, late delivery "
          "would move to 34.2% or 5.0%. <i>Vehicle breakdown</i> could move it furthest (to 40.9%) but is rarely yes, so it ranks "
          "lower. <i>Distance</i> ranks last: it tells you nothing about lateness.")
     + here("Open the <b>What to ask next</b> panel and pick a target. Click a row to select that node; click a state in the row to "
            "enter the answer.")),

    ("sensitivity", "Analysis", "Sensitivity analysis",
     "Which numbers in the model matter most for your answer?",
     "<p>Every number in the model is an estimate. Sensitivity analysis asks: if this number were a bit different, how much would the "
     "answer change? Numbers that barely matter can be rough. Numbers that matter a lot deserve the best evidence you can find.</p>"
     "<p>The <b>tornado chart</b> lists the most influential numbers. Each bar shows how far the target moves when that one number is "
     "varied across its 95% interval (or by a standard step when it has no interval). Clicking a bar shows the exact curve.</p>"
     + ex("Target: late delivery given heavy traffic, 12.2%. The longest bar is the odds ratio for heavy traffic: at 2.1, the low "
          "end of its interval, the answer is 8.6%; at 4.9, the high end, it is 17.3%. The odds ratio for a vehicle breakdown "
          "barely registers here (12.0% to 12.4%), because breakdowns are rare.")
     + here("Open the <b>Sensitivity</b> panel, pick a target and state, and click <b>Run</b>. Click a bar to jump to that number in its node.")),

    ("overlap", "Analysis", "Double counting",
     "Is the same thing in the network twice?",
     "<p>A study that compares those with A and those without sees everything A does, also what A does through something else. "
     "When the network has the arrow <i>A → C</i> and also a way <i>A → B → C</i>, the part through B is in the study's number "
     "and on the way: it counts twice. The same can happen when A and B share a cause, or simply often go together.</p>"
     "<p>The check lists every such arrow and says one of three things, from what its study reports:</p>"
     "<ul><li><b>Accounted for</b>: the study adjusted for B, is mediated for B, or looked only at cases that all have B.</li>"
     "<li><b>Not accounted for</b>: it did not.</li>"
     "<li><b>Can't tell</b>: its “Adjusted for” is empty or only says “adjusted”.</li></ul>"
     "<p>What to do about it, the best first. <b>One paper has both</b>: one study reports the groups “only A”, “only B” and “both”, "
     "and its numbers replace the two arrows. <b>Take it out of the arrow</b>: the arrow A → C keeps only what is left, so that the whole "
     "network gives the study's number once. A number that was already adjusted is never corrected again. For a dotted line, first say "
     "<b>how often the two go together</b>.</p>"
     "<p>The check also finds nodes whose relative risks together pass 100%. <b>Give every cause its own chance</b> makes each cause "
     "work by itself: alone it gives the same as before, together they stay below 100%. With several causes the answer then depends a "
     "little on which state each one is compared with, which multiplying does not.</p>"
     + ex("Made-up numbers. A study finds that heavy traffic multiplies the odds of a late delivery by 3. Traffic also multiplies the odds of a "
          "breakdown by 4, and a breakdown the odds of a late delivery by 4. Read off the whole network, traffic then does more than the study "
          "found: 4.1. With the double count taken out, 2.2 is left for the arrow, and the network gives 3 again.")
     + here("Choose <b>Analyze > Check for double counting</b>, or <b>Double counting</b> in the Sensitivity panel. The arrows it finds "
            "light up on the network; press Esc to clear that. Click a line for the reason and for what can be done. Looking changes nothing, "
            "and Ctrl+Z takes back every change.")),

    ("goal", "Analysis", "Goal seek",
     "What would a number have to be for the answer to reach a given value?",
     "<p>Pick a value for the target, and the app finds, for each number in the model, what that number would need to be to produce it, "
     "sorted by the smallest change first.</p>"
     + ex("“What would make late delivery 15% instead of 12.2% in heavy traffic?” One answer: vehicle breakdowns on 7.7% of trips "
          "instead of 2%.")
     + here("In the <b>Sensitivity</b> panel, type a goal and click <b>Find</b>. Useful for checking whether a disputed number could "
            "change a conclusion.")),

    ("impact", "Analysis", "Evidence impact",
     "How much did each finding move the target?",
     "<p>When several findings are entered, this shows the contribution of each. For every finding it compares the target with and "
     "without that finding, keeping all the others.</p>"
     "<p>The <b>waterfall</b> shows the target’s value step by step as findings were added. The <b>likelihood ratio</b> column says how many "
     "times more likely that finding is when the target state is true than when it is false: above 1 supports it, below 1 counts against it.</p>"
     + ex("Heavy traffic and a customer complaint entered, target late delivery at 49.2%. Without the complaint it would be 12.2%; "
          "without the heavy traffic it would be 34.2%. The complaint carries most of the weight (likelihood ratio 7.0 against 1.9).")
     + here("Open the <b>Evidence impact</b> panel.")),

    ("conflict", "Analysis", "Conflicting evidence",
     "A warning when findings do not fit together.",
     "<p>The conflict score compares how likely your findings are together with how likely they would be if they had nothing to do "
     "with each other. A positive score means the combination is surprising under the model: either the case is unusual, a finding is wrong, "
     "or the model is missing something.</p>"
     + ex("Heavy traffic on a day with no bad weather and outside rush hour gives a high conflict score: the model says that "
          "combination is rare (10%).")
     + here("Shown at the bottom of the <b>Evidence impact</b> panel, and as a warning in the status bar when it is high.")),

    ("bands", "Analysis", "Error in the numbers (95% intervals)",
     "Give numbers an interval and see how uncertain the answers are.",
     "<p>Reported numbers come with uncertainty: a rate of 5% might have a 95% interval of 4% to 6%. You can enter that interval "
     "on any number. With <b>error bars</b> on, the app redraws every uncertain number from its interval a few hundred times, "
     "recalculates each time, and shows the range the answers fall in.</p>"
     "<p><b>Typing an interval.</b> In a table cell, type the value and then the interval. All of these are understood: "
     "<code>0.9 (0.8-0.95)</code>, <code>0.9 (0.8 to 0.95)</code>, <code>0.9 [0.8, 0.95]</code>, "
     "<code>90% (95% CI 80%-95%)</code>, <code>0.9 ± 0.05</code>, and <code>45/50</code> (counts give their own interval). "
     "In the independent-causes and risk-factor editors each number has two small fields for the low and the high end. "
     "The value must lie inside its interval; if it does not, the entry is refused and the cell says why.</p>"
     + ex("In a made-up network about parcels the baseline chance is 5% (4% to 6%) and the odds ratio for heavy traffic is 3.2 "
          "(2.1 to 4.9). With heavy traffic entered, late delivery reads 12.2% with a band from about 8% to about 19%.")
     + here("They are on from the start; <b>View → Error bars</b> hides them. They appear as a thin line on each bar and in the Watch panel. "
            "To remove an interval, type the value alone, or clear the two small fields.")
     + note("This shows uncertainty in the numbers, which is different from the chance of a state. A 12% chance with a narrow band "
            "is a confident statement about an uncertain event.")),

    ("method", "Analysis", "Exact and approximate answers",
     "How the app calculates, what it does when a web is too dense, and how it stays inside your memory.",
     "<p>Normally every answer is <b>exact</b>. The app organizes the network into clusters and passes information between them "
     "(a junction tree). This handles thousands of nodes as long as the web is not too densely tangled.</p>"
     "<p>If the clusters would need more memory than you allow, the app switches to <b>sampling</b>: it simulates many cases "
     "and weighs each by how well it fits your evidence. Sampled answers are approximate, are marked with ≈ and say how well "
     "they are known (see <a href=\"guide:precise\">Rare events and precise answers</a>). Your targets are still computed "
     "exactly whenever the part of the web that matters for them is small enough.</p>"
     "<p><b>Hundreds of causes for one node</b> are no reason to sample when each arrow has its own ratio (Risk factors). Their "
     "effects add up to a single sum, the logarithm of the odds, and that is worked out exactly without writing the table down.</p>"
     "<p><b>Memory.</b> Samples are drawn in batches and only running totals are kept, one byte per value, so the memory "
     "needed does not grow with the number of samples. The app never uses more than the limit in the calculation settings "
     "(15 GB to start with). A bigger network takes longer; it does not take more than the limit.</p>"
     "<p><b>Large networks</b> are calculated in the background: you keep working while a progress bar runs, earlier answers "
     "stay visible until new ones are ready, and finished answers are saved with the file so it opens with them. "
     "<b>Calculate: targets only</b> skips everything the targets and findings do not depend on.</p>"
     + ex("A network about parcels has 10 nodes and its largest cluster holds 4 of them (Late delivery and its three parents), "
          "which takes 16 numbers, so the status bar says <i>Exact</i>. A web of several thousand nodes built from chains and small "
          "groups stays exact as well. But 30 yes/no nodes that all influence one another would form one cluster of about a billion "
          "numbers (2 multiplied by itself 30 times), roughly 8 GB. If that is more than the memory you allow, the app samples "
          "instead and marks those answers with ≈.")
     + here("The status bar shows which method is in use. <b>Network → Calculation settings</b> sets the memory limit, how many "
            "samples are drawn, whether everything or only the targets are calculated, and how very small chances are written.")),

    ("precise", "Analysis", "Rare events and precise answers",
     "Very small chances, how well a sampled answer is known, and running until it is known well enough.",
     "<p>When a network is too dense for an exact answer the app samples. Counting how often something happens among the "
     "samples fails for rare things: an event of 1 in 250,000 would not turn up once in 20,000 samples. So the app does not "
     "count. For every sample it adds up the <b>chance</b> the event has in that sample's situation, which gives a usable "
     "answer for rare events too. Findings are handled the same way: samples are steered toward what you observed instead of "
     "being thrown away when they disagree.</p>"
     "<p>Every sampled answer comes with how well it is known (“known to within ±4% of itself”). <b>Calculate until precise</b> "
     "keeps sampling in the background until the answers are known to within the share you choose, or a largest number of "
     "samples is reached. You can go on working, pause, stop and keep what was reached, and continue later, also after "
     "saving and reopening the file.</p>"
     + ex("Made-up numbers. A fault has a true chance of 1 in 250,000. 20,000 samples contain it 0.08 times on average, so "
          "counting would nearly always answer zero. The app's first answer is instead “about 1 in 250,000”, known for example to "
          "within ±30% of itself. Ask for ±5% and the run goes on until the answer is known to lie between 1 in 263,000 and "
          "1 in 238,000.")
     + note("<b>Digits appear as they are earned.</b> A sampled percentage is written only as far as it is settled, up to "
            "the number of decimals chosen under <b>View → Look</b>. With 3 decimals chosen, an answer whose true value is "
            "98.865% reads 99% while it is known to ±0.2 points, 98.9% at ±0.02, 98.87% at ±0.002 and 98.865% at ±0.0002. "
            "Each further decimal takes about a hundred times the samples, so the first digits come at once and the last "
            "ones can take a long run. Exact answers show all the decimals straight away.")
     + note("<b>Never seen is not the same as impossible.</b> A state that no sample has shown yet is written 0% with an "
            "error of one over the number of samples: after 20,000 samples that says “under about 1 in 6,700”, not “never”. "
            "States the node's own table rules out stay at exactly 0.")
     + here("<b>Analyze → Calculate until precise…</b>. Mark the nodes you care about as targets first: only they have to reach "
            "the precision. Chances under 0.1% are written as “1 in N” (or as a small percentage or in scientific notation: "
            "<b>Network → Calculation settings</b>). The progress bar, Pause and Stop are in the status bar.")
     + note("Numbers are stored with about 16 significant digits, far more than any study supports. The limit for rare events "
            "is the sampling, not the digits, and the precision setting is how you push that limit.")
     + note("<b>What the ± covers.</b> It is worked out from the samples that were drawn, so it is wide when an answer rests "
            "on a handful of them. Around a <b>target</b> the app also draws the rare states on purpose more often, which is why "
            "marking the node you care about as a target gives a better answer for a rare event. One case stays rough and the "
            "± says so: a rare result that needs <i>two</i> rare parents at once, when those two tend to go together. The app "
            "then shows a wide ± that more samples will not shrink; an exact answer (targets only, or a less tangled "
            "network) is the way to a sharp number there.")),

    # ------------------------------------------------------------------ data
    ("update", "Working with data", "Updating from new population data",
     "Blend new cases into the tables, without throwing away what is there.",
     "<p>When you get data from a population (a spreadsheet with one row per case and one column per node), the app can adjust the "
     "tables toward what the data shows. Each existing number is treated as if it came from a certain number of earlier cases, the "
     "<b>prior weight</b>. New data is added on top.</p>"
     + ex("A table says 10% and the prior weight is 20 (as if based on 20 cases: 2 yes, 18 no). New data has 100 matching cases with 25 yes. "
          "The updated value is (2 + 25) / (20 + 100) = 22.5%. With a prior weight of 200 it would be (20 + 25) / 300 = 15%.")
     + here("<b>Data → Update from new data…</b> Pick the file, check that columns match nodes, choose the prior weight, and review every "
            "proposed change before applying. Nothing changes until you click Apply, and it can be undone. Rows with blanks are still "
            "used: the app fills in the gaps in proportion to what the model expects.")
     + here("<b>Choosing what updates.</b> Every node that would change is ticked. Untick any you want to leave alone, or use the "
            "links under the list: <b>Only the selected</b> ticks just the nodes that were selected in the window when you opened "
            "the dialog, and <b>Only “section”</b> ticks just the section you had open. <b>Leave verified nodes unticked</b> "
            "protects numbers you have already reviewed. The line above the list also says how well the tables fit this file "
            "before and after: the typical probability they gave to each recorded value. It always rises a little, because the "
            "tables are being fitted to these very cases; for a fair check use <b>Data → Test accuracy</b> with a file the "
            "network has not seen.")
     + note("Only table nodes are updated. Nodes defined by independent causes, risk factors or equations are left alone and listed as skipped.")),

    ("test", "Working with data", "Test accuracy",
     "Compare the network with one or more tables of real people.",
     "<p>Add the data sets and click <b>Run the test</b>. There are three tests.</p>"
     "<p><b>Person by person.</b> Everything the file says about somebody is set, the outcome is left unknown, and the network's chance is "
     "compared with what is real. Columns that give the answer away, such as the treatment of the outcome, are left out by themselves.</p>"
     "<ul><li><b>Calibration</b>: of all people given about 80%, do about 80% have it? Then the dot lies on the diagonal.</li>"
     "<li><b>Regression</b>: the same as one line. Slope 1 is perfect; below 1 the network is too sure of itself.</li>"
     "<li><b>Telling people apart</b>: the chances of the people who have it and of those who do not. The less they overlap the better.</li></ul>"
     "<p><b>Groups of similar people.</b> People are put in groups by a few things known about them, and the real share of each group is "
     "compared with the network's answer.</p>"
     "<p><b>What goes together.</b> How often every two things are found in the same person, really and in the network. The largest differences "
     "come first. Two causes that nearly always come together, while the network treats them as separate, are counted twice.</p>"
     "<p><b>The data.</b> A .csv or .xlsx file with one row per person (or case) and one column per node, named like the node. The cells "
     "hold the node's states, such as yes and no; empty means not known. A yes/no column can also be named like one state of a node with several. "
     "If a column has another name, select the data set and click <b>Columns…</b> A column of exact numbers named Age is put into the ranges of the node Age group. A column named “Survey weight” is used as the "
     "weight of each person; with columns “Stratum” or “Cluster” the ranges are made wider, as a rough allowance.</p>"
     "<ul><li><b>Off by</b>: how far the network is from the real share of a group, in percentage points, averaged over people. Compare it with "
     "how far off you would be by giving everybody the average.</li>"
     "<li><b>Ranking</b>: of one person who has it and one who does not, how often the network gives the first the higher chance. 50% is a coin "
     "toss, 100% is perfect. It is also called AUC.</li>"
     "<li><b>Slope</b>: see Regression above.</li>"
     "<li><b>Groups in range</b>: in how many groups the network's answer lies inside the 95% range of the real share.</li></ul>"
     + ex("In a made-up file, 200 smokers over 60 include 24 with the outcome: really 12%, and with 200 people the 95% range is 8% to 17%. If the "
          "network says 15% it is off by 3 points and inside the range.")
     + here("<b>Data → Test accuracy…</b> Every data set gets a row of its own; click one to see its groups. <b>Known about each person</b> "
            "lists what the network is told. <b>Among</b> narrows the test to some of the people, for a network that is only about them. With groups, the app takes up to four things that come before the outcome in the network and tell the most about it, "
            "and leaves out a column that is part of how the outcome is defined.")
     + note("Test with people the network's numbers do not come from. A network does well on the data it was made from, and that says little "
            "about other people. Groups of fewer than 60 people are not compared, because their real share is too uncertain.")),

    ("batch", "Working with data", "Scoring many cases and generating cases",
     "Run a whole file through the model, or simulate cases from it.",
     "<p><b>Score a file</b>: for each row of a spreadsheet, enter its values as evidence and write out the probabilities of the nodes you choose.</p>"
     "<p><b>Generate cases</b>: draw simulated cases from the model, for teaching, for testing other software, or to see what population "
     "the model implies.</p>"
     + ex("In a made-up network about parcels, score a file whose columns are <code>heavy_traffic</code> and <code>complaint</code>, one "
          "delivery per row, and choose <i>Late delivery</i> as the node to write out. A row with heavy_traffic = yes and complaint = yes gets "
          "<code>P(late_delivery=yes)</code> = 0.492 in a new column. A row with only complaint = yes gets 0.342; an empty cell simply "
          "means “not known”.")
     + here("Both are in the <b>Data</b> menu: <b>Score a file of cases…</b> and <b>Generate cases…</b>")),

    # ------------------------------------------------------------------ files and code
    ("excel", "Files and code", "Excel workbooks",
     "Write a network out as a workbook, change it in Excel, and drop it back in.",
     "<p>A workbook holds the whole network as plain tables, one sheet per kind of thing, so you can build or change a network in "
     "Excel and bring it in with everything attached: the nodes, how they connect, the numbers, and where each number comes from.</p>"
     "<table cellpadding='4' cellspacing='0'>"
     "<tr><td><b>Nodes</b></td><td>one row per node: name, section, states, how it is defined, its equation, notes, tags, your own columns. "
     "<i>Evidence type</i>, <i>Baseline status</i> (reported, worked out, guess, not known), <i>What is missing</i>, <i>Unit</i> and <i>Studied range</i> "
     "fill in what the program shows about each node. An empty baseline is not known</td></tr>"
     "<tr><td><b>Connections</b></td><td>one row per arrow: From, To, whether it is used in the calculation, how the two relate</td></tr>"
     "<tr><td><b>Sources</b></td><td>one row per study, filed on a node (Node) or on a link (From and To), values exactly as typed, "
     "with the facts for <a href=\"guide:ranking\">ranking</a>: journal, impact factor, citations, year, article type, "
     "corrections/retractions, my rank. <i>Quote</i> and <i>Longer quote</i> hold the words of the paper, <i>PDF</i> says where "
     "the paper is (a full path, or a name that is looked for next to the workbook)</td></tr>"
     "<tr><td><b>Probabilities</b></td><td>the table numbers, one row per number, with intervals</td></tr>"
     "<tr><td><b>Model numbers</b></td><td>baselines, odds ratios and “chance alone” numbers of nodes not defined by a table; <i>Only when</i> holds the situation a ratio is for</td></tr>"
     "<tr><td><b>Files</b></td><td>pictures and files, kept in a folder next to the workbook. When they add up to more than 50 MB "
     "the network links to them instead of copying them</td></tr></table>"
     "<p><b>Starting from nothing.</b> One sheet with two columns, <i>From</i> and <i>To</i>, is already a network: each name becomes "
     "a yes/no node and each row an arrow. Add the columns Citation, Measure, Value, 95% low and 95% high and each row is also a "
     "study on its arrow; repeat a pair on several rows to give one arrow several studies. Columns are found by their "
     "header, in any order, and a column the program does not know (say <i>Reviewer</i>) becomes a field of your own.</p>"
     "<p><b>For the <a href=\"guide:playground\">Playground</a>.</b> More columns help to pick connections there. On Connections, <i>Kind of link</i> (Direct, "
     "Unclear, Test or score) sorts them, and <i>Put it in</i> under <i>Your decision</i> marks the ones you want. On Sources, <i>What was compared</i> "
     "shows under each study. <i>Only about</i> names its people when they are not everybody, say <i>deliveries abroad</i>: the number waits until "
     "you pick it. <i>Does not fit the arrow</i> holds a few words where a study compares something else, "
     "say <i>per 5 km more</i> on an arrow from “Long distance”: the study stays in the list, and its number is never used.</p>"
     + ex("<b>File → Export → Excel workbook</b> writes a made-up network about parcels as a workbook: 10 rows on Nodes, 10 on "
          "Connections, 8 studies on Sources, and a folder with its one picture. Change the odds ratio for heavy traffic on the "
          "<i>Model numbers</i> sheet from 3.2 to 4, save, and drop the workbook on the window: the network opens with late "
          "delivery in heavy traffic at 14.7% where it was 12.2%.")
     + here("<b>File → Export → Excel workbook (.xlsx)</b> writes one; <b>File → Open</b> or dropping the file on the window reads one. "
            "After reading, a short summary says how many nodes, connections, sources, numbers and files came in, and lists "
            "anything that could not be placed (a misspelled node name, an arrow that would close a loop and was kept for "
            "reference, a file that was not found). The first sheet of every workbook the program writes explains the layout.")
     + "<p><b>Adding a workbook to a network you already have.</b> <b>File → Merge another network into this one…</b> takes a "
     "workbook too: its new nodes, arrows and studies are added to the open network, and nodes you already have keep their numbers.</p>"
     + note("An opened workbook is a new, unsaved network: save it as a .dwm file to keep working on it. A workbook whose rows are "
            "cases (one row per case, one column per node) is not a network; use it from the <b>Data</b> menu.")),

    ("formats", "Files and code", "Saving and moving to other programs",
     "Your work is never locked in.",
     "<p>The app’s own file (.dwm) keeps everything, including sources and figures. It is an ordinary zip file with a readable "
     "JSON document inside, so it can always be opened without this app.</p>"
     "<table cellpadding='4' cellspacing='0'>"
     "<tr><td><b>Excel workbook</b> (.xlsx)</td><td>open and save; everything, as sheets you can edit</td></tr>"
     "<tr><td><b>GeNIe / SMILE</b> (.xdsl)</td><td>open and save</td></tr>"
     "<tr><td><b>Hugin</b> (.net)</td><td>open and save; also read by SamIam, pgmpy, bnlearn, pyAgrum</td></tr>"
     "<tr><td><b>BIF and XMLBIF</b></td><td>open and save; bnlearn, pgmpy, pyAgrum</td></tr>"
     "<tr><td><b>Netica</b> (.dne)</td><td>open and save</td></tr>"
     "<tr><td><b>Python script</b></td><td>a standalone file that needs only NumPy and answers queries by itself</td></tr>"
     "<tr><td><b>pgmpy script</b>, <b>R script</b> (bnlearn)</td><td>builds the same network in those libraries</td></tr>"
     "<tr><td><b>UAI</b>, <b>GraphML</b>, <b>DOT</b></td><td>for solvers and graph drawing tools</td></tr>"
     "<tr><td><b>Spreadsheets</b></td><td>nodes, arrows, tables and all sources as CSV files</td></tr>"
     "<tr><td><b>Picture</b></td><td>PNG, SVG or PDF of the canvas</td></tr></table>"
     + ex("In a network about parcels choose <b>File → Export → GeNIe / SMILE (.xdsl)</b>, saving it as <code>delivery.xdsl</code>. "
          "That file opens in GeNIe. Open it again here (<b>File → Import…</b>) and the same ten nodes come back; observing "
          "<i>Late delivery = yes</i> still gives Heavy traffic 57.1%, exactly as before the trip.")
     + here("<b>File → Export</b>. Apart from the Excel workbook, other formats cannot hold citations and figures, so the app writes "
            "those next to the exported file as <code>name.info.json</code> and reads them back if you import that file again "
            "while the companion is still beside it (the numbers always come from the imported file). "
            "Independent-causes, risk-factor and equation nodes are exported as their full tables, and a network with time steps "
            "is written out with every step as its own node, so every program works out the same numbers "
            "(enter your findings there; an export holds the network, not the findings).")),

    ("merge", "Files and code", "Merging networks and taking a part out",
     "Bring another file into this one, or save a selection as a network of its own.",
     "<p><b>Merging</b> adds the contents of another network file to the open one. Nodes are matched by their "
     "<b>identifier</b> (the code name, such as <code>late_delivery</code>):</p>"
     "<ul><li>A node that only the other file has comes over complete: states, table, sources, figures, notes.</li>"
     "<li>A node that both have is treated as the same node. It is <b>kept exactly as it is here</b>; it only gains sources, "
     "figures, tags and fields that it did not have yet.</li>"
     "<li>If the other file has an arrow into a node that already has its own numbers here, the arrow is added as "
     "<b>reference-only</b> (dashed): its sources come along, but your table is not changed.</li>"
     "<li>Sections come over as sections. New material is placed to the right of what is already there.</li></ul>"
     + ex("Your web has <i>Heavy traffic</i> and <i>Late delivery</i>. A colleague’s file has <i>Heavy traffic</i> (same identifier), "
          "<i>Road works</i> and <i>Fuel use</i>. After merging, the two new nodes are in your web, <i>Fuel use</i> hangs "
          "off your own <i>Heavy traffic</i>, and your <i>Heavy traffic</i> numbers have not moved.")
     + here("<b>File → Merge another network into this one…</b> Any format the app opens can be merged, Excel workbooks included. Before anything changes, "
            "a summary says how many nodes are new, how many were matched, and what will be reference-only. The whole merge is "
            "one undo step.")
     + "<p><b>Taking a part out.</b> Select nodes or a section and choose <b>File → Export → Selection as a new network</b>. "
     "A copy opens in a new window, to save or export in any format. Parents that were not selected cannot come along, so "
     "the copied tables are averaged over them, and the message names them.</p>"
     + note("Matching is by identifier, not by name. Two nodes named “Traffic” with different identifiers stay separate; "
            "rename the identifier in one file first (the small <i>id</i> field under the node’s name in the Inspector) if they should become one.")),

    ("code", "Files and code", "Using node names in code",
     "Every node can be called by its identifier, in the console and in exported scripts.",
     "<p>The <b>Console</b> panel is a Python prompt connected to the open network as <code>net</code>.</p>"
     + ex("<code>net[\"late_delivery\"].p(\"yes\")</code> &nbsp;the current probability<br>"
          "<code>net[\"heavy_traffic\"].observe(\"yes\")</code> &nbsp;enter a finding<br>"
          "<code>net.query(\"late_delivery\", {\"heavy_traffic\": \"yes\", \"breakdown\": \"yes\"})</code> &nbsp;a one-off question<br>"
          "<code>net.query(\"late_delivery\", do={\"heavy_traffic\": \"yes\"})</code> &nbsp;an intervention<br>"
          "<code>net[\"late_delivery\"].sources</code>, <code>.notes</code>, <code>.custom</code> &nbsp;the embedded information<br>"
          "<code>net.what_to_ask_next(\"late_delivery\", top=3)</code>")
     + here("The same package works outside the app: <code>import dwm; net = dwm.load(\"my.dwm\")</code>, and "
            "<code>dwm.load(\"my.xlsx\")</code> reads a workbook. "
            "The exported Python script needs no package at all: it contains the tables and a small <code>query()</code> function.")),

    ("shortcuts", "Files and code", "Keyboard and mouse",
     "The handful of shortcuts worth knowing.",
     "<table cellpadding='4' cellspacing='0'>"
     "<tr><td><b>Double-click empty canvas</b></td><td>New node</td></tr>"
     "<tr><td><b>Drag from a blue edge dot</b></td><td>Draw an arrow</td></tr>"
     "<tr><td><b>Click a state</b> of the selected node, or double-click it on any node</td><td>Say that this is the case (again to take it back)</td></tr>"
     "<tr><td><b>Double-click a title</b> or F2</td><td>Rename</td></tr>"
     "<tr><td><b>Scroll</b></td><td>Zoom</td></tr>"
     "<tr><td><b>Drag the empty background</b>, or middle button</td><td>Move around</td></tr>"
     "<tr><td><b>Shift + drag</b> on the background</td><td>Select several nodes with a box</td></tr>"
     "<tr><td><b>F</b></td><td>Fit everything in view</td></tr>"
     "<tr><td><b>Ctrl+K</b></td><td>Search nodes and commands</td></tr>"
     "<tr><td><b>N</b>, <b>A</b>, <b>V</b></td><td>Node tool, arrow tool, back to select</td></tr>"
     "<tr><td><b>T</b>, <b>W</b></td><td>Toggle target, toggle watch</td></tr>"
     "<tr><td><b>Ctrl+I</b></td><td>Isolate: show one node and what it is connected to</td></tr>"
     "<tr><td><b>Ctrl+P</b></td><td>The Playground, and back to the network</td></tr>"
     "<tr><td><b>Ctrl+G</b></td><td>Group into section</td></tr>"
     "<tr><td><b>Ctrl+Z</b>, <b>Ctrl+Y</b></td><td>Undo, redo</td></tr>"
     "<tr><td><b>Ctrl+C</b>, <b>Ctrl+V</b></td><td>Copy and paste nodes; paste a picture onto the selected node or study</td></tr>"
     "<tr><td><b>Drop a file on the window</b></td><td>A network or workbook opens; any other file is attached to the node or arrow it lands on</td></tr>"
     "<tr><td><b>Delete</b></td><td>Delete the selection</td></tr>"
     "<tr><td><b>Esc</b></td><td>Clear highlight, return to the select tool</td></tr>"
     "<tr><td><b>F1</b></td><td>This guide</td></tr></table>"),
]

BY_ID = {t[0]: t for t in TOPICS}


def summary(topic: str) -> str:
    t = BY_ID.get(topic)
    return t[3] if t else ""
