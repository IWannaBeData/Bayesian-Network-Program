"""Calculation in the background for large networks.

A network with thousands of nodes can take seconds to minutes to answer. Doing that on the
window's own thread would freeze it after every click, so the work runs here and the window
shows a progress bar. The job reads the network but never changes it; when the network is
edited while the job runs, the job notices (the revision numbers move), stops, and a new one
is started.
"""
from __future__ import annotations

import atexit
import time

import numpy as np
from PySide6.QtCore import QThread, Signal

from ..core import analysis as A
from ..core.engine import Engine, Result
from ..core.gaps import assumed
from ..core.model import UTILITY, ModelError
from ..core.sampling import InconsistentEvidence


class CalcJob(QThread):
    progress = Signal(object)       # {"count", "goal", "error", "seconds", "phase"}
    partial = Signal(object)        # Result so far
    done = Signal(object, str)      # Result (or None), message

    def __init__(self, net, samples: int, tolerance: float | None = None, max_samples: int | None = None,
                 scope: str = "all", state: dict | None = None, parent=None):
        super().__init__(parent)
        self.net = net
        self.key = (net.struct_rev, net.param_rev, net.evid_rev)
        self.samples = int(samples)
        self.tolerance = tolerance
        self.max_samples = max_samples
        self.scope = scope
        self.state = state
        self._stop = False          # give up at once; the result is not wanted
        self._finish = False        # end after the batch in hand and keep the answers so far
        self._paused = False
        self.run_obj = None
        self.result = None
        self.finished_goal = False

    # ---- control (called from the window's thread)
    def stop(self):
        self._stop = True

    def finish(self):
        self._finish = True

    def pause(self, on: bool):
        self._paused = bool(on)

    @property
    def paused(self):
        return self._paused

    def _outdated(self):
        n = self.net
        return self.key is None or self.key != (n.struct_rev, n.param_rev, n.evid_rev)

    def _should_stop(self):
        while self._paused and not (self._stop or self._finish) and not self._outdated():
            time.sleep(0.05)
        return self._stop or self._finish or self._outdated()

    def _abandon(self):
        return self._stop or self._outdated()

    # ---- the work
    def run(self):
        try:
            res = self._work()
        except InconsistentEvidence as e:
            res = Result()
            res.error = str(e)
            for n in list(self.net.nodes.values()):
                if n.kind != UTILITY:
                    res.marginals[n.id] = np.full(n.n, np.nan)
        except ModelError as e:
            if not (self._stop or self._outdated()):
                self.done.emit(None, str(e))
            else:
                self.done.emit(None, "")
            return
        except Exception as e:      # noqa: BLE001 - the network changed under the job, or a definition is broken
            if not (self._stop or self._outdated()):
                self.done.emit(None, f"Could not calculate: {e}")
            else:
                self.done.emit(None, "")
            return
        if self.key is None or self._outdated() or self._stop:
            self.done.emit(None, "")
            return
        self.result = res
        self.done.emit(res, "")

    def _work(self):
        net = self.net
        eng = Engine(net)                 # its own engine: nothing is shared with the window's
        eng.sample_count = self.samples
        ev = dict(net.evidence)
        tg = {n.id for n in list(net.nodes.values()) if n.target}
        only = self.scope == "targets" and bool(tg)
        self.progress.emit({"phase": "Preparing", "count": 0, "goal": self.samples, "error": None, "seconds": 0.0})
        res = Result()
        ids = None
        sub = None
        if only:
            ids = eng.relevant(tg, ev)
            if len(ids) >= len(net.nodes):
                ids = None
            else:
                res.scope = "targets"
        if ids is None:
            comp = eng.compiled()
            if comp is not None:
                self.finished_goal = True
                return eng.infer(ev, scope="all")
        if tg:
            sub = eng.compiled_for(tg | {i for i in ev if i in net.nodes})
            if sub is not None and ids is not None:
                self.finished_goal = True
                return eng.infer(ev, scope="targets")
        if self._should_stop():
            return res
        seed = [12345, int(self.state.get("count", 0))] if self.state else 12345     # a continued run must not repeat its draws
        run = eng.sampling_run(ev, None, ids, rng=np.random.default_rng(seed), targets=tg or None)
        if self.state:
            try:
                run.set_state(self.state)
            except Exception:       # noqa: BLE001 - a saved run that no longer fits this network
                pass
        self.run_obj = run
        run.stop_check = self._abandon
        t0 = time.perf_counter()
        last_partial = [t0]
        cap = max(self.samples, self.max_samples or self.samples)

        def report(r):
            now = time.perf_counter()
            err = r.worst_relative_error(tg or None) if (self.tolerance and r.sw > 0) else None
            goal = self.samples if r.count < self.samples or r.count == self.samples and not self.tolerance else max(cap, r.count)
            self.progress.emit({"phase": "Sampling", "count": r.count, "goal": goal, "error": err,
                                "seconds": now - t0})
            if now - last_partial[0] > 2.0 and r.sw > 0 and r.count < goal:
                last_partial[0] = now
                p = Result()
                try:
                    r.fill(p)
                    p.method = "sampling"
                    p.scope = res.scope
                    p.partial = True
                    self.partial.emit(p)
                except Exception:       # noqa: BLE001
                    pass

        run.run(self.samples, tolerance=self.tolerance, targets=tg or None, max_samples=self.max_samples,
                progress=report, stop=self._should_stop)
        if self._outdated() or run.broken or self._stop:
            self.key = None
            return res
        self.finished_goal = run.count >= self.samples and (
            not self.tolerance or run.count >= cap or run.worst_relative_error(tg or None) <= self.tolerance)
        run.fill(res)
        res.method = "sampling"
        if sub is not None:
            r2 = Result()
            with_absent = {**ev, **assumed(net, ev)}
            if not eng._exact(sub, with_absent, eng.with_values(with_absent), r2):
                return res
            res.marginals.update(r2.marginals)
            for i in r2.marginals:
                res.se.pop(i, None)
            res.exact_ids = set(r2.marginals)
            res.log_pe = r2.log_pe
            res._comp, res._psi = r2._comp, r2._psi
            res.treewidth, res.total_table = r2.treewidth, r2.total_table
            res.method = "mixed"
        return res


