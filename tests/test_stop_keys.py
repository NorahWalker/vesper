"""A stop at every moment of a key combination: it goes out whole or not at all, and nothing stays held. And Esc twice, seen from
inside the Windows input hook, which every key and click has to pass."""

import threading
import time
from types import SimpleNamespace as N

import pytest

from vesper.win import hook, inputs
from vesper.win.inputs import Hands, InputBlocked, Stopped

NAMES = {0x5B: "win", 0x12: "alt", 0xE8: "nothing", 0x11: "ctrl", 0x10: "shift", 0x0D: "enter", 0x57: "w", 0x53: "s", 0x41: "a"}
CLICKS = {0x0002: "+left", 0x0004: "-left", 0x0800: "wheel"}
POSTED = {0x0201: "+left", 0x0202: "-left"}
FAR = 65536  # as many pixels as SendInput has steps, so that a move says where it goes


class Lock:
    """The lock of the hands. Tells when a thread has to wait for it."""

    def __init__(self, waits) -> None:
        self.real, self.waits = threading.RLock(), waits

    def __enter__(self) -> None:
        if not self.real.acquire(blocking=False):
            self.waits()
            self.real.acquire()

    def __exit__(self, *exc) -> None:
        self.real.release()


class Keyboard:
    """Hands whose input lands in a list, and a stop from another thread at one chosen moment of their work.

    A moment is just before or just after something is sent, in a wait, or right after a check that let the work go on. With
    `slow`, the work goes on while the stop is still busy with the first thing that it lets go of.
    """

    def __init__(self, monkeypatch, coexist=False, at=None, slow=False, refuse=None) -> None:
        self.events, self.down, self.mouse = [], [], (5, 5)
        self.at, self.slow, self.refuse, self.moments, self.sends, self.returned = at, slow, refuse, 0, 0, False
        self.kind, self.sent, self.inside, self.through, self.late = "", 0, False, False, []
        self.settled, self.over, self.worker = threading.Event(), threading.Event(), threading.current_thread()
        self.stopper = threading.Thread(target=self._stop, daemon=True)
        self.h = Hands(lambda: coexist)
        self.h._lock = Lock(lambda: (self.over if threading.current_thread() is self.worker else self.settled).set())
        self.h.check = lambda: (Hands.check(self.h), self._moment("check"))[0]
        for name, value in dict(_send=self._send, cursor=lambda: self.mouse, virtual_screen=lambda: (0, 0, FAR, FAR),
                                time=N(sleep=lambda s: self._moment("wait"), monotonic=time.monotonic, perf_counter=time.perf_counter)).items():
            monkeypatch.setattr(inputs, name, value)
        for name, value in dict(PostMessageW=self._post, WindowFromPoint=lambda p: 7, ScreenToClient=lambda w, p: 1).items():
            monkeypatch.setattr(inputs.user32, name, value)

    def _stop(self) -> None:
        self.h.stop()
        self.inside, self.returned = True, True
        self.settled.set()

    def _moment(self, kind: str) -> None:
        if threading.current_thread() is not self.worker:
            return
        self.moments += 1
        if self.moments - 1 != self.at:
            return
        self.kind, self.sent = kind, len(self.events)
        self.stopper.start()
        if self.slow:
            assert self.settled.wait(5)  # it lets go of the first thing, waits for the work, or is done already
        else:
            while self.stopper.is_alive() and not (self.settled.is_set() and not self.inside):
                time.sleep(0)
        self.through = self.inside

    def _note(self, *names: str) -> None:
        self._moment("before")
        self.sends += 1
        if self.sends - 1 == self.refuse:
            raise InputBlocked("not here")
        for name in names:
            self.events.append(name)
            if name[0] != "-" and self.returned:
                self.late.append(name)
            if name[0] == "+":
                self.down.append(name[1:])
            elif name[0] == "-" and name[1:] in self.down:
                self.down = [d for d in self.down if d != name[1:]]
        if threading.current_thread() is self.stopper and not self.inside:
            self.inside = True
            if self.slow:
                self.settled.set()
                assert self.over.wait(5)  # until the work waits for this stop, or has ended
        self._moment("after")

    def _send(self, *items) -> None:
        if items[0].type == 0 and items[0].mi.dwFlags & 0x8000:
            self.mouse = (items[0].mi.dx, items[0].mi.dy)
            self._moment("after")
            return
        self._note(*(CLICKS[i.mi.dwFlags] if i.type == 0 else
                     ("-" if i.ki.dwFlags & 2 else "+") + (f"text {chr(i.ki.wScan)}" if i.ki.dwFlags & 4 else NAMES[i.ki.wVk]) for i in items))

    def _post(self, hwnd, msg, wparam, lparam) -> int:
        self._note(POSTED.get(msg) or (f"text {chr(wparam)}" if msg == 0x0102 else ("+" if msg == 0x0100 else "-") + NAMES[wparam]))
        return 1

    def do(self, work) -> "Keyboard":
        try:
            work(self.h)
        except Stopped:
            pass
        finally:
            self.over.set()
        if self.at is not None:
            self.stopper.join(5)
            assert not self.stopper.is_alive(), "the stop hangs"
        return self


