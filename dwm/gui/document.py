"""The open document: the network plus undo history, live results, and the actions the
interface performs on it. Every view listens to `changed` and `resultsChanged`."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import pickle
import shutil
import time
import zlib

import numpy as np
from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QTimer, Signal

from ..core import analysis as A
from ..core import bring as BR
from ..core import gaps as G
from ..core import medical as MD
from ..core import places
from ..core import rules
from ..core.definitions import rename_names
from ..core.model import (CHANCE, DECISION, UTILITY, Arc, ModelError, Network, Node, Submodel, unique_id)

CLIP_MIME = "application/x-dwm-nodes"

HEAVY_NODES = 2500      # from this many nodes on, the network is calculated in the background


SETTINGS_KEY = "OpenSourceBayesianNetwork"
_OLD_SETTINGS_KEY = "DiagnosticWebModeler"      # the program's first name


def settings() -> QSettings:
    own = os.environ.get("DWM_SETTINGS")        # a folder: the tests must never touch a person's own settings
    if own:
        return QSettings(os.path.join(own, SETTINGS_KEY + ".ini"), QSettings.Format.IniFormat)
    s = QSettings(SETTINGS_KEY, SETTINGS_KEY)
    if not s.contains("_carried_over"):
        _carry_over_settings(s)
    return s


def _carry_over_settings(s: QSettings) -> None:
    """Copy settings saved under the program's first name (recent files, window layout, preferences) once."""
    try:
        old = QSettings(_OLD_SETTINGS_KEY, _OLD_SETTINGS_KEY)
        if not s.allKeys():
            for k in old.allKeys():
                s.setValue(k, old.value(k))
        s.setValue("_carried_over", True)
        s.sync()
    except Exception:       # noqa: BLE001
        pass


def recent_files() -> list[str]:
    """Recently opened files, newest first. (On Windows a one-item list comes back from the registry
    as a plain string, so normalize.)"""
    v = settings().value("recent", [])
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v if x]


def files_now(near: str = "") -> list[str]:
    """The recent files that are there. One whose folder was moved is found again, `near` a file that is open or beside its old place."""
    return list(dict.fromkeys(p for p in (places.find(p, near, wide=True) for p in recent_files()) if p))


def start_folder(key: str) -> str:
    """Where a file dialog opens: the folder last used for this kind of file (or where it is now), else the one last used for
    another kind, else the Documents folder (never the program's own folder)."""
    st = settings()
    for k in dict.fromkeys((key, "last_dir", "export_dir")):
        folder = places.find(str(st.value(k, "") or ""), wide=True, there=os.path.isdir)
        if folder:
            return folder
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return docs if docs and os.path.isdir(docs) else os.path.expanduser("~")


def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, SETTINGS_KEY)
    old = os.path.join(base, _OLD_SETTINGS_KEY)
    if not os.path.isdir(d) and os.path.isdir(old):
        try:
            # the program's first name: copy (never move) its saved nodes, autosaves and log, once
            shutil.copytree(old, d)
        except OSError:
            pass
    os.makedirs(d, exist_ok=True)
    return d