class BandJob(QThread):
    """The error bars of a network whose answers are estimates. One redraw of its numbers takes about a second there, and
    a window that did that itself would stand still a dozen times after every click."""
    done = Signal(object, str)      # the error bars (or None), message

    LEAST = 12                      # so many redraws there are at least, however long they take
    RUNNING = set()                 # a thread must not be thrown away before it has ended, whatever becomes of its window

    def __init__(self, net, runs: int, seconds: float):
        super().__init__()
        self.net, self.runs, self.seconds = net, runs, seconds
        self.key = (net.struct_rev, net.param_rev, net.evid_rev)
        self.samples = net.engine().sample_count
        self._stop = False

    def begin(self):
        self.RUNNING.add(self)
        self.start(QThread.Priority.LowPriority)

    def stop(self):
        self._stop = True

    def end(self):
        """It has ended, or is made to: from now on it may be thrown away."""
        self._stop = True
        self.wait(20000)
        self.RUNNING.discard(self)

    def over(self) -> bool:
        """Nobody wants these any more."""
        n = self.net
        return self._stop or self.key != (n.struct_rev, n.param_rev, n.evid_rev)

    def run(self):
        out, words = None, ""
        try:
            eng = Engine(self.net)              # its own engine: nothing is shared with the window's
            eng.sample_count = self.samples
            work, t0 = A.Redraws(self.net, engine=eng), time.monotonic()
            while work.unc and work.done < self.runs and (work.done < self.LEAST or time.monotonic() - t0 < self.seconds):
                if self.over():
                    return
                work.step()
            out = work.result() if work.unc else None
        except Exception as e:      # noqa: BLE001 - the network changed under the job, or a definition is broken
            words = f"Error bars could not be computed: {e}"
        if not self.over():
            self.done.emit(out, words)


@atexit.register
def _end():
    for j in list(BandJob.RUNNING):
        j.stop()
    for j in list(BandJob.RUNNING):
        j.end()