def held(*steps):
    """Steps one after another, and at the end what is still held is let go of, as a batch does it."""
    def work(h) -> None:
        for s in steps:
            s(h)
        h.release_all()
    return work


CTRL_CLICK = ["+ctrl", "+left", "-left"]
# What to do, and what must go out in one piece. What is still down after the last piece is let go of, buttons first.
WORK = {
    "ctrl+w": (lambda h: h.press("ctrl+w"), [["+ctrl", "+w", "-w", "-ctrl"]]),
    "ctrl+shift+s": (lambda h: h.press("ctrl+shift+s"), [["+ctrl", "+shift", "+s", "-s", "-shift", "-ctrl"]]),
    "shift+enter, twice": (lambda h: h.press("shift+enter", 2), [["+shift", "+enter", "-enter", "-shift"]] * 2),
    "hold shift, a": (held(lambda h: h.hold_key("shift"), lambda h: h.press("a")), [["+shift"], ["+a", "-a"]]),
    "hold ctrl+shift, s": (held(lambda h: h.hold_key("ctrl+shift"), lambda h: h.press("s")), [["+ctrl", "+shift"], ["+s", "-s"]]),
    "hold win, a": (held(lambda h: h.hold_key("win"), lambda h: h.press("a")), [["+win"], ["+a", "-a"]]),
    "hold w, shift+a": (held(lambda h: h.hold_key("w"), lambda h: h.press("shift+a")), [["+w"], ["+shift", "+a", "-a", "-shift"]]),
    "typing": (lambda h: h.type("ă\n"), [["+text ă", "-text ă"], ["+enter", "-enter"]]),
    "tap": (lambda h: h.tap(30, 30), [["+left", "-left"]]),
    "click": (lambda h: h.click(30, 30), [["+left", "-left"]]),
    "ctrl+click": (lambda h: h.click(30, 30, mods="ctrl"), [CTRL_CLICK + ["-ctrl"]]),
    "ctrl+double click": (lambda h: h.click(30, 30, count=2, mods="ctrl"), [CTRL_CLICK + ["+left", "-left", "-ctrl"]]),
    "ctrl+a row of clicks": (lambda h: h.click(30, 30, count=4, mods="ctrl"), [CTRL_CLICK] + [["+left", "-left"]] * 3),
    "hold ctrl, click": (held(lambda h: h.hold_key("ctrl"), lambda h: h.click()), [["+ctrl"], ["+left", "-left"]]),
    "hold shift, hold the mouse": (held(lambda h: h.hold_key("shift"), lambda h: h.hold_mouse("left", 30, 30)), [["+shift"], ["+left"]]),
    "ctrl+drag": (lambda h: h.drag([(10, 10), (20, 20), (40, 40)], mods="ctrl"), [["+ctrl", "+left"]]),
    "hold ctrl, drag": (held(lambda h: h.hold_key("ctrl"), lambda h: h.drag([(10, 10), (20, 20)])), [["+ctrl"], ["+left"], ["-left"]]),
    "ctrl+scroll": (lambda h: h.scroll(3, mods="ctrl"), [["+ctrl", "wheel"], ["wheel"], ["wheel"]]),
    "ctrl+scroll there": (lambda h: h.scroll(3, 30, 30, mods="ctrl"), [["+ctrl", "wheel"], ["wheel"], ["wheel"]]),
    "hold ctrl, scroll": (held(lambda h: h.hold_key("ctrl"), lambda h: h.scroll(2)), [["+ctrl"], ["wheel"], ["wheel"]]),
    "behind: a key": (lambda h: h.bg_press(7, "a", 2), [["+a", "-a"]] * 2),
    "behind: typing": (lambda h: h.bg_type(7, "w\n"), [["text w"], ["+enter", "-enter"]]),
    "behind: double click": (lambda h: h.bg_click(7, 30, 30, count=2), [["+left", "-left"] * 2]),
    "behind: a row of clicks": (lambda h: h.bg_click(7, 30, 30, count=4), [["+left", "-left"]] * 4),
}


