"""Carries out the mind's reply while it is still being written.

A line that begins with ">" is a step for the mouse and keyboard and is done the moment the line is complete.
Everything else is said aloud: at once when it comes before the steps, and after them only when they worked.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import acts
from .win.screen import View, changed, to_jpeg

log = logging.getLogger("vesper.live")
_LOOK = re.compile(r"look(?:\s+s([1-9]))?", re.I)
_ZOOM = re.compile(r"zoom\s+(\d+)[\s,]+(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:\s+s([1-9]))?", re.I)
_NOT_ME = re.compile(r"not for me\b.*", re.I)
_CONFIRM = re.compile(r"confirm\s+(.+)", re.I | re.S)
_UNEXPECTED_DIALOG = re.compile(r"\b(?:error|warning|alert|confirm|permission|save as|overwrite|exception|failed|lỗi|cảnh báo|xác nhận)\b", re.I)


def _front_window():
    try:
        from .win import windows
        return windows.foreground()
    except Exception:  # noqa: BLE001
        return None


@dataclass
class Again:
    """What the mind gets to see before it goes on."""

    report: str
    view: View | None
    pictures: list[bytes] = field(default_factory=list)
    zoomed: bool = False  # the picture is only a part of the screen; the view before it still counts


class Live:
    def __init__(self, actor: acts.Actor, said: str, view: View | None, say: Callable[[str], None],
                 on_act: Callable[[acts.Step | None], None] = lambda s: None, over: Callable[[], bool] = lambda: False,
                 refuse: Callable[[], str] = lambda: "", hold: Callable[[], bool] = lambda: False,
                 coord_space: str = "pixels") -> None:
        """`over`: the user stopped this. `refuse`: why no step may be done at all right now. `hold`: the user is still talking, so
        what comes may change the request; nothing is said or done until that is clear."""
        self.hold = hold
        self.coord_space = coord_space
        self._heard_out = False
        self.actor, self.said, self.view, self.over, self.refuse = actor, said, view, over, refuse
        self.say, self.on_act = say, on_act
        self.spoken = ""
        self.outcome = ""  # for the mind, with the next request
        self.declined = False
        self.ignored = False  # the mind says that nobody was talking to Vesper
        self.wants: tuple | None = None  # ("look", screen) or ("zoom", screen, x, y, w, h)
        self.q: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.run = self._new_run()
        self._line = ""  # the start of a line that may still turn out to be a step
        self._talking = False  # this line is speech
        self._before = None  # the screen before the last click
        self._tool = threading.Event()

    def _new_run(self) -> acts.Run:
        return acts.Run(self.actor, self.said, self.view, self.over, coord_space=self.coord_space)

    # -- the reply, as it comes ------------------------------------------
    @property
    def began(self) -> bool:
        """Something was said or done."""
        return bool(self.spoken.strip()) or self.worker is not None

    def _hear_out(self) -> None:
        """Before the very first word or step: let the user finish."""
        if self._heard_out:
            return
        self._heard_out, end, clear = True, time.perf_counter() + 2.5, 0
        while clear < 4 and not self.over() and time.perf_counter() < end:
            clear = 0 if self.hold() else clear + 1 if clear or end - time.perf_counter() < 2.49 else 4
            if clear < 4:
                time.sleep(0.02)

    def feed(self, piece: str) -> None:
        if self.ignored:
            return
        for part in re.findall(r"[^\n>]+|\n|>", piece):  # ">" never belongs in speech
            if part == ">" and self._talking:
                self._talking = False
            if part == "\n":
                if self._talking:
                    self._speak("\n")
                self._end_line()
            elif self._talking:
                self._speak(part)
            else:
                self._line += part
                start = self._line.lstrip()
                if start and start[0] not in ">`":
                    self._talking, self._line = True, ""
                    self._speak(start)

    def _end_line(self) -> None:
        line, self._line, self._talking = self._line.strip().strip("`").strip(), "", False
        if line.startswith(">"):
            self._step(line.lstrip("> ").rstrip())
        elif line and not re.fullmatch(r"\w{0,8}", line):  # not the fence of a code block
            self._speak(line + "\n")

    def _speak(self, text: str) -> None:
        if self.worker is None and not self._heard_out and self.hold():
            self._start()
        if self.worker:
            self.q.put(("say", text))
        else:
            self._heard_out = True
            self._say(text)

    def _start(self) -> None:
        self.worker = threading.Thread(target=self._work, daemon=True, name="steps")
        self.worker.start()

    def _say(self, text: str) -> None:
        self.spoken += text
        self.say(text)

    def _step(self, line: str) -> None:
        if not line or self.ignored:
            return
        if _NOT_ME.fullmatch(line) and not self.began:
            self.ignored = True
            return
        if self.worker is None:
            self._start()
        if m := _LOOK.fullmatch(line):
            item = ("want", ("look", int(m[1]) if m[1] else None))
        elif m := _ZOOM.fullmatch(line):
            item = ("want", ("zoom", int(m[5]) if m[5] else None, *map(int, m.groups()[:4])))
        elif m := _CONFIRM.fullmatch(line):
            item = ("confirm", m[1].strip().strip('"'))
        else:
            try:
                step = acts.parse(line)[0]
                if step.verb == "done":
                    return
                if step.element and self.view and step.verb in ("click", "press_el", "focus_el"):
                    try:
                        el = self.actor._element(self.view, step.element)
                        self.actor.show_target(*el.center)
                    except acts.BadStep:
                        pass
                item = ("step", step)
            except acts.BadStep as e:
                item = ("bad", str(e))
        self.q.put(item)

    # -- doing it --------------------------------------------------------
    def _work(self) -> None:
        from .win import windows

        windows.dpi_aware_thread()
        while True:
            kind, v = self.q.get()
            if kind == "end":
                return
            if kind == "pause":
                v.set()
                continue
            self._hear_out()
            if self.run.over or self.declined or self.wants or self.over():
                continue
            try:
                if kind == "say":
                    self._say(v)
                elif kind == "want":
                    self.wants = v
                elif kind == "bad":
                    self.run.report.problem = v
                elif why := self.refuse():
                    self.run.report.problem = why
                elif kind == "confirm":
                    self.declined = not self.actor.confirm(v)
                else:
                    self.on_act(v)
                    self._before = self.actor.eyes.thumb((480, 270)) if v.verb == "click" and v.button == "left" else None
                    before_win = _front_window() if v.verb in ("click", "press", "open", "focus") and not self.q.empty() else None
                    self.run.do(v)
                    self.declined = self.run.report.declined
                    if not self.run.over and before_win is not None and not self.q.empty() and v.verb not in ("open", "focus"):
                        after_win = _front_window()
                        if after_win and after_win.hwnd != before_win.hwnd and _UNEXPECTED_DIALOG.search(after_win.title or ""):
                            self.run.report.problem = f"unexpected dialog appeared after {v.line!r}: {after_win.title!r}"
            except Exception as e:  # noqa: BLE001 - the mind must hear about it
                log.exception("a step broke")
                self.run.report.problem = f"{type(e).__name__}: {e}"

    def tool_called(self) -> None:
        """The mind has stopped writing to use a tool, so the line it was on is complete."""
        self._end_line()
        self._tool.set()

    def pause(self) -> str:
        """Before a tool that looks at the screen: wait for the steps so far. Returns what went wrong with them."""
        self._tool.wait(0.5)  # its call can overtake the last words
        self._tool.clear()
        if not self.worker:
            return ""
        ev = threading.Event()
        self.q.put(("pause", ev))
        ev.wait(60)
        problem = self.run.report.problem or ("the user said no. Do not do it another way." if self.declined else "")
        if problem:  # told now; what comes next starts afresh, but not with places from an old picture
            self.run.end()
            self.run, self.declined = self._new_run(), False
            self.run.moved_on = True
        return problem

    def drop(self) -> None:
        """The reply ended in an error: nothing of it that is still waiting is done or said, and nothing stays held."""
        self.run.report.problem = self.run.report.problem or "the reply broke off"
        if self.worker:
            self.q.put(("end", None))
            self.worker.join()
        self.run.end()

    def finish(self, complete: bool = True) -> Again | None:
        """The reply is over: wait for its steps. Returns what the mind must see before the job is done, if anything.
        `complete`: False when it was cut off; half a step, such as "click #1" of "click #12", must not be done."""
        if complete:
            self._end_line()
        if not self.worker:
            return None
        self.q.put(("end", None))
        self.worker.join()
        self.run.end()
        rep, eyes = self.run.report, self.actor.eyes
        n = len(rep.done)
        self.outcome = "the user said no to it, so it was left" if self.declined else \
            f"{n} steps done, then: {rep.problem}" if rep.problem else f"all {n} steps were done" if n else ""
        if self.over() or rep.stopped or self.declined:
            return None
        if rep.problem or self.wants:
            if n:
                eyes.settle(lambda: None, 1.0)
            what, screen, *box = self.wants or ("look", None)
            lead = f"[{rep.text()}]" if n or rep.problem else "[the screen now]"
            if what == "zoom" and not rep.problem and self.view:
                view = eyes.look() if n else self.view
                try:
                    img = eyes.zoom(view.on(screen), *box)
                    return Again(f"{lead}\nregion {' '.join(map(str, box))}, enlarged to {img.width}x{img.height}. Steps still use the "
                                 "coordinates of the whole screen.", view, [to_jpeg(img, 80)], zoomed=not n)
                except ValueError as e:
                    return Again(f"[{e}]", view, [view.jpeg()])
            view = eyes.look()
            try:
                other = view.on(screen)
            except ValueError as e:
                lead, other = f"[{e}]", view
            return Again(lead, view, [view.jpeg()] + ([other.jpeg()] if other is not view else []))
        last = self.run.last
        if self._before and last and last.verb == "click" and self.run.hit not in ("field", "document"):
            eyes.settle(lambda: None, 0.5)
            if changed(self._before, eyes.thumb((480, 270))) < 0.0001:
                self.outcome += ", but the last click changed nothing"
                view = eyes.look()
                return Again(f"[All steps were done, but nothing on the screen changed after: {last.line}. If that is as it should be, write "
                             "nothing. If the click missed or a dialog/overlay blocked it, diagnose the cause from the screen and try a different way.]",
                             view, [view.jpeg()])
        return None
