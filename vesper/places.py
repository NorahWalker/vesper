"""The user's projects and recent files by name, so "open project X" opens the file itself instead of hunting for it on screen."""

from __future__ import annotations

import json
import logging
import os
import re
import string
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz

from .config import DATA
from .win.windows import fold

log = logging.getLogger("vesper.places")

PROJECTS = {".prproj", ".aep", ".drp", ".blend", ".psd", ".ai", ".veg", ".flp", ".als", ".c4d", ".uproject", ".sln", ".code-workspace"}
FILES = PROJECTS | {".docx", ".doc", ".xlsx", ".xls", ".csv", ".pptx", ".ppt", ".pdf", ".txt", ".md", ".mp4", ".mov", ".mkv", ".mp3", ".wav",
                    ".png", ".jpg", ".jpeg", ".webp", ".srt"}
_SKIP = re.compile(r"auto-?save|media cache|previews?$|backup|node_modules|site-packages|__pycache__|^\.|^\$|^windows$|^program files|^programdata$|"
                   r"^appdata$|^steamlibrary$|^xboxgames$|^perflogs$|^recovery$|^system volume", re.I)
SCAN_S = 25.0


@dataclass(frozen=True)
class Place:
    name: str  # as the user would say it: no extension
    path: str
    when: float

    @property
    def project(self) -> bool:
        return Path(self.path).suffix.lower() in PROJECTS


# Letters that sound alike, or that speech recognition mixes up between Vietnamese and English.
_SOUNDS = [("ph", "f"), ("qu", "k"), ("ck", "k"), ("kh", "k"), ("gh", "g"), ("ngh", "ng"), ("tr", "ch"), ("gi", "z"), ("c", "k"), ("q", "k"),
           ("x", "s"), ("d", "z"), ("j", "z"), ("w", "v"), ("y", "i")]


def sound(text: str) -> str:
    """How a name sounds, roughly: equal for "Cut Scene" and "kat xin"-like spellings more often than its letters are."""
    t = re.sub(r"[^a-z0-9 ]+", " ", fold(text))
    for a, b in _SOUNDS:
        t = t.replace(a, b)
    return " ".join(re.sub(r"(.)\1+", r"\1", w) for w in t.split())


def likeness(said: str, name: str) -> float:
    """0-100: how likely the spoken words mean this name."""
    a, b = (" ".join(re.sub(r"[^a-z0-9 ]+", " ", fold(x)).split()) for x in (said, name))
    if not a or not b:
        return 0.0
    if a == b:
        return 100.0
    letters = max(fuzz.ratio(a, b), fuzz.ratio(a.replace(" ", ""), b.replace(" ", "")))
    whole = max(letters, fuzz.ratio(sound(a), sound(b)) - 2)
    if len(a) >= 5 and (f" {a} " in f" {b} "):  # said a part of a long name, word for word
        whole = max(whole, 88.0 + 8.0 * len(a) / len(b))
    elif len(a) >= 6 and len(a.split()) > 1:
        whole = max(whole, 0.92 * fuzz.token_set_ratio(a, b) if set(a.split()) & set(b.split()) else 0)
    return min(whole, 99.0)


def best(said: str, names: list[str], sure: float = 86.0, clear: float = 6.0) -> tuple[int | None, list[int]]:
    """(the one that is meant or None, those that come close, best first). Two that are nearly as good are never guessed between."""
    marks = sorted(((likeness(said, n), -i) for i, n in enumerate(names)), reverse=True)
    close = [-i for m, i in marks[:5] if m >= 62]
    if marks and marks[0][0] >= sure and (len(marks) < 2 or marks[0][0] - marks[1][0] >= clear or marks[0][0] == 100 > marks[1][0]):
        return -marks[0][1], close
    return None, close


