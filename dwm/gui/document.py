"""The open document: the network plus undo history, live results, and the actions the
interface performs on it. Every view listens to `changed` and `resultsChanged`."""
from __future__ import annotations

import base64
import json
import os
import shutil
import time
import zlib

from PySide6.QtCore import QObject, QSettings, QTimer, Signal

from ..core import analysis as A
from ..core.model import (CHANCE, DECISION, UTILITY, Arc, ModelError, Network, Node, Submodel, unique_id)

CLIP_MIME = "application/x-dwm-nodes"

HEAVY_NODES = 2500      # from this many nodes on, the network is calculated in the background


SETTINGS_KEY = "OpenSourceBayesianNetwork"
_OLD_SETTINGS_KEY = "DiagnosticWebModeler"      # the program's first name


def settings() -> QSettings:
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
    titleChanged = Signal()
    nodeRenamed = Signal(str, str)      # old id, new id (sent before `changed`)
    loaded = Signal()                   # a different network was opened in this window
    calcChanged = Signal()              # a background calculation started, moved on, paused or ended

    def __init__(self, net: Network | None = None, path: str | None = None):
        super().__init__()
        self.net = net or Network("Untitled")
        self.path = path
        self.dirty = False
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
        self.show_bands = bool(self.net.settings.get("show_bands", False))
        self._undo: list[tuple[str, bytes]] = []
        self._redo: list[tuple[str, bytes]] = []
        self._last_commit = ("", 0.0)
        self._saved_state = None
        self._band_timer = QTimer(self)
        self._band_timer.setSingleShot(True)
        self._band_timer.timeout.connect(self._run_bands)
        self._undo.append(("Open", self._snapshot()))
        self.job = None                 # background calculation in progress (large networks)
        self._old_jobs = []
        self.calc_info = None           # latest progress of the job
        self.stale = False              # the answers shown belong to an earlier state of the network
        self.precise = None             # {"tolerance", "max_samples"} while a run-until-precise was asked for
        self.saved_run = None           # state of an unfinished precise run, kept with the file
        self._job_timer = QTimer(self)
        self._job_timer.setSingleShot(True)
        self._job_timer.timeout.connect(self._start_job)
        self.recompute()

    # ------------------------------------------------------------ undo
    def _snapshot(self) -> bytes:
        return zlib.compress(json.dumps(self.net.to_dict(), ensure_ascii=False).encode("utf-8"), 3)

    def _restore(self, blob: bytes):
        d = json.loads(zlib.decompress(blob).decode("utf-8"))
        blobs = self.net.blobs
        self.net = Network.from_dict(d)
        self.net.blobs = blobs

    def commit(self, label: str, kind: str = "structure", origin=None, merge: bool = False):
        """Record the current state as an undo step and tell every view what changed."""
        now = time.time()
        snap = self._snapshot()
        if merge and self._last_commit[0] == label and now - self._last_commit[1] < 2.0 and len(self._undo) > 1:
            self._undo[-1] = (label, snap)
        else:
            self._undo.append((label, snap))
            if len(self._undo) > 300:
                self._undo.pop(0)
        self._last_commit = (label, now)
        self._redo.clear()
        self.dirty = True
        self.titleChanged.emit()
        self.changed.emit(kind, origin)
        if kind in ("structure", "params", "evidence", "all"):
            self.recompute()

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
        self._last_commit = ("", 0.0)
        self.dirty = True
        self.titleChanged.emit()
        self.changed.emit("all", None)
        self.recompute()

    def mark_saved(self):
        self.dirty = False
        self.titleChanged.emit()

    # ------------------------------------------------------------ results
    def heavy(self) -> bool:
        """A network this large is calculated in the background, and the extras that need many
        recalculations (bands, before-and-after marks, colouring by target) are left out."""
        return len(self.net.nodes) >= HEAVY_NODES

    def recompute(self, keep_precise: bool = False):
        net = self.net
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
            self.results = net.engine().infer()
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
            self._band_timer.start(250)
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
        self.results = res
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
            self.results = res
            self.stale = False
            if self.precise and not j.finished_goal and j.run_obj is not None:
                self.saved_run = j.run_obj.get_state()      # stopped early: can be continued
            else:
                self.saved_run = None
            if j.finished_goal:
                self.precise = None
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
        """Stop the run and keep the answers reached so far."""
        j = self.job
        if j is None:
            return
        run = j.run_obj
        self._cancel_job()
        j.wait(20000)
        if run is not None and run.sw > 0 and (run.net.struct_rev, run.net.param_rev, run.net.evid_rev) == j.key:
            from ..core.engine import Result
            res = Result()
            try:
                run.fill(res)
                res.method = "sampling"
                self.results = res
                self.stale = False
                self.saved_run = run.get_state()
            except Exception:       # noqa: BLE001
                pass
        self.calcChanged.emit()
        self.resultsChanged.emit()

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
        for j in self._old_jobs:
            j.wait(20000)
        self._old_jobs = []

    def marginal(self, nid: str):
        if self.results is None:
            return None
        return self.results.marginals.get(nid)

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
                r = net.engine().infer({k: v for k, v in net.evidence.items() if v.get("kind") == "do"})
                self._baseline = r.marginals if not r.error else {}
            except Exception:       # noqa: BLE001
                self._baseline = {}
            self._baseline_key = key
        return self._baseline.get(nid)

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
            self._run_bands()
        else:
            self.bands = None
            self.resultsChanged.emit()

    def _run_bands(self):
        net = self.net
        if not self.show_bands or self.results is None or self.results.error or self.heavy():
            return
        key = (net.struct_rev, net.param_rev, net.evid_rev)
        if self._bands_key == key and self.bands is not None:
            return
        try:
            runs = int(net.settings.get("band_runs", 150))
            if self.results.method != "exact":
                runs = min(runs, 30)
            self.bands = A.uncertainty(net, runs=runs, budget=1.5)     # a large network gets fewer redraws, not a frozen window
        except Exception as e:      # noqa: BLE001
            self.bands = None
            self.message.emit(f"Error bands could not be computed: {e}")
        self._bands_key = key
        self.resultsChanged.emit()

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
        self.commit(f"Add {base.lower()}")
        return n

    def add_arc(self, parent: str, child: str, used: bool = True) -> Arc | None:
        try:
            if (parent, child) in self.net.arcs:
                return self.net.arcs[(parent, child)]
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

    def load(self, net: Network, path: str | None = None):
        """Replace the open network (File > Open, New, examples). Clears the undo history."""
        self.net = net
        self.path = path
        self.dirty = False
        self._baseline = self._infl = self.bands = None
        self._baseline_key = self._infl_key = self._bands_key = None
        self.show_bands = bool(net.settings.get("show_bands", False))
        self._undo = [("Open", self._snapshot())]
        self._redo = []
        self._last_commit = ("", 0.0)
        self.loaded.emit()
        self.titleChanged.emit()
        self.changed.emit("all", None)
        if not self._use_kept():
            self.recompute()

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
        self.results = res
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
        return {"dwm_nodes": 1, "nodes": [net.nodes[i].to_dict() for i in ids], "arcs": arcs, "blobs": blobs}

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
            if n.expression:
                import re
                for old, new in mapping.items():
                    if old != new:
                        n.expression = re.sub(rf"\b{re.escape(old)}\b", new, n.expression)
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
            if nc and np_ in net.nodes and (np_, nc) not in net.arcs:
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
        return name + (" •" if self.dirty else "")
