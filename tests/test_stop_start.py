"""A stop that falls just before something begins that then runs by itself: a game, a replay, keys that were called out, a project."""

import asyncio
import threading

import numpy as np
import pytest
from desk import N, desk, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper import app, demo
from vesper.win import windows


@pytest.fixture
def ready(desk, monkeypatch):
    """A desk where a stop from another thread falls right before Hands.begin(), which forgets an old stop."""
    def make(at_begin: bool = True):
        d = desk()
        h, real = d.host, d.host.hands.begin
        d.did = []
        monkeypatch.setattr(demo, "Listener", lambda f: N(start=lambda: None, stop=lambda: None))
        monkeypatch.setattr(windows, "focus", lambda *a: d.did.append("focus") or True)
        h.gamer.grabber = lambda: lambda box: d.did.append("looked at the game") or np.zeros((400, 400, 3), np.uint8)

        def begin():
            t = threading.Thread(target=h.stop_all)
            t.start()
            t.join(2)
            real()
        if at_begin:
            h.hands.begin = begin
        return d
    return make


def test_a_game_does_not_begin(ready):
    async def go():
        d = ready()
        await d.host._game({"game": "2048", "box": (0, 0, 400, 400)})
        assert d.did == [] and d.sent == []
    run(go())


def test_a_replay_does_not_begin(ready):
    async def go():
        d = ready()
        shown = demo.Demo([[0.0, "key", 0x41, 0, 0, 0, 0], [0.05, "key", 0x41, 1 << 16, 0, 0, 0]], windows=[{"exe": "notepad.exe", "title": "Untitled - Notepad", "hwnd": 0, "rect": [0, 0, 800, 600]}])
        await d.host._play(shown, 3, 1.0)
        assert d.did == [] and d.sent == []
    run(go())


def test_called_out_keys_are_not_pressed(ready):
    async def go():
        d = ready()
        await d.host._called_out(["left", "down", "left"])
        assert d.sent == []
    run(go())


def replay(d, events: list[list]) -> demo.Demo:
    return demo.Demo(events, windows=[{"exe": "notepad.exe", "title": "Untitled - Notepad", "hwnd": 0, "rect": [0, 0, 800, 600]}])


def test_a_stopped_replay_ends_a_drag_before_it_lets_go_of_ctrl(ready):
    """The other way round, Ctrl+drag would become a plain drag: a move instead of a copy."""
    async def go():
        d = ready(at_begin=False)
        task = asyncio.ensure_future(d.host._play(replay(d, [[0.0, "key", 0x11, 0, 0, 0, 0], [0.01, "key", 0x10, 0, 0, 0, 0], [0.02, "down", "left", 0, 50, 50, 0], [9.0, "up", "left", 0, 90, 90, 0]]), 1, 1.0))
        await until(lambda: d.held == ["ctrl", "shift", "left"])
        await d.stop()
        await task
        assert d.sent == ["+ctrl", "+shift", "+left", "-left", "-shift", "-ctrl"]
    run(go())


@pytest.mark.parametrize("event", [[0.0, "down", "left", 0, 50, 50, 0], [0.0, "key", 0x0D, 0, 0, 0, 0]])
def test_a_replay_that_is_stopped_while_it_looks_at_the_window_does_nothing_more(ready, event):
    async def go():
        d = ready(at_begin=False)
        d.host.player.front = d.host.stop_all  # the last thing it does before a click or key
        await d.host._play(replay(d, [event]), 1, 1.0)
        assert d.sent == []
    run(go())


def test_they_do_begin_without_a_stop(ready):
    """The control: the same game, replay and keys."""
    async def go():
        d = ready(at_begin=False)
        await d.host._called_out(["left"])
        assert len(d.sent) == 2
        shown = demo.Demo([[0.0, "key", 0x41, 0, 0, 0, 0], [0.05, "key", 0x41, 1 << 16, 0, 0, 0]], windows=[{"exe": "notepad.exe", "title": "Untitled - Notepad", "hwnd": 0, "rect": [0, 0, 800, 600]}])
        await d.host._play(shown, 1, 1.0)
        assert "focus" in d.did
        task = asyncio.ensure_future(d.host._game({"game": "2048", "box": (0, 0, 400, 400)}))
        await until(lambda: "looked at the game" in d.did)
        await d.stop()
        await task
    run(go())


def stop_when_found(h) -> None:
    """The stop comes after the last look for one, on whichever way the game goes on from there. The queue would forget it."""
    once = []

    class Queue(type(h.todo)):
        def appendleft(self, ask):
            once.append(h.stop_all())
            super().appendleft(ask)
    h.todo, game = Queue(), h._game

    async def stopped(spec):
        if not once:
            once.append(h.stop_all())
        return await game(spec)
    h._game = stopped


@pytest.mark.parametrize("when", ["while its window comes to the front", "right after that"])
def test_a_game_that_was_being_prepared_does_not_begin(ready, monkeypatch, when):
    async def go():
        d = ready(at_begin=False)
        h, inside, may, played = d.host, threading.Event(), threading.Event(), []
        monkeypatch.setattr(app, "find_board", lambda *a: (7, (0, 0, 400, 400)))
        monkeypatch.setattr(windows, "focus", lambda *a: inside.set() or may.wait(5))
        real = h.gamer.play

        def play(*a, **k):
            played.append(1)
            return real(*a, **k)
        h.gamer.play = play
        if when == "right after that":
            stop_when_found(h)
        task = d.hear("chơi 2048 đi")
        await until(inside.is_set)
        if when != "right after that":
            await d.stop()
        may.set()
        await task
        await quiet()
        assert "looked at the game" not in d.did and d.sent == [] and not h.todo
    run(go())


@pytest.mark.parametrize("when", ["while it is looked at", "right after that"])
def test_a_game_in_the_front_window_that_was_being_prepared_does_not_begin(ready, monkeypatch, when):
    async def go():
        d = ready(at_begin=False)
        h, inside, may, began = d.host, threading.Event(), threading.Event(), []

        def area(*a):
            inside.set()
            assert may.wait(5)
            return 0, 0, 400, 400
        monkeypatch.setattr(app, "area", area)
        real = h.gamer._sequence
        h.gamer._sequence = lambda spec: began.append(1) or real(spec)
        if when == "right after that":
            stop_when_found(h)
        task = d.hear("chơi sequence memory")
        await until(inside.is_set)
        if when != "right after that":
            await d.stop()
        may.set()
        await task
        await quiet()
        assert began == [] and "looked at the game" not in d.did and not h.todo
    run(go())


@pytest.mark.parametrize("when", ["while its window is looked for", "the same, and it has none", "while it opens"])
def test_a_project_that_was_stopped_is_not_opened_or_announced(ready, monkeypatch, when):
    async def go():
        d = ready(at_begin=False)
        h, inside, may, opened = d.host, threading.Event(), threading.Event(), []

        def wait(answer):
            inside.set()
            assert may.wait(5)
            return answer
        h.places.find = lambda *a: (N(name="Demo", path="D:\\Demo.prproj", at=1.0), [])
        h.actor._open = lambda what: opened.append(what) or (wait(None) if when == "while it opens" else None)
        if when != "while it opens":
            its = [] if "none" in when else [N(title="Demo.prproj - Premiere", hwnd=9)]
            monkeypatch.setattr(windows, "list_windows", lambda *a: wait(its))
        task = d.hear("mở project Demo")
        await until(inside.is_set)
        await d.stop()
        may.set()
        await task
        await quiet()
        assert opened == ([] if when != "while it opens" else ["D:\\Demo.prproj"]) and d.said == [] and "focus" not in d.did
    run(go())
