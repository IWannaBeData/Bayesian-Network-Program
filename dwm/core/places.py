"""Where a file is now that is not where it was. Folders that belong together are often moved as a whole: "Downloads/Papers" and
"Downloads/Networks" become "Project/Papers" and "Project/Networks", and every link from the one into the other still names Downloads."""
from __future__ import annotations

import os
import re
import time

DEEP = 5                        # so many folders of the old place are compared at most
_moved: dict[str, str] = {}     # {folder that was moved: where it is now}, learned from the files that were found
_missed: dict[str, float] = {}  # {folder: when the folders around it were searched in vain}, so that a thousand links are not a thousand searches


def parts(path: str) -> list[str]:
    """The folders and the name in a path of any system, without the drive."""
    return [p for p in re.split(r"[\\/]+", path) if p and p not in (".", "..") and not p.endswith(":")]


def beside(path: str, near: str) -> list[str]:
    """Where `path` would be if it had been moved together with the file `near`: in the folder of that file, or next to it or
    to one of the folders above. Further up the folder it was in must have the same name as well."""
    names, out = parts(path), []
    folder = os.path.dirname(os.path.abspath(near)) if near else ""
    for up in range(DEEP + 1 if folder and names else 0):
        out += [os.path.join(folder, *names[-k:]) for k in range(min(DEEP, len(names)), 1 if up else 0, -1)]
        above = os.path.dirname(folder)
        if above == folder:
            break
        folder = above
    return out


def _next_to(path: str, same: int):
    """Where `path` would be if one of the folders it was in had been moved into, or renamed to, another one next to it. At least
    the last `same` names have to be what they were."""
    rest, folder = [os.path.basename(path)], os.path.dirname(path)
    while folder and os.path.dirname(folder) != folder and len(rest) <= DEEP + 1:
        try:
            with os.scandir(folder) as found:
                others = sorted(e.path for e in found if e.is_dir())
        except OSError:                         # that folder is gone as well
            others = []
        for tail in [rest] + [rest[1:]] * (len(rest) > same):
            yield from (os.path.join(d, *tail) for d in others)
        rest.insert(0, os.path.basename(folder))
        folder = os.path.dirname(folder)


def find(path: str, near: str = "", wide: bool = False, there=os.path.isfile) -> str:
    """Where a file is now, or "" when it is not found. `near`: a file that may have been moved along with it. `wide`: look into the
    folders next to its old ones as well. `there` = os.path.isdir for a folder."""
    if not path:
        return ""
    if os.path.isabs(path) and there(path):
        return path
    home = os.path.dirname(path)
    wide = wide and os.path.isabs(path) and time.monotonic() - _missed.get(home, -1e9) > 20
    known = [os.path.join(new, *parts(path[len(old):])) for old, new in _moved.items() if path.startswith(old) and path[len(old):][:1] in ("/", "\\")]
    for tries in (lambda: known, lambda: beside(path, near), lambda: _next_to(path, 1 if there is os.path.isdir else 2) if wide else []):
        got = next((p for p in tries() if there(p)), "")
        if got:
            _learn(path, got)
            return got
    if wide:
        _missed[home] = time.monotonic()
    return ""


def _learn(old: str, new: str):
    """What both paths end in was moved with them; the folders before that are what changed."""
    a, b = re.split(r"([\\/])", old), re.split(r"([\\/])", new)
    while len(a) > 2 and len(b) > 2 and a[-1] == b[-1]:
        a, b = a[:-2], b[:-2]
    a, b = "".join(a), "".join(b)
    if a and a != b and parts(a):
        _moved.pop(a, None)
        _moved[a] = b