class Document(QObject):
    changed = Signal(str, object)       # kind: structure | params | evidence | info | look | all ; origin
    resultsChanged = Signal()
    message = Signal(str)
    found = Signal(str)                 # a finding was entered on this node (after everything was recalculated)
    titleChanged = Signal()
    nodeRenamed = Signal(str, str)      # old id, new id (sent before `changed`)
    loaded = Signal()                   # a different network was opened in this window
    calcChanged = Signal()              # a background calculation started, moved on, paused or ended

    def __init__(self, net: Network | None = None, path: str | None = None):
        super().__init__()
        self.net = net if net is not None else Network("Untitled")      # one without nodes may still have a page in it
        self.path = path
        self.dirty = False
        self.play = getattr(self.net, "page", None)     # the page of the Playground that belongs to it (core/logic.py)
        self.play_kept()
        self.results = None
        self._baseline = None
        self._baseline_key = None
        self._infl = None
        self._infl_key = None
        self._tshare_ready = False
        self._tshare = None
        self.changed.connect(self._drop_target_shares)
        self.loaded.connect(self._drop_target_shares)
        self.bands = None
        self._bands_key = None
        self.utilities = {}
        self.show_bands = bool(self.net.settings.get("show_bands", True))
        self._settle_mode()
        if not self.net.nodes:
            self.net.settings["roomy"] = True           # (see layout.make_room)
        self._undo: list[tuple[str, tuple]] = []
        self._redo: list[tuple[str, tuple]] = []
        self._last_commit = ("", 0.0)
        self._saved_state = None
        self._band_timer = QTimer(self)
        self._band_timer.setSingleShot(True)
        self._band_timer.timeout.connect(self._band_slice)
        self._redraws = None            # the error bars being worked out, a little at a time (analysis.Redraws)
        self._band_job = None           # or beside the window, where one redraw takes long (calcjob.BandJob)
        self._bands_rest = False        # nobody sees them now
        self.hints = None               # callable -> (node ids, arrow keys) being edited right now (set by the window)
        self._verify_timer = QTimer(self)
        self._verify_timer.setInterval(120)
        self._verify_timer.timeout.connect(self._verify_some)
        self._marks = G.marks(self.net)
        self._shares_settled()
        self._undo.append(("Open", self._snapshot()))
        self._saved_at = 1 if path else -1      # the length of the undo list at the saved state (-1: not in the list)
        self.job = None                 # background calculation in progress (large networks)
        self._old_jobs = []
        self.calc_info = None           # latest progress of the job
        self.stale = False              # the answers shown belong to an earlier state of the network
        self.precise = None             # {"tolerance", "max_samples"} while a run-until-precise was asked for
        self.saved_run = None           # state of an unfinished precise run, kept with the file
        self._job_timer = QTimer(self)
        self._job_timer.setSingleShot(True)
        self._job_timer.timeout.connect(self._start_job)
        self._standing = None
        if not self._use_kept():          # a file that carries its answers opens showing them
            self.recompute()

    # ------------------------------------------------------------ undo
    # A snapshot holds the network as compressed JSON, split into blocks of nodes and blocks of
    # arrows. A block that did not change since the last snapshot is not written again: the new
    # snapshot points at the same bytes. Whether a block changed is found by a fast fingerprint of
    # its objects, so that on a network of 200,000 nodes one edit costs a moment, not the time to
    # write the whole network out.
    @staticmethod
    def _block_count(n: int) -> int:
        nb = 1
        while nb < 4096 and n // nb > 192:
            nb *= 2
        return nb

    @staticmethod
    def _blob(group) -> bytes:
        return zlib.compress(json.dumps([x.to_dict() for x in group], ensure_ascii=False).encode("utf-8"), 3)

    @staticmethod
    def _sig(group):
        try:
            return hashlib.blake2b(pickle.dumps(group, protocol=5), digest_size=16).digest()
        except Exception:       # noqa: BLE001 - something unpicklable in a custom field: always write the block out
            return None

    def _blocks(self, items, key_of, cache_name: str, quick: bool, hints=(), same_keys: bool = False):
        """Group `items` into blocks by a stable hash of their key and return one blob per block.

        Normally every block is fingerprinted and written again when the fingerprint moved. With
        `quick` (very large networks) only the blocks that hold a touched, hinted, added or removed
        object are looked at; the rest are taken from the last snapshot and checked in idle time
        (see _verify_some)."""
        items = list(items)
        nb = self._block_count(len(items))
        cache = self.__dict__.setdefault("_snap_" + cache_name, {"nb": 0, "sig": {}, "blob": {}, "keys": None})
        fresh = cache["nb"] != nb
        if fresh:
            cache.update(nb=nb, sig={}, blob={}, keys=None)
        mask = nb - 1
        block_of = (lambda k: 0) if nb == 1 else (lambda k: zlib.crc32(k.encode("utf-8")) & mask)
        only = None
        if quick and not fresh and cache["keys"] is not None and len(cache["blob"]) == nb:
            only = set()
            if not same_keys:
                keys = {key_of(it) for it in items}
                for k in keys ^ cache["keys"]:              # added or removed
                    only.add(block_of(k))
                cache["keys"] = keys
            for it in items:
                if "_t" in it.__dict__:
                    only.add(block_of(key_of(it)))
            for k in hints:
                only.add(block_of(k))
        elif not (same_keys and cache["keys"] is not None):
            cache["keys"] = {key_of(it) for it in items}
        groups = {}
        if only is None:
            groups = {i: [] for i in range(nb)}
            if nb == 1:
                groups[0] = items
            else:
                for it in items:
                    groups[block_of(key_of(it))].append(it)
        elif only:
            groups = {i: [] for i in only}
            for it in items:
                b = block_of(key_of(it))
                if b in groups:
                    groups[b].append(it)
        for i, g in groups.items():
            sig = self._sig(g)
            if sig is None or cache["sig"].get(i) != sig or i not in cache["blob"]:
                cache["sig"][i] = sig
                cache["blob"][i] = self._blob(g)
            for it in g:
                it.__dict__.pop("_t", None)
        return tuple(cache["blob"][i] for i in range(nb))

    def _snapshot(self, full: bool = True) -> tuple:
        net = self.net
        net.color_tags()                    # part of the step that brought the tag, not of whatever draws it first
        quick = (not full) and self.heavy()
        hint_nodes, hint_arcs = (), ()
        if quick and self.hints is not None:
            try:
                hint_nodes, hint_arcs = self.hints()
            except Exception:       # noqa: BLE001
                hint_nodes, hint_arcs = (), ()
        order = tuple(net.nodes)
        arc_order = tuple(net.arcs)
        prev = self._undo[-1][1] if self._undo else None
        same_n = same_a = False
        if prev is not None:                 # share what is equal with the snapshot before
            if prev[3] == order:
                order, same_n = prev[3], True
            if prev[4] == arc_order:
                arc_order, same_a = prev[4], True
        nodes = self._blocks(net.nodes.values(), lambda n: n.id, "nodes", quick,
                             [i for i in hint_nodes if i in net.nodes], same_n)
        arcs = self._blocks(net.arcs.values(), lambda a: a.child + "\x00" + a.parent, "arcs", quick,
                            [k[1] + "\x00" + k[0] for k in hint_arcs if tuple(k) in net.arcs], same_a)
        rest = zlib.compress(json.dumps(net.to_dict(parts=False), ensure_ascii=False).encode("utf-8"), 3)
        if quick:
            self._verify_timer.start()
        return (nodes, arcs, rest, order, arc_order)

    def _verify_some(self, budget: float = 0.03, force: bool = False):
        """Idle-time check for very large networks: fingerprint a few blocks that the quick snapshot
        took on trust. A block that did change (an edit made in a way that leaves no mark) is
        written out and put into the latest undo step."""
        if not self.heavy() or not self._undo:
            self._verify_timer.stop()
            return
        from PySide6.QtWidgets import QApplication
        if not force and (QApplication.activeModalWidget() is not None
                          or QApplication.mouseButtons() != Qt.MouseButton.NoButton):
            return                              # an edit may be half-way: look again later
        net = self.net
        t0 = time.perf_counter()
        for name, objs, key_of, slot in (("nodes", net.nodes, lambda n: n.id, 0),
                                         ("arcs", net.arcs, lambda a: a.child + "\x00" + a.parent, 1)):
            cache = self.__dict__.get("_snap_" + name)
            if not cache or cache["nb"] <= 1 or len(cache["blob"]) != cache["nb"]:
                continue
            nb = cache["nb"]
            groups = cache.get("groups")
            if groups is None or cache.get("groups_for") != (len(objs), self._undo[-1][1][3 + slot]):
                mask = nb - 1
                groups = [[] for _ in range(nb)]
                for it in objs.values():
                    groups[zlib.crc32(key_of(it).encode("utf-8")) & mask].append(it)
                cache["groups"] = groups
                cache["groups_for"] = (len(objs), self._undo[-1][1][3 + slot])
                cache.setdefault("cursor", 0)
            while time.perf_counter() - t0 < budget:
                i = cache["cursor"] = (cache.get("cursor", 0) + 1) % nb
                cache["checked"] = cache.get("checked", 0) + 1
                g = groups[i]
                sig = self._sig(g)
                if sig is not None and cache["sig"].get(i) == sig:
                    continue
                blob = self._blob(g)
                cache["sig"][i] = sig
                if blob != cache["blob"][i]:
                    cache["blob"][i] = blob
                    label, snap = self._undo[-1]
                    part = list(snap[slot])
                    part[i] = blob
                    self._undo[-1] = (label, snap[:slot] + (tuple(part),) + snap[slot + 1:])
            if time.perf_counter() - t0 >= budget:
                return

    @staticmethod
    def snapshot_dict(snap: tuple) -> dict:
        """The network a snapshot holds, as the same plain data Network.to_dict() gives."""
        nodes, arcs, rest, order, arc_order = snap
        d = json.loads(zlib.decompress(rest).decode("utf-8"))
        by_id = {}
        for blob in nodes:
            for nd in json.loads(zlib.decompress(blob).decode("utf-8")):
                by_id[nd["id"]] = nd
        d["nodes"] = [by_id[i] for i in order]
        by_key = {}
        for blob in arcs:
            for ad in json.loads(zlib.decompress(blob).decode("utf-8")):
                by_key[(ad["parent"], ad["child"])] = ad
        d["arcs"] = [by_key[k] for k in arc_order]
        return d

    def _restore(self, snap: tuple):
        blobs = self.net.blobs
        self.net = Network.from_dict(self.snapshot_dict(snap))
        self.net.blobs = blobs
        self._shares_settled()
        # the block cache now describes this snapshot; its fingerprints are worked out again when needed
        for name, slot in (("nodes", 0), ("arcs", 1)):
            cache = self.__dict__.get("_snap_" + name)
            if cache is not None and cache["nb"] == len(snap[slot]):
                cache["blob"] = dict(enumerate(snap[slot]))
                cache["sig"] = {}
                cache["keys"] = None
                cache.pop("groups", None)
            elif cache is not None:
                cache.update(nb=0, sig={}, blob={}, keys=None)
                cache.pop("groups", None)

    def commit(self, label: str, kind: str = "structure", origin=None, merge: bool = False, full: bool = False):
        """Record the current state as an undo step and tell every view what changed. `full` asks for
        every object to be looked at even on a very large network (after a script, an import or a merge)."""
        now = time.time()
        if kind in ("structure", "params", "all"):
            self._marks = G.settle(self.net, self._marks)       # a missing number that was typed is no longer missing
            full = self._keep_shares() or full
        snap = self._snapshot(full=full or kind == "all")
        at = getattr(self, "_saved_at", -1)     # how long the undo list was when the file was saved or opened
        if merge and self._last_commit[0] == label and now - self._last_commit[1] < 2.0 and len(self._undo) > 1:
            if len(self._undo) <= at:
                self._saved_at = -1             # the saved state itself is overwritten or left behind
            self._undo[-1] = (label, snap)
        else:
            if len(self._undo) < at:
                self._saved_at = -1
            self._undo.append((label, snap))
            if len(self._undo) > 300:
                self._undo.pop(0)
                if self._saved_at > 0:
                    self._saved_at -= 1
                    if self._saved_at == 0:
                        self._saved_at = -1
        self._last_commit = (label, now)
        self._redo.clear()
        self.dirty = True
        self.titleChanged.emit()
        self.changed.emit(kind, origin)
        if kind in ("structure", "params", "evidence", "all"):
            self.recompute()
        self.tell_notices()

    def _keep_shares(self) -> bool:
        """In a network made from a page of the Playground, how common a node is in everybody stays what was said when something that
        leads to it changes. True when a number was moved for that."""
        try:
            moved, said = BR.keep(self.net)
        except Exception as e:      # noqa: BLE001 - the edit itself must never be lost over this
            moved, said = {None}, [f"Could not look after how common the nodes are: {e}"]
        self.net.notices += said
        if moved:
            self._marks = G.marks(self.net)
        return bool(moved)

    def _shares_settled(self):
        """A file was opened, or a step taken back: how common everything is stays as it is there."""
        if self.net.settings.get(BR.MADE):
            if self.heavy() or any(n.stays for n in self.net.nodes.values()):
                BR.settled(self.net)
            else:
                self._keep_shares()         # the first look at a network that was just made, or came from an earlier version

    def tell_notices(self):
        """Say what the last edit (or opening a file) changed beyond what was asked for."""
        told, self.net.notices = self.net.notices, []
        if told:
            self.message.emit(" ".join(dict.fromkeys(told)))

    def can_undo(self):
        return len(self._undo) > 1

    def can_redo(self):
        return bool(self._redo)

    def undo_label(self):
        return self._undo[-1][0] if self.can_undo() else ""

    def redo_label(self):
        return self._redo[-1][0] if self._redo else ""

    def undo(self):
        if not self.can_undo():
            return
        self._redo.append(self._undo.pop())
        self._restore(self._undo[-1][1])
        self._after_history()

    def redo(self):
        if not self._redo:
            return
        item = self._redo.pop()
        self._undo.append(item)
        self._restore(item[1])
        self._after_history()

    def _after_history(self):
        self._marks = G.marks(self.net)
        self._last_commit = ("", 0.0)
        # back at the state that was saved or opened, there is nothing to save
        self.dirty = len(self._undo) != getattr(self, "_saved_at", -1)
        self.titleChanged.emit()
        self.changed.emit("all", None)
        self.recompute()

    # ---- the page of the Playground: it is saved with the network, and has its own undo
    def play_kept(self):
        """The page is as it stands in the file."""
        self._play_at = self.play.edits if self.play is not None else 0
        self._play_told = False

    @property
    def play_dirty(self) -> bool:
        return self.play is not None and self.play.edits != self._play_at

    def play_changed(self, sure: bool = False):
        """Something was done on the page. `sure`: something it does not count itself, such as the paper that was picked."""
        if sure and self.play is not None:
            self.play.edits += 1
        if self.play_dirty != self._play_told:
            self._play_told = self.play_dirty
            self.titleChanged.emit()

    @property
    def unsaved(self) -> bool:
        """Closing now would lose something."""
        return self.dirty and bool(self.net.nodes) or self.play_dirty and len(self.play) > 0

    def whole(self) -> Network:
        """The network with its page, as it goes into a file."""
        self.net.page = self.play
        return self.net

    def mark_saved(self):
        self.dirty = False
        self.play_kept()
        self._saved_at = len(self._undo)
        self.titleChanged.emit()

    # ------------------------------------------------------------ results
    def heavy(self) -> bool:
        """A network this large is calculated in the background, and the extras that need many
        recalculations (bands, before-and-after marks, colouring by target) are left out."""
        return len(self.net.nodes) >= HEAVY_NODES

    def _take(self, res):
        """Keep new answers. An answer that rests on a number nobody gave has no value to show. The engine blanks those
        itself; answers that come from a long run, or were kept in the file, are blanked here."""
        self._standing = None
        self.results = res if res is None else self._blanked(res, self._standings())

    def _blanked(self, res, standing):
        gone = [i for i, s in standing.items() if s == G.UNKNOWN and i in res.marginals]
        if not gone:
            return res
        res = copy.copy(res)
        res.marginals = dict(res.marginals)
        for i in gone:
            res.marginals[i] = np.full(len(res.marginals[i]), np.nan)
        return res

    def _standings(self) -> dict:
        if self._standing is None:
            try:
                self._standing = G.standing(self.net)
            except Exception:       # noqa: BLE001 - never let this take the window down
                self._standing = {}
        return self._standing

    def standing(self, nid: str) -> str:
        """What the shown answer of a node rests on: "known", "unknown" (a number nobody gave), "guess", or "assumes"
        (right when a risk factor nobody has a rate for is absent)."""
        return self._standings().get(nid, "known")

    def recompute(self, keep_precise: bool = False):
        net = self.net
        self._standing = None
        if not keep_precise:
            self.precise = None
            self.saved_run = None
        if self.heavy():
            self._cancel_job()
            self.stale = self.results is not None
            self.utilities = {}
            self.bands = None
            self.calc_info = {"phase": "Waiting", "count": 0, "goal": 1, "error": None, "seconds": 0.0}
            self._job_timer.start(150)
            self.calcChanged.emit()
            self.resultsChanged.emit()
            return
        self._cancel_job()
        self.stale = False
        try:
            self._take(net.engine().infer(partial=True))
            if self.results.problem:
                self.message.emit(self.results.problem)
            elif self.results.weak:
                self.message.emit(self.results.weak)
        except ModelError as e:
            self.results = None
            self.message.emit(str(e))
        except Exception as e:      # noqa: BLE001 - never let a bad definition take the window down
            self.results = None
            self.message.emit(f"Could not calculate: {e}")
        self.utilities = {}
        if self.results is not None and not self.results.error:
            if any(n.kind == UTILITY for n in net.nodes.values()) and any(n.kind == DECISION for n in net.nodes.values()):
                try:
                    self.utilities = A.expected_utilities(net)
                except Exception:       # noqa: BLE001
                    self.utilities = {}
        key = (net.struct_rev, net.param_rev, net.evid_rev)
        if self._bands_key != key:
            self.bands = None
        if self.show_bands:
            self._redraws = None
            self._band_timer.start(0)
        self.resultsChanged.emit()

    # ---- background calculation
    def _cancel_job(self):
        self._job_timer.stop()
        j = self.job
        if j is not None:
            self.job = None
            j.stop()
            for sig in (j.progress, j.partial, j.done):
                try:
                    sig.disconnect()
                except (RuntimeError, TypeError):
                    pass
            self._old_jobs.append(j)        # kept until its thread has ended
        self._old_jobs = [x for x in self._old_jobs if x.isRunning()]
        if self.calc_info is not None:
            self.calc_info = None
            self.calcChanged.emit()

    def _start_job(self, state=None):
        from .calcjob import CalcJob
        net = self.net
        pr = self.precise or {}
        j = CalcJob(net, int(net.settings.get("samples", 20000)), tolerance=pr.get("tolerance"),
                    max_samples=pr.get("max_samples"), scope=net.settings.get("scope", "all"),
                    state=state if state is not None else self.saved_run, parent=self)
        self.job = j
        j.progress.connect(self._job_progress)
        j.partial.connect(self._job_partial)
        j.done.connect(self._job_done)
        self.calc_info = {"phase": "Preparing", "count": 0, "goal": j.samples, "error": None, "seconds": 0.0}
        self.calcChanged.emit()
        j.start()

    def _job_progress(self, info):
        if self.sender() is not self.job:
            return
        self.calc_info = info
        self.calcChanged.emit()

    def _job_partial(self, res):
        if self.sender() is not self.job:
            return
        self._take(res)
        self.stale = False
        self.resultsChanged.emit()

    def _job_done(self, res, msg):
        j = self.sender()
        if j is not self.job:
            return
        self.job = None
        self._old_jobs.append(j)
        self.calc_info = None
        if res is not None:
            self._take(res)
            self.stale = False
            if not j.finished_goal and j.run_obj is not None and not j.run_obj.broken:
                self.saved_run = j.run_obj.get_state()      # stopped early: can be continued
                if not self.precise:
                    self.precise = {"tolerance": None, "max_samples": j.samples}
            else:
                self.saved_run = None
            if j.finished_goal:
                self.precise = None
            if res.weak:
                self.message.emit(res.weak)
        elif msg:
            self.results = None
            self.message.emit(msg)
        self.calcChanged.emit()
        self.resultsChanged.emit()

    def calculating(self) -> bool:
        return self.job is not None or self._job_timer.isActive()

    def pause_job(self, on: bool):
        if self.job is not None:
            self.job.pause(on)
            self.calcChanged.emit()

    def stop_job(self):
        """End the run after the batch in hand and keep the answers reached so far."""
        j = self.job
        if j is None:
            return
        j.finish()
        j.pause(False)
        self.calc_info = dict(self.calc_info or {}, phase="Stopping")
        self.calcChanged.emit()

    def run_precise(self, tolerance: float, max_samples: int):
        """Keep sampling in the background until every target answer (every answer when no target
        is marked) is known to within `tolerance` of itself, or `max_samples` are drawn."""
        self._cancel_job()
        self.precise = {"tolerance": float(tolerance), "max_samples": int(max_samples)}
        self.calc_info = {"phase": "Waiting", "count": 0, "goal": 1, "error": None, "seconds": 0.0}
        self.calcChanged.emit()
        self._start_job()

    def wait_for_results(self, timeout: float = 600.0) -> bool:
        """Block until the background calculation has ended (tests and exports use this)."""
        from PySide6.QtCore import QCoreApplication
        t0 = time.time()
        while self.calculating() and time.time() - t0 < timeout:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return not self.calculating()

    def shutdown(self):
        """Stop background work before the window closes."""
        self._cancel_job()
        self._band_timer.stop()
        if self._band_job is not None:
            j, self._band_job = self._band_job, None
            j.end()
        self._verify_timer.stop()
        for j in self._old_jobs:
            j.wait(20000)
        self._old_jobs = []

    def marginal(self, nid: str):
        if self.results is None:
            return None
        return self.results.marginals.get(nid)

    def se(self, nid: str):
        """Standard errors of a sampled answer (one per state), or None for an exact answer."""
        r = self.results
        if r is None:
            return None
        e = getattr(r, "se", None)
        e = e.get(nid) if e else None
        m = r.marginals.get(nid)
        if e is None or m is None or len(e) != len(m):
            return None
        return e

    def baseline(self, nid: str):
        """Probabilities before any finding (interventions kept), or None when there is no evidence."""
        net = self.net
        obs = {k: v for k, v in net.evidence.items() if v.get("kind") != "do"}
        if not obs or self.heavy():
            return None
        key = (net.struct_rev, net.param_rev, tuple(sorted((k, json.dumps(v, sort_keys=True))
                                                           for k, v in net.evidence.items() if v.get("kind") == "do")))
        if self._baseline_key != key:
            try:
                do = {k: v for k, v in net.evidence.items() if v.get("kind") == "do"}
                r = net.engine().infer(do)
                self._baseline = self._blanked(r, G.standing(net, do)).marginals if not r.error else {}
            except Exception:       # noqa: BLE001
                self._baseline = {}
            self._baseline_key = key
        return self._baseline.get(nid)

    def at_work(self, parent: str, child: str) -> tuple:
        """Which number of an arrow counts with the findings as they are (core/rules.py: at_work), kept until something changes."""
        net = self.net
        r = None if self.stale else self.results
        key = (net.struct_rev, net.param_rev, id(r), json.dumps(net.evidence, sort_keys=True, default=str))
        if getattr(self, "_work_key", None) != key:
            self._work_key, self._work = key, {}
            self._known = rules.known_states(net, marginal=r.marginals.get if r is not None else None)
        if (parent, child) not in self._work:
            self._work[(parent, child)] = rules.at_work(net, parent, child, self._known)
        return self._work[(parent, child)]

    def influences(self) -> dict:
        net = self.net
        key = (net.struct_rev, net.param_rev, net.settings.get("influence_measure", "euclidean"))
        if self._infl_key != key:
            try:
                self._infl = A.all_influences(net, net.settings.get("influence_measure", "euclidean"),
                                              net.settings.get("influence_agg", "average"))
            except Exception:       # noqa: BLE001
                self._infl = {}
            self._infl_key = key
        return self._infl

    def target_shares(self) -> dict | None:
        """For coloring nodes by what they tell about the target: node id -> share of the target's present
        uncertainty that knowing the node would remove on average. '@target' holds the target's id.
        None when no chance node is marked as target."""
        if not self._tshare_ready:          # worked out once per change, not once per node drawn
            self._tshare_ready = True
            self._tshare = None
            net = self.net
            if self.heavy():
                return None
            target = next((n.id for n in net.nodes.values() if n.target and n.kind == CHANCE), None)
            if target is not None:
                try:
                    rows = A.value_of_information(net, target)
                    self._tshare = {r["node"]: r["share"] for r in rows}
                    self._tshare["@target"] = target
                except Exception:       # noqa: BLE001
                    self._tshare = None
        return self._tshare

    def _drop_target_shares(self, *_a):
        self._tshare_ready = False

    def set_show_bands(self, on: bool):
        self.show_bands = on
        self.net.settings["show_bands"] = on
        if on:
            self._bands_key = None
            self._band_timer.start(0)
        else:
            self.bands = None
            self.resultsChanged.emit()

    def rest_bands(self, on: bool):
        """Behind the Playground nobody sees the error bars, and a redraw of a large network takes long. They wait."""
        self._bands_rest = on
        if on and self._band_job is not None:
            self._band_job.stop()
        if not on and self.show_bands:
            self._band_timer.start(0)

    def _band_slice(self):
        """Work on the error bars for a moment, then let the window breathe."""
        if self._bands_rest:
            return
        net = self.net
        key = (net.struct_rev, net.param_rev, net.evid_rev)
        if not self.show_bands or self.results is None or self.results.error or self.heavy() \
                or (self._bands_key == key and self.bands is not None):
            self._redraws = None
            return
        if self.results.method != "exact":
            self._start_bands(key)
            return
        try:
            job = self._redraws
            if job is None or job.key != key:
                job = self._redraws = A.Redraws(net)
                job.key, job.seconds = key, 0.0
                job.runs = min(int(net.settings.get("band_runs", 150)), 150)
            t0 = time.monotonic()
            while job.unc and job.done < job.runs and not (job.done >= 12 and job.seconds + time.monotonic() - t0 > 1.5):
                job.step()
                if time.monotonic() - t0 > 0.02:
                    break
            else:
                self._redraws, self._bands_key = None, key
                self.bands = job.result() if job.unc else None
                if job.unc:
                    self.resultsChanged.emit()
                return
            job.seconds += time.monotonic() - t0
            self._band_timer.start(1)
        except Exception as e:      # noqa: BLE001
            self._redraws = self.bands = None
            self.message.emit(f"Error bars could not be computed: {e}")

    def _start_bands(self, key):
        """Work on the error bars beside the window. A run for what the network was before ends by itself, and then this one starts."""
        j = self._band_job
        if j is not None:
            if j.net is not self.net or j.key != key:
                j.stop()
            return
        from .calcjob import BandJob
        j = self._band_job = BandJob(self.net, min(int(self.net.settings.get("band_runs", 150)), 30), 5.0)
        j.done.connect(self._bands_done)
        j.finished.connect(self._band_job_over)
        j.begin()

    def _bands_done(self, bands, words):
        j = self.sender()
        if j is None or j is not self._band_job or j.net is not self.net or j.over() or not self.show_bands:
            return
        self._bands_key, self.bands = j.key, bands
        if words:
            self.message.emit(words)
        if bands is not None:
            self.resultsChanged.emit()

    def _band_job_over(self):
        j = self.sender()
        if j is None or j is not self._band_job:
            return
        again = j.net is not self.net or j.over()   # something was changed meanwhile
        self._band_job = None
        j.end()
        j.deleteLater()
        if again:
            self._band_timer.start(0)

    def band(self, nid: str):
        if not self.bands:
            return None
        return self.bands.get(nid)

    # ------------------------------------------------------------ actions: structure
    def add_node(self, kind: str, x: float, y: float, submodel: str = "", name: str = "") -> Node:
        net = self.net
        base = {CHANCE: "Node", DECISION: "Decision", UTILITY: "Utility"}[kind]
        if not name:
            i = 1
            names = {n.name for n in net.nodes.values()}
            while f"{base} {i}" in names:
                i += 1
            name = f"{base} {i}"
        states = ("yes", "no") if kind == CHANCE else (("option_1", "option_2") if kind == DECISION else ())
        n = net.add_node(unique_id(name, net.nodes), name, kind, states, x=x, y=y, submodel=submodel)
        if kind == CHANCE:
            n.basis = G.NOT_KNOWN           # until someone types a number
        self.commit(f"Add {base.lower()}")
        return n

    def add_arc(self, parent: str, child: str, used: bool = True) -> Arc | None:
        try:
            a = self.net.link_between(parent, child)
            if a is not None and not a.maybe:
                return a
            a = self.net.add_arc(parent, child, used)
        except ModelError as e:
            self.message.emit(str(e))
            return None
        self.commit("Add arrow")
        return a

    def delete(self, node_ids=(), arcs=(), submodels=(), textboxes=()):
        net = self.net
        n = 0
        for key in arcs:
            if key in net.arcs:
                net.remove_arc(*key)
                n += 1
        for nid in node_ids:
            if nid in net.nodes:
                net.remove_node(nid)
                n += 1
        for sid in submodels:
            if sid in net.submodels:
                net.remove_submodel(sid, delete_contents=True)
                n += 1
        if textboxes:
            uids = set(textboxes)
            before = len(net.textboxes)
            net.textboxes = [t for t in net.textboxes if t.uid not in uids]
            n += before - len(net.textboxes)
        if n:
            self.commit("Delete")

    def rename_node(self, nid: str, name: str, new_id: str | None = None):
        net = self.net
        n = net.nodes[nid]
        name = name.strip()
        if not name:
            return nid
        auto = n.id == unique_id(n.name, set(net.nodes) - {n.id}) or n.id.startswith(("node_", "decision_", "utility_"))
        n.name = name
        target = new_id
        if target is None and auto:
            target = unique_id(name, set(net.nodes) - {nid})
        if target and target != nid:
            try:
                net.rename_node(nid, target)
                self.nodeRenamed.emit(nid, target)
                nid = target
            except ModelError as e:
                self.message.emit(str(e))
        self.commit("Rename")
        return nid

    def set_node_id(self, nid: str, new_id: str) -> str:
        new_id = new_id.strip()
        if not new_id or new_id == nid:
            return nid
        try:
            self.net.rename_node(nid, new_id)
        except ModelError as e:
            self.message.emit(str(e))
            return nid
        self.nodeRenamed.emit(nid, new_id)
        self.commit("Change identifier")
        return new_id

    def _settle_mode(self):
        """Medical or not: a new network goes by the last choice, a file that does not say by its types."""
        s = self.net.settings
        if "medical" not in s:
            s["medical"] = MD.looks_medical(self.net) if self.net.nodes else str(settings().value("medical", "0")) == "1"

    def load(self, net: Network, path: str | None = None):
        """Replace the open network (File > Open, New, examples). Clears the undo history."""
        self.net = net
        self.path = path
        self.dirty = False
        self.play = getattr(net, "page", None)
        self.play_kept()
        self._baseline = self._infl = self.bands = None
        self._baseline_key = self._infl_key = self._bands_key = None
        self.show_bands = bool(net.settings.get("show_bands", True))
        self._settle_mode()
        if not net.nodes:
            net.settings["roomy"] = True
        self._marks = G.marks(net)
        self._shares_settled()
        self._standing = None
        self._undo = [("Open", self._snapshot())]
        self._saved_at = 1 if path else -1
        self._redo = []
        self._last_commit = ("", 0.0)
        self.loaded.emit()
        self.titleChanged.emit()
        self.changed.emit("all", "load")
        if not self._use_kept():
            self.recompute()
        self.tell_notices()

    def _use_kept(self) -> bool:
        """A large network saved with its answers opens showing them, without recalculating."""
        kept = getattr(self.net, "kept", None)
        self.net.kept = None
        if not kept or not self.heavy() or not isinstance(kept, dict) or "results" not in kept:
            return False
        try:
            from ..core.engine import Result
            res = Result.from_dict(kept["results"])
            if set(res.marginals) - set(self.net.nodes):
                return False
            for k, v in res.marginals.items():
                if len(v) != self.net.nodes[k].n:
                    return False
        except Exception:       # noqa: BLE001
            return False
        self._cancel_job()
        self._take(res)
        self.stale = False
        self.precise = kept.get("precise")
        self.saved_run = kept.get("run")
        self.utilities = {}
        self.calcChanged.emit()
        self.resultsChanged.emit()
        return True

    def prepare_save(self):
        """Put the present answers (and an unfinished long run) on the network so that they are saved with it."""
        self.net.kept = None
        if self.heavy() and self.results is not None and not self.stale and not self.results.error \
                and not getattr(self.results, "partial", False) and not self.calculating():
            self.net.kept = {"results": self.results.to_dict(), "run": self.saved_run, "precise": self.precise}

    def continue_run(self):
        """Go on with a long run that was stopped (also one saved with the file)."""
        if not self.precise:
            return
        self._cancel_job()
        self._start_job(self.saved_run)

    def move_items(self, label="Move"):
        self.commit(label, "look", origin="canvas-move", merge=True)

    def group_into_submodel(self, node_ids, sub_ids=(), parent: str = "", name: str = "Section") -> Submodel:
        net = self.net
        members = [net.nodes[i] for i in node_ids if i in net.nodes]
        xs = [n.x for n in members] + [net.submodels[s].x for s in sub_ids if s in net.submodels]
        ys = [n.y for n in members] + [net.submodels[s].y for s in sub_ids if s in net.submodels]
        s = net.add_submodel(name, parent)
        if xs:
            s.x, s.y = sum(xs) / len(xs), sum(ys) / len(ys)
        for n in members:
            n.submodel = s.id
        for sid in sub_ids:
            if sid in net.submodels and sid != s.id:
                net.submodels[sid].parent = s.id
        self.commit("Group into section")
        return s

    def move_to_submodel(self, node_ids, target: str, sub_ids=()):
        net = self.net
        for i in node_ids:
            if i in net.nodes:
                net.nodes[i].submodel = target
        for sid in sub_ids:
            if sid in net.submodels and sid != target and target not in net.submodel_descendants(sid):
                net.submodels[sid].parent = target
        net.touch_structure()
        self.commit("Move to section")

    # ------------------------------------------------------------ actions: evidence
    def toggle_evidence(self, nid: str, state_index: int):
        net = self.net
        n = net.nodes[nid]
        ev = net.evidence.get(nid)
        name = n.states[state_index].name
        if ev and ev.get("kind") == "hard" and ev.get("state") == name:
            net.clear_evidence(nid)
        elif ev and ev.get("kind") == "do":
            net.intervene(nid, state_index) if ev.get("state") != name else net.clear_evidence(nid)
        else:
            net.observe(nid, state_index)
        self.commit("Set evidence", "evidence")
        if nid in self.net.evidence:
            self.found.emit(nid)

    def set_evidence(self, nid: str, kind: str | None, value=None):
        net = self.net
        try:
            if kind is None:
                net.clear_evidence(nid)
            elif kind == "hard":
                net.observe(nid, value)
            elif kind == "do":
                net.intervene(nid, value)
            elif kind == "soft":
                net.observe_soft(nid, value)
        except ModelError as e:
            self.message.emit(str(e))
            return
        self.commit("Set evidence", "evidence")
        if kind is not None:
            self.found.emit(nid)

    def set_value(self, nid: str, value: float | None) -> bool:
        """Enter an exact number (hemoglobin = 9.5), None to take it back."""
        try:
            if value is None:
                self.net.clear_evidence(nid)
            else:
                self.net.observe_value(nid, value)
        except ModelError as e:
            self.message.emit(str(e))
            return False
        self.commit("Set evidence", "evidence")
        if value is not None:
            self.found.emit(nid)
        return True

    def set_basis(self, nid: str, basis: str, note: str | None = None):
        """Say where a node's number stands: reported, worked out, a guess, or not known."""
        n = self.net.nodes[nid]
        if n.basis == basis and note in (None, n.basis_note):
            return
        n.basis = basis
        if note is not None:
            n.basis_note = note
        self.net.touch_params(n)
        self._marks = G.marks(self.net)
        self.commit("Say where the number stands", "params")

    def clear_all_evidence(self):
        if self.net.evidence:
            self.net.clear_evidence()
            self.commit("Clear all evidence", "evidence")

    # ------------------------------------------------------------ clipboard / library payloads
    def payload(self, node_ids, include_external_parents: bool = True) -> dict:
        net = self.net
        ids = [i for i in node_ids if i in net.nodes]
        idset = set(ids)
        arcs = [a.to_dict() for a in net.arcs.values() if a.child in idset and (a.parent in idset or include_external_parents)]
        blobs = {}
        holders = [net.nodes[i] for i in ids] + [net.arcs[(a["parent"], a["child"])] for a in arcs]
        for h in holders:
            for att in h.attachments:
                if att.blob and att.blob in net.blobs:
                    blobs[att.blob] = base64.b64encode(net.blobs[att.blob]).decode("ascii")
        outside = {p for i in ids for p in net.nodes[i].parents if p not in idset}
        return {"dwm_nodes": 1, "nodes": [net.nodes[i].to_dict() for i in ids], "arcs": arcs, "blobs": blobs,
                "states": {p: net.nodes[p].state_names for p in outside}}

    def paste(self, payload: dict, x: float | None = None, y: float | None = None, submodel: str = "") -> list[str]:
        """Insert nodes from a payload. Parents that are part of the payload come along; parents that
        already exist in this network are kept; any other parent is dropped from the table."""
        net = self.net
        nodes = [Node.from_dict(d) for d in payload.get("nodes", [])]
        if not nodes:
            return []
        for key, b64 in payload.get("blobs", {}).items():
            net.blobs.setdefault(key, base64.b64decode(b64))
        cx = sum(n.x for n in nodes) / len(nodes)
        cy = sum(n.y for n in nodes) / len(nodes)
        dx = (x - cx) if x is not None else 30.0
        dy = (y - cy) if y is not None else 30.0
        mapping = {}
        taken = set(net.nodes)
        for n in nodes:
            new = n.id if n.id not in taken else unique_id(n.id, taken)
            taken.add(new)
            mapping[n.id] = new
        new_ids = []
        for n in nodes:
            old_parents = list(n.parents)
            n.id = mapping[n.id]
            n.x += dx
            n.y += dy
            n.submodel = submodel
            n.parents = [mapping.get(p, p) for p in old_parents]
            for d in (n.noisy, n.effects):
                if d:
                    for k in ("strengths", "ci", "factors", "ref"):
                        if k in d:
                            d[k] = {mapping.get(p, p): v for p, v in d[k].items()}
            rules.rename_node(n.effects, mapping)
            n.graph_data = {mapping.get(p, p): v for p, v in n.graph_data.items()}
            if n.expression:
                n.expression = rename_names(n.expression, mapping)
            net.nodes[n.id] = n
            new_ids.append(n.id)
        net._children = None
        for n in nodes:
            keep = []
            for p in list(n.parents):
                ok = p in net.nodes and p != n.id
                if ok and p not in mapping.values():
                    # an existing node of this network: only keep if its states fit the pasted table
                    axis = n.parents.index(p)
                    ok = n.kind == DECISION or n.table is None or n.table.shape[axis] == net.nodes[p].n
                    want = (payload.get("states") or {}).get(p)
                    if ok and want:
                        ok = net.fit_parent_states(n, p, want)
                if ok:
                    keep.append(p)
                else:
                    net._detach_parent(n, p)
            cards = net.parent_cards(n)
            shape = cards + ((n.n,) if n.kind == CHANCE else ())
            if n.kind != DECISION and (n.table is None or n.table.shape != shape):
                net._reset_table(n)
        net._children = None
        inv = {v: k for k, v in mapping.items()}
        arc_info = {(a["parent"], a["child"]): a for a in payload.get("arcs", [])}
        for n in nodes:
            for p in n.parents:
                a = Arc(p, n.id, True)
                src = arc_info.get((inv.get(p, p), inv.get(n.id, n.id)))
                if src:
                    a._info_from_dict(src)
                    for k in ("width", "color", "style", "label"):
                        if k in src:
                            setattr(a, k, src[k])
                net.arcs[(p, n.id)] = a
        for (p, c), src in arc_info.items():           # reference-only arrows between pasted nodes
            if src.get("used", True):
                continue
            np_, nc = mapping.get(p, p), mapping.get(c)
            if nc and np_ in net.nodes and (np_, nc) not in net.arcs and net.link_between(np_, nc) is None:
                net.arcs[(np_, nc)] = Arc.from_dict({**src, "parent": np_, "child": nc})
        # a pasted family must not close a loop
        try:
            net.topological_order()
        except ModelError:
            for n in nodes:
                for p in list(n.parents):
                    if p not in mapping.values():
                        net._detach_parent(n, p)
                        net.arcs.pop((p, n.id), None)
        net.touch_structure()
        self.commit("Paste")
        return new_ids

    # ------------------------------------------------------------ files
    def title(self) -> str:
        name = os.path.basename(self.path) if self.path else (self.net.name or "Untitled")
        return name + (" •" if self.dirty or self.play_dirty else "")
