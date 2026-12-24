"""Files whose folder was moved are found again: linked papers, recent files, the Playground's list of papers."""
import os

import pytest

from dwm import io as IO
from dwm.core import places
from dwm.core.model import Attachment, Network


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(places, "_moved", {})
    monkeypatch.setattr(places, "_missed", {})


def put(*parts) -> str:
    path = os.path.join(*map(str, parts))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4")
    return path


def test_folders_that_were_moved_together_find_each_other(tmp_path):
    paper = put(tmp_path, "Project", "Papers", "Smoking", "P1.pdf")
    other = put(tmp_path, "Project", "Papers", "Diet", "P2.pdf")
    net = put(tmp_path, "Project", "Networks", "2026", "one.dwm")
    old = os.path.join(tmp_path, "Downloads", "Papers")
    assert places.find(paper) == paper and places.find("") == "" and places.find(os.path.join(old, "Smoking", "P1.pdf")) == ""
    assert Attachment(name="P1.pdf", path=os.path.join(old, "Smoking", "P1.pdf")).find(net) == paper
    assert places.find(os.path.join(old, "Diet", "P2.pdf")) == other                # the first one said where the folder went
    assert places.find(os.path.join(old, "Diet", "P3.pdf"), net, wide=True) == ""
    assert places.find("C:\\Users\\someone\\Downloads\\Papers\\Smoking\\P1.pdf", net) == paper       # written on another computer
    assert places.find("C:\\Users\\someone\\Downloads\\Other\\P1.pdf", net) == ""   # the same name in another folder is another paper


def test_a_moved_folder_is_looked_for_next_to_its_old_place(tmp_path):
    os.makedirs(tmp_path / "Downloads")
    now = put(tmp_path, "Project", "Networks", "one.dwm")
    old = os.path.join(tmp_path, "Downloads", "Networks", "one.dwm")
    assert places.find(old) == "" and places.find(old, wide=True) == now
    assert places.find(os.path.dirname(old), wide=True, there=os.path.isdir) == os.path.dirname(now)
    places._moved.clear()
    assert places.find(os.path.join(tmp_path, "Downloads", "one.dwm"), wide=True) == ""      # only the name: that can be anything
    put(tmp_path, "Downloads", "Archive", "Notes", "x.dwm")                                  # moved further down
    assert places.find(os.path.join(tmp_path, "Downloads", "Notes", "x.dwm"), wide=True).endswith(os.path.join("Archive", "Notes", "x.dwm"))


def test_a_thousand_dead_links_are_not_a_thousand_searches(tmp_path, monkeypatch):
    looked = []
    scan = os.scandir
    monkeypatch.setattr(places.os, "scandir", lambda p: (looked.append(p), scan(p))[1])
    for i in range(1000):
        assert places.find(os.path.join(tmp_path, "Gone", f"P{i}.pdf"), wide=True) == ""
    assert len(looked) < 10


def test_a_workbook_with_full_paths_finds_papers_that_moved_with_it(tmp_path):
    from dwm.io import excel as X
    from dwm.io.tabular import write_xlsx
    old = os.path.join(tmp_path, "Downloads", "Papers", "Smoking", "P1.pdf")
    paper = put(tmp_path, "Project", "Papers", "Smoking", "P1.pdf")
    book = os.path.join(tmp_path, "Project", "Lists", "list.xlsx")
    os.makedirs(os.path.dirname(book))
    write_xlsx(book, [{"name": "Connections", "rows": [["From", "To", "Measure", "Value", "Citation", "PDF"],
                                                       ["Smoking", "Cough", "Odds ratio", "2.0", "Example entry (not a real study)", old]]}])
    net = X.load(book)
    (arc,) = net.arcs.values()
    assert [a.path for a in arc.attachments] == [paper]


# ------------------------------------------------------------------ in the window

@pytest.fixture
def window(tmp_path, monkeypatch):
    import sys

    from PySide6.QtWidgets import QApplication
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    from dwm.gui import mainwindow as MW
    from dwm.gui.document import settings
    theme.apply(app)
    before = list(MW.WINDOWS)
    kept = {k: settings().value(k) for k in ("recent", "last_dir", "export_dir")}
    for k in kept:
        settings().remove(k)
    yield MW.MainWindow()
    for w in [w for w in MW.WINDOWS if w not in before]:
        w.doc.dirty = False
        w.close()
    for k, v in kept.items():
        settings().remove(k) if v is None else settings().setValue(k, v)


def a_network(path) -> str:
    net = Network("Example")
    net.add_node("a", "A", cpt=[0.2, 0.8])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    IO.save(net, str(path))
    return str(path)


def test_recent_files_that_were_moved_are_still_in_the_menu(window, tmp_path):
    from dwm.gui.document import recent_files, settings
    old = [a_network(tmp_path / "Downloads" / "Networks" / f"{k}.dwm") for k in ("one", "two", "gone")]
    settings().setValue("recent", old + [str(tmp_path / "Elsewhere" / "never.dwm")])
    os.rename(tmp_path / "Downloads" / "Networks", tmp_path / "Networks")
    os.makedirs(tmp_path / "Project")
    os.rename(tmp_path / "Networks", tmp_path / "Project" / "Networks")
    os.remove(tmp_path / "Project" / "Networks" / "gone.dwm")
    now = [str(tmp_path / "Project" / "Networks" / f"{k}.dwm") for k in ("one", "two")]
    window.recent_menu.aboutToShow.emit()
    assert [a.toolTip() for a in window.recent_menu.actions()] == now
    window.recent_menu.actions()[1].trigger()                   # it opens, and is in the list once
    assert window.doc.path == now[1] and recent_files()[0] == now[1] and old[1] not in recent_files()
    window.recent_menu.aboutToShow.emit()
    assert [a.toolTip() for a in window.recent_menu.actions()] == now[::-1]


def test_a_dialog_opens_in_the_folder_where_it_is_now(window, tmp_path):
    from dwm.gui.document import settings, start_folder
    os.makedirs(tmp_path / "Downloads" / "Lists" / "2026")
    settings().setValue("last_dir", str(tmp_path / "Downloads" / "Lists" / "2026"))
    assert start_folder("last_dir") == str(tmp_path / "Downloads" / "Lists" / "2026")
    os.makedirs(tmp_path / "Project")
    os.rename(tmp_path / "Downloads" / "Lists", tmp_path / "Project" / "Lists")
    assert start_folder("last_dir") == str(tmp_path / "Project" / "Lists" / "2026")
    os.rename(tmp_path / "Project" / "Lists", tmp_path / "Project" / "Other")
    settings().setValue("last_dir", str(tmp_path / "Nowhere" / "x"))
    folder = start_folder("last_dir")
    assert os.path.isdir(folder) and not folder.startswith(str(tmp_path / "Project"))


def test_a_linked_paper_of_a_network_that_was_moved_opens(window, tmp_path):
    paper = put(tmp_path, "Downloads", "Papers", "P1.pdf")
    path = a_network(tmp_path / "Downloads" / "Networks" / "one.dwm")
    window.open_path(path)
    window.doc.net.nodes["a"].attachments.append(Attachment(name="P1.pdf", path=paper))
    assert window._write(path)
    os.rename(tmp_path / "Downloads", tmp_path / "Project")
    now = str(tmp_path / "Project" / "Networks" / "one.dwm")
    again = window.open_path(now)
    (a,) = again.doc.net.nodes["a"].attachments
    assert again.doc.path == now and a.find(now) == str(tmp_path / "Project" / "Papers" / "P1.pdf")