class Places:
    def __init__(self) -> None:
        self.items: dict[str, Place] = {}  # by lower-case path
        self.done = threading.Event()
        self._recent_at = 0.0
        self._reading = threading.Lock()
        self._book = DATA / "places.json"  # what was known last time, so names work from the first second
        try:
            book = json.loads(self._book.read_text(encoding="utf-8"))
            self.items = {p.lower(): Place(Path(p).stem.strip(), p, float(when)) for p, when in book["files"]}
            self._recent_at = float(book["recent_at"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def start(self) -> None:
        threading.Thread(target=self._load, daemon=True, name="places").start()

    def _load(self) -> None:
        t = time.monotonic()
        try:
            self.recent()
            self._scan(t + SCAN_S)
        except Exception:  # noqa: BLE001 - only a convenience: Vesper works without it
            log.exception("looking for projects failed")
        self.done.set()
        try:
            self._book.write_text(json.dumps({"recent_at": self._recent_at, "files": [[p.path, p.when] for p in self.items.values()]}, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            log.warning("places are not kept: %s", e)
        log.info("%d projects and recent files known after %.1fs", len(self.items), time.monotonic() - t)

    def _add(self, path: str, when: float) -> None:
        p = Path(path)
        old = self.items.get(path.lower())
        self.items[path.lower()] = Place(p.stem.strip(), path, max(when, old.when if old else 0))

    def recent(self) -> None:
        """What Windows itself lists as recently opened. Only new entries are read, so it is quick enough for every look-up."""
        if not self._reading.acquire(blocking=False):
            return  # the first reading is still going on: nobody waits for it
        try:
            self._read_recent()
        finally:
            self._reading.release()

    def _read_recent(self) -> None:
        import pythoncom
        from win32com.client import Dispatch

        folder = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Recent"
        newest = self._recent_at
        links = []
        with os.scandir(folder) as it:
            for e in it:
                if e.name.lower().endswith(".lnk") and Path(e.name[:-4]).suffix.lower() in FILES and e.stat().st_mtime > self._recent_at:
                    links.append((e.path, e.stat().st_mtime))
        if not links:
            return
        pythoncom.CoInitialize()
        try:
            shell = Dispatch("WScript.Shell")
            for link, when in links:
                newest = max(newest, when)
                target = shell.CreateShortcut(link).TargetPath
                if target and os.path.exists(target):
                    self._add(target, when)
        finally:
            shell = None  # must be gone before the next line
            pythoncom.CoUninitialize()
        self._recent_at = newest

    def _scan(self, end: float) -> None:
        home = Path.home()
        roots = [home / n for n in ("Desktop", "Documents", "Videos", "Downloads", "Pictures", "OneDrive")]
        roots += [Path(f"{d}:/") for d in string.ascii_uppercase if d != "C" and os.path.exists(f"{d}:/")]
        level = [(str(r), 0) for r in roots if r.exists()]
        while level and time.monotonic() < end:  # breadth first: what matters is rarely deep down
            folder, depth = level.pop(0)
            try:
                with os.scandir(folder) as it:
                    for e in it:
                        if e.is_dir(follow_symlinks=False):
                            if depth < 6 and not _SKIP.search(e.name):
                                level.append((e.path, depth + 1))
                        elif os.path.splitext(e.name)[1].lower() in PROJECTS:
                            self._add(os.path.normpath(e.path), e.stat().st_mtime)
            except OSError:
                continue
            time.sleep(0.0005)  # stay out of the way of whatever else uses the disk

    def latest(self, limit: int, projects: bool = True, kind: str = "") -> list[Place]:
        """Newest first, one of each name."""
        out: dict[str, Place] = {}
        for p in sorted(self.items.values(), key=lambda p: -p.when):
            if (p.project or not projects) and (not kind or Path(p.path).suffix.lower() == kind) and os.path.exists(p.path):
                out.setdefault(fold(p.name), p)
            if len(out) >= limit:
                break
        return list(out.values())

    def find(self, said: str, projects: bool = False, kind: str = "") -> tuple[Place | None, list[Place]]:
        """(the file that is meant or None, close ones). Of several copies with the same name the latest one counts."""
        try:
            self.recent()
        except Exception as e:  # noqa: BLE001 - pywintypes.com_error among others
            log.warning("recent files: %s", e)
        by_name: dict[str, Place] = {}
        for p in list(self.items.values()):
            if projects and not p.project or kind and Path(p.path).suffix.lower() != kind:
                continue
            k = fold(p.name)
            if k not in by_name or p.when > by_name[k].when:
                by_name[k] = p
        all_ = list(by_name.values())
        hit, close = best(said, [p.name for p in all_])
        if hit is not None and not os.path.exists(all_[hit].path):  # moved or deleted since: perhaps another copy is there
            self.items.pop(all_[hit].path.lower(), None)
            return self.find(said, projects, kind)
        return (all_[hit] if hit is not None else None), [all_[i] for i in close]