def let_go(pieces: list[list[str]]) -> list[str]:
    """These pieces, and then what they left down: buttons first, and keys from the last to the first. When
    nothing else was pressed, a key that does nothing goes before the ones that would be a shortcut of their own."""
    events, down = sum(pieces, []), []
    for e in events:
        down.append(e[1:]) if e[0] == "+" else down.remove(e[1:]) if e[0] == "-" else None
    keys = [d for d in reversed(down) if d != "left"]
    alone = set(keys) in ({"win"}, {"ctrl", "shift"}) and {e[1:] for e in events} == set(keys)
    return events + ["-left"] * ("left" in down) + ["+nothing", "-nothing"] * alone + ["-" + d for d in keys]


def needed(events: list[str]) -> list[str]:
    """Without the key that does nothing where another one was pressed before: there it changes nothing."""
    i = events.index("+nothing") if "+nothing" in events else None
    return events if i is None or {e[1:] for e in events[:i]} <= {"ctrl", "shift", "win"} else events[:i] + events[i + 2:]


@pytest.mark.parametrize("coexist", [False, True], ids=["alone", "beside the user"])
@pytest.mark.parametrize("name", WORK)
def test_a_stop_never_makes_another_combination(monkeypatch, name, coexist):
    work, pieces = WORK[name]
    whole = Keyboard(monkeypatch, coexist).do(work)
    assert needed(whole.events) == let_go(pieces) and whole.moments > 3
    wrong = []
    for slow in (False, True):
        for at in range(whole.moments):
            k = Keyboard(monkeypatch, coexist, at, slow).do(work)
            begun = next((n for n in range(len(pieces), -1, -1) if len(sum(pieces[:n], [])) <= k.sent), 0)
            if begun < len(pieces) and len(sum(pieces[:begun], [])) != k.sent:
                right = [begun + 1]  # in the middle of a piece, which then goes out whole
            elif k.through or k.kind == "wait":
                right = [begun]  # nothing new is begun
            else:
                right = [begun, begun + 1]  # it was just about to go out: either is fine
            clean = not (k.late or k.down or k.h._held_keys or k.h._held_buttons)
            home = not coexist or k.mouse in ((5, 5), whole.mouse)  # the user's own place, unless the mouse is held elsewhere
            if needed(k.events) not in [let_go(pieces[:n]) for n in right] or not clean or not home:
                wrong.append(f"stop {'inside' if slow else 'at'} moment {at} ({k.kind}, {k.sent} sent): {' '.join(k.events) or 'nothing'}; "
                             f"still down: {k.down}; after the stop: {k.late}; mouse at {k.mouse}")
            with pytest.raises(Stopped):
                k.h.check()
    assert not wrong, f"{len(wrong)} of {2 * whole.moments}:\n" + "\n".join(wrong[:12])


@pytest.mark.parametrize("name", ["ctrl+shift+s", "ctrl+click", "ctrl+double click", "ctrl+drag", "ctrl+scroll"])
def test_what_went_down_comes_up_when_windows_refuses_the_rest(monkeypatch, name):
    work, pieces = WORK[name]
    events = let_go(pieces)
    for i, refused in enumerate(events):
        k = Keyboard(monkeypatch, refuse=i)
        with pytest.raises(InputBlocked):
            k.do(work)
        assert k.down == ([refused[1:]] if refused[0] == "-" else []), f"{refused} was refused"
        k.h.release_all()  # the end of the batch tries again
        assert not k.down and not k.h._held_keys and not k.h._held_buttons


def test_holding_two_keys_of_which_one_is_refused_holds_neither(monkeypatch):
    k = Keyboard(monkeypatch, refuse=2)
    k.h.hold_key("w")
    with pytest.raises(InputBlocked):
        k.h.hold_key("ctrl+shift")
    assert k.events == ["+w", "+ctrl", "-ctrl"] and k.h._held_keys == [0x57]


@pytest.mark.parametrize("keys,alone", [("win", True), ("alt", True), ("ctrl+shift", True), ("ctrl", False), ("shift", False), ("shift+a", False)])
def test_what_is_let_go_of_is_no_shortcut_of_its_own(monkeypatch, keys, alone):
    """Win that comes up alone opens Start, Alt the menu bar, and Ctrl+Shift switches the input language."""
    k = Keyboard(monkeypatch)
    k.h.begin()
    k.h.hold_key(keys)
    k.h.stop()
    down = keys.split("+")
    assert k.events == [f"+{d}" for d in down] + ["+nothing", "-nothing"] * alone + [f"-{d}" for d in reversed(down)] and k.down == []


def test_a_key_that_was_down_before_does_not_count(monkeypatch):
    """W is held in a game, and then Win: nothing was pressed since."""
    k = Keyboard(monkeypatch)
    k.h.begin()
    k.h.hold_key("w")
    k.h.hold_key("win")
    k.h.stop()
    assert k.events == ["+w", "+win", "+nothing", "-nothing", "-win", "-w"]


