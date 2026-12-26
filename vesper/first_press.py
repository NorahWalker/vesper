"""Local zero-model predictor for the first click of a request.

Ported from Freefall `brain/first_press.py`: while the AI model streams its
reply, score pressable UI elements by word overlap with the user's request and
pre-compute their safety verdict so confirmed clicks need zero extra check wait.
"""

from __future__ import annotations

import re
from typing import Iterable

from . import safety
from .win.screen import Element
from .win.windows import fold

MAX_CANDIDATES = 24
PRESSABLE = frozenset({
    "button", "checkbox", "radio", "menuitem", "link", "tab",
    "listitem", "splitbutton", "treeitem", "dataitem",
})
_WORD = re.compile(r"\w+")
_STOP = frozenset({
    "a", "an", "the", "to", "of", "in", "on", "for", "and", "or", "my", "this", "that", "it", "is", "be",
    "click", "press", "tap", "bam", "nhan", "nhap", "chon", "vao", "vo", "nut", "cai", "nay", "kia", "di", "giup",
})


def words(text: str) -> set[str]:
    return {w for w in _WORD.findall(fold(text)) if w not in _STOP and len(w) > 1}


def candidates(elements: Iterable[Element]) -> list[Element]:
    out: list[Element] = []
    for el in elements:
        if el.kind in PRESSABLE and el.enabled and el.name:
            out.append(el)
            if len(out) == MAX_CANDIDATES:
                break
    return out


def guess(task: str, elements: Iterable[Element]) -> Element | None:
    """Return the unique pressable element with the highest word overlap, or None."""
    said = words(task)
    if not said:
        return None
    scored = sorted(
        ((len(said & words(el.name)), el.id, el) for el in candidates(elements)),
        key=lambda item: (item[0], -item[1]),
        reverse=True,
    )
    if not scored or scored[0][0] == 0:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][2]


def prefetch_risk(task: str, elements: Iterable[Element]) -> dict[int, str | None]:
    """Pre-compute safety.click_risk for the predicted first target."""
    el = guess(task, elements)
    if el is None:
        return {}
    return {el.id: safety.click_risk(el.name, task)}
