# Changelog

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