@pytest.mark.parametrize("coexist", [False, True], ids=["alone", "beside the user"])
@pytest.mark.parametrize("work", [lambda h: h.drag([(10, 10), (500, 500)], duration=2, mods="ctrl"), lambda h: h.scroll(300, 30, 30, mods="ctrl"),
                                  lambda h: h.click(30, 30, count=40, mods="ctrl")], ids=["drag", "scroll", "a row of clicks"])
def test_a_stop_does_not_wait_for_long_work(monkeypatch, work, coexist):
    k = Keyboard(monkeypatch, coexist)
    monkeypatch.setattr(inputs, "time", time)
    worker = threading.Thread(target=lambda: k.do(work), daemon=True)
    worker.start()
    end = time.monotonic() + 5
    while len(k.events) < 2 and time.monotonic() < end:
        time.sleep(0.002)
    t = time.perf_counter()
    k.h.stop()
    took, down = time.perf_counter() - t, list(k.down)
    worker.join(5)
    assert took < 0.3 and not down and not k.down and not worker.is_alive()


# -- Esc twice -------------------------------------------------------------
@pytest.fixture
def monitor():
    """monitor(what Esc twice does) gives an InputMonitor without a hook in Windows, which is ended after the test."""
    made = []

    def make(on_double_esc) -> hook.InputMonitor:
        made.append(hook.InputMonitor(on_double_esc=on_double_esc))
        return made[-1]
    yield make
    for m in made:
        m.stop()


def esc_twice(mon, now: float) -> None:
    mon.handle("key_down", hook.VK_ESCAPE, tagged=False, now=now)
    mon.handle("key_down", hook.VK_ESCAPE, tagged=False, now=now + 0.2)


def soon(true) -> bool:
    end = time.monotonic() + 3
    while not true() and time.monotonic() < end:
        time.sleep(0.002)
    return true()


def test_the_hook_only_gives_the_signal(monitor):
    """However long a stop takes, and however often it is asked for: none of them is lost."""
    began, done, go = [], [], threading.Event()

    def stop() -> None:
        began.append(threading.current_thread())
        go.wait(3)
        done.append(1)
    mon = monitor(stop)
    esc_twice(mon, 1.0)
    assert not done and soon(lambda: began)
    esc_twice(mon, 2.0)  # while the first is still under way
    esc_twice(mon, 3.0)
    assert not done and len(began) == 1
    go.set()
    assert soon(lambda: len(done) == 3)
    assert began[0] is not threading.current_thread() and {(t.name, t.daemon) for t in began} == {("vesper-double-esc", True)}


def test_a_stop_that_breaks_does_not_break_the_next(monitor):
    asked = []

    def stop() -> None:
        asked.append(threading.current_thread())
        raise RuntimeError("broken")
    mon = monitor(stop)
    esc_twice(mon, 1.0)
    assert soon(lambda: asked)
    esc_twice(mon, 2.0)
    assert soon(lambda: len(asked) == 2) and asked[0] is asked[1]


def test_the_thread_for_esc_waits_from_the_start_until_the_end(monkeypatch, monitor):
    """The hook has nothing to start, and what was asked for before the end is still done."""
    monkeypatch.setattr(hook.InputMonitor, "_run", lambda self: self._ready.set())  # no real hook
    waiting = lambda: [t for t in threading.enumerate() if t.name == "vesper-double-esc"]
    before, asked = waiting(), []
    mon = monitor(lambda: (time.sleep(0.05), asked.append(1)))
    for n in (1, 2):  # it can be started again
        mon.start()
        assert len(waiting()) == len(before) + 1
        with monkeypatch.context() as m:
            m.setattr(hook.threading, "Thread", None)
            esc_twice(mon, n * 10.0)
        mon.stop()
        assert len(asked) == n and waiting() == before


def test_the_monitor_can_be_ended_by_what_esc_does(monitor):
    ended = []
    mon = monitor(lambda: (mon.stop(), ended.append(1)))
    t = time.perf_counter()
    esc_twice(mon, 1.0)
    assert soon(lambda: ended) and time.perf_counter() - t < 1


def test_esc_twice_during_a_click_does_not_hold_up_that_click(monkeypatch, monitor):
    """The click's own input has to pass through the hook, so the hook must not wait until the click is over."""
    k, passed = Keyboard(monkeypatch, coexist=True), []
    mon = monitor(lambda: k.h.stop())
    send = inputs._send

    def through_the_hook(*items) -> None:
        if items[0].mi.dwFlags == 0x0002:
            t = threading.Thread(target=esc_twice, args=(mon, 1.0), daemon=True)
            t.start()
            t.join(1)
            passed.append(not t.is_alive())
        send(*items)
    monkeypatch.setattr(inputs, "_send", through_the_hook)
    k.h.click(30, 30)
    mon.stop()
    assert passed == [True] and k.events == ["+left", "-left"]
    with pytest.raises(Stopped):
        k.h.check()
