"""The native .dwm file: a zip with one readable JSON file and the embedded figures.

    model.json      the whole network (nodes, tables, arcs, sources, notes, scenarios ...)
    playground.json the page of the Playground, when there is one: names and what leads to what, without any number
    blobs/<sha1>    embedded files, referenced from attachments by their sha1
    README.txt      what the file is

Nothing here is proprietary: unzip it and read model.json with any tool."""
from __future__ import annotations

import io
import json
import os
import re
import zipfile

from ..core.logic import Logic
from ..core.model import FORMAT_VERSION, Network

README = """This is a network saved by OSBayN (Open Source Bayesian Network).

It is an ordinary zip archive:
  model.json   the whole Bayesian network as readable JSON: nodes, states, probability tables,
               arcs, sources, notes, custom fields and scenarios
  blobs/       embedded figures and files; attachments refer to them by name (their SHA-1)
  playground.json (when it was used) the page of the Playground: the names of the nodes, where they
               stand, what leads to what ("from" and "to" count the names from 0) and the confounders
  results.json (large networks only) the answers as they were when the file was saved, so the
               file opens without recalculating; it can be deleted without losing anything

Tables are stored with one axis per parent (in the order of "parents") and the node's own
states last.
"""


def dumps(net: Network) -> str:
    from .. import __version__
    d = net.to_dict()
    return json.dumps({"format": d.pop("format", "dwm"), "version": d.pop("version", 1), "saved_by": __version__, **d},
                      ensure_ascii=False, indent=1)


def _newer(d: dict) -> str:
    """The version of the program that wrote the file when that is a later one than this, else ""."""
    from .. import __version__

    def parts(v):
        return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])
    by = str(d.get("saved_by") or "")
    if by and parts(by)[:2] > parts(__version__)[:2]:
        return by
    v = d.get("version")
    return "a later version" if isinstance(v, int) and v > FORMAT_VERSION else ""


def save(net: Network, path: str):
    tmp = path + ".tmp"
    used = net.used_blobs()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("model.json", dumps(net))
        z.writestr("README.txt", README)
        if getattr(net, "kept", None):
            z.writestr("results.json", json.dumps(net.kept))
        page = getattr(net, "page", None)
        if page is not None and len(page):
            z.writestr("playground.json", json.dumps(page.to_dict(), ensure_ascii=False))
        for key in sorted(used):
            data = net.blobs.get(key)
            if data is not None:
                z.writestr("blobs/" + key, data, compress_type=zipfile.ZIP_STORED)
    _replace(tmp, path)


def _replace(tmp: str, path: str):
    """Swap the finished file into place. On Windows another program (a sync client, a virus scanner)
    can hold the old file for a moment, so try a few times before giving up; the old file is never
    left half-written."""
    import time
    last = None
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.15 * (attempt + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise OSError(f"Windows would not let the file be replaced (another program is using it): {last}")


def _tell_blanks(net: Network, d: dict):
    """Before 1.4 a node without numbers was saved as an even table. Say of those that nobody gave them numbers."""
    by = tuple(int(x) for x in re.findall(r"\d+", str(d.get("saved_by") or ""))[:2])
    if by < (1, 4):
        from ..core.gaps import flag_blank
        k = flag_blank(net)
        if k:
            net.notices.append(f"{k:,} node{'s have' if k != 1 else ' has'} no numbers yet and {'are' if k != 1 else 'is'} now shown as "
                               "not known instead of 50/50. Where an even chance is right, select the node and say so.")


def load(path: str) -> Network:
    if not zipfile.is_zipfile(path):
        return load_json(path)
    with zipfile.ZipFile(path) as z:
        d = json.loads(z.read("model.json").decode("utf-8"))
        net = Network.from_dict(d)
        net.newer = _newer(d)
        _tell_blanks(net, d)
        names = z.namelist()
        for name in names:
            if name.startswith("blobs/") and len(name) > 6:
                net.blobs[name[6:]] = z.read(name)
        if "results.json" in names:
            try:
                net.kept = json.loads(z.read("results.json").decode("utf-8"))
            except (ValueError, OSError):
                net.kept = None
        if "playground.json" in names:
            try:
                net.page = Logic.from_dict(json.loads(z.read("playground.json").decode("utf-8")))
            except Exception:       # noqa: BLE001  (the network itself must open whatever became of the page)
                net.notices.append("The page of the Playground in this file could not be read.")
    return net


def save_json(net: Network, path: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(dumps(net))


def load_json(path: str) -> Network:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    net = Network.from_dict(d)
    net.newer = _newer(d)
    _tell_blanks(net, d)
    return net


def to_bytes(net: Network) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("model.json", dumps(net))
        for key in sorted(net.used_blobs()):
            if key in net.blobs:
                z.writestr("blobs/" + key, net.blobs[key])
    return buf.getvalue()
