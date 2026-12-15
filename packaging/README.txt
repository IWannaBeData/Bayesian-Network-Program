Open Source Bayesian Network
============================

A Bayesian network editor for any subject, where every number can carry its evidence. It runs entirely on this
computer. Source code and updates: https://github.com/IWannaBeData/Open-Source-Bayesian-Network


Starting it
-----------
Double-click the shortcut called "Open Source Bayesian Network" in this folder (the one with the blue icon).

If the shortcut is not there, or the folder was just moved or copied, double-click
"Start Open Source Bayesian Network.bat" once. It starts the program, and the program writes a fresh shortcut into
this folder.

Nothing is installed. The whole program is this folder. Inside the program, the Help menu can put a shortcut on
the desktop, add the program to the Start menu, and make .dwm files open with it. A running window can also be
pinned to the taskbar in the usual way.

The very first start on a PC can take ten to twenty seconds while Windows checks the program's files. A small
"Starting" card is on screen during that time. Later starts take a second or two.

There is no .exe of the program's own, on purpose. The program is run by the signed pythonw.exe in the runtime
folder. Windows Smart App Control refuses small unsigned .exe files, and this way nothing has to be unblocked.


Learning it
-----------
Press F1 in the program for the Guide. Every feature has a short page with an example, and most pages have a
"Show me" button that opens a small example network set up to show the idea. Every panel also has a small "?"
that opens the matching page.


What is in this folder
----------------------
Open Source Bayesian Network         The shortcut that starts the program. The program rewrites it when the folder
                               has moved. It runs: runtime\pythonw.exe -E -s app\run_dwm.pyw
Start Open Source Bayesian Network.bat   Starts the program too, from wherever the folder is.
app\dwm\                       The program itself, as readable Python source. Nothing is hidden or compiled.
app\run_dwm.pyw                The start script.
app\selfcheck.py               Checks that this copy works on this computer (see the end of this file).
app\tests\                     Automated checks of the math, the file formats and the window (run with pytest).
runtime\                       Python 3.13 for Windows with NumPy and Qt (PySide6). Unmodified copies.
packaging\                     How this folder was put together, so that it can be rebuilt.
LICENSE.txt                    The program's own license (MIT).
LICENSES.txt                   The licenses of Python, NumPy and Qt.


Your files
----------
Networks are saved where you choose, as .dwm files. A .dwm file is an ordinary zip archive: inside is model.json
(readable text with every node, number, source and note), the embedded figures, and a README.

File > Export writes the network for other programs: an Excel workbook with everything in it, GeNIe (.xdsl), Hugin (.net), BIF, XMLBIF, Netica (.dne),
UAI, JSON, a standalone Python script, a pgmpy script, an R (bnlearn) script, spreadsheets, and pictures.

Settings, saved nodes, autosave copies and the problem log are kept in:
    %APPDATA%\OpenSourceBayesianNetwork


Using a network from your own Python code
-----------------------------------------
The same engine that runs the program can be used without the window:

    runtime\python.exe
    >>> import sys; sys.path.insert(0, "app")
    >>> import dwm
    >>> net = dwm.load(r"C:\path\to\my network.dwm")
    >>> net["heavy_traffic"].observe("yes")
    >>> net.query("late_delivery")
    >>> net.query("late_delivery", {"complaint": "yes"}, do={"breakdown": "yes"})

To add other Python packages to this copy of Python:

    runtime\python.exe -m pip install pandas

The Console panel inside the program gives the same access to the open network (it is called net there).


Moving, copying, removing
-------------------------
Move or copy the whole folder anywhere, including to another Windows PC. Start it once with
"Start Open Source Bayesian Network.bat" afterwards, so the shortcut in the folder points at the new place. Shortcuts
you put on the desktop or in the Start menu still point at the old place: make them again from the Help menu.

To remove the program, delete the folder, any desktop or Start menu shortcut you made, and
%APPDATA%\OpenSourceBayesianNetwork if you also want the settings gone. Your .dwm files are not touched.


If something goes wrong
-----------------------
"Start with a console (troubleshooting).bat" starts the program with a text window that keeps any error message
on screen. Problems are also written to %APPDATA%\OpenSourceBayesianNetwork\log.txt (Help > "Open the problem log").
If the program ever closes without saving, it offers the unsaved work the next time it starts.

To check this copy of the program, open a Command Prompt in this folder and run:

    runtime\python.exe app\selfcheck.py

It tests Python, NumPy, Qt, the math, the file formats and shortcut making, opens the window on an example for a
moment, and prints what it found.

To make the shortcuts without opening the program:

    cd app
    ..\runtime\python.exe -m dwm.winshell folder desktop startmenu
