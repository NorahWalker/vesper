"""Stop, said after a request but before the model has been asked, ends that request."""

import asyncio
from collections import deque

import pytest
from desk import N, desk, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper import app
from vesper.win import windows
from vesper.win.screen import Element

TASK = "soạn mail cho Nam hẹn mai gặp"  # nothing Vesper can do without the model


def test_the_desk_works(desk):
    async def go():
        d = desk(["Okay. \n> press a\n"])
        await d.hear(TASK)
        await until(lambda: d.said)
        assert len(d.model.asked) == 1 and TASK in d.model.asked[0] and d.sent == ["+a", "-a"] and d.said == ["Okay."] and d.idle
    run(go())


def test_stop_while_the_screen_is_being_looked_at(desk):
    async def go():
        d = desk(["Okay. \n> press a\n"])
        d.may_look.clear()
        task = d.hear(TASK)
        await until(d.looking.is_set)
        await d.stop()
        d.may_look.set()
        await task
        await quiet()
        assert d.model.asked == [] and d.sent == [] and d.said == [] and d.idle
    run(go())


def test_stop_while_the_mind_is_still_taken(desk):
    async def go():
        d = desk(["Okay. \n> press a\n"])
        async with d.host.brain.lock:  # it is being set up anew, for example
            task = d.hear(TASK)
            await until(lambda: d.host.current is not None)
            await d.stop()
        await task
        await quiet()
        assert d.model.asked == [] and d.sent == [] and d.said == [] and d.idle
    run(go())


def test_the_next_request_after_an_early_stop_is_done(desk):
    async def go():
        d = desk(["On it. \n> press b\n"])
        d.may_look.clear()
        task = d.hear(TASK)
        await until(d.looking.is_set)
        await d.stop()
        after = d.hear("đặt tên cho thư mục này là nháp")
        d.may_look.set()
        await asyncio.gather(task, after)
        await until(lambda: d.said)
        assert len(d.model.asked) == 1 and "thư mục này là nháp" in d.model.asked[0] and d.sent == ["+b", "-b"] and d.said == ["On it."]
    run(go())


def test_stop_at_the_moment_a_request_leaves_the_queue(desk):
    async def go():
        d = desk(["Okay. \n> press a\n"])

        class Queue(deque):
            def popleft(self):
                ask = super().popleft()
                d.host.stop_all()
                return ask
        d.host.todo = Queue()
        await d.hear(TASK)
        await quiet()
        assert d.model.asked == [] and d.sent == [] and d.said == [] and d.idle
    run(go())


def test_a_correction_replaces_a_request_that_had_not_begun(desk):
    async def go():
        d = desk(["On it. \n> press b\n"], ["Second. \n> press a\n"])
        d.may_look.clear()
        task = d.hear(TASK)
        await until(d.looking.is_set)
        fixed = d.hear("khoan, hẹn thứ sáu cơ")
        await asyncio.sleep(0.05)
        d.may_look.set()
        await asyncio.gather(task, fixed)
        await quiet()
        assert len(d.model.asked) == 1 and d.sent == ["+b", "-b"]
        assert "hẹn thứ sáu" in d.model.asked[0] and TASK in d.model.asked[0]  # what is being corrected is still known
    run(go())


@pytest.mark.parametrize("said,where", [("bấm vào Export", "look"), ("mở project báo cáo", "places"), ("chơi 2048 đi", "board"), ("lưu lại", "front"), ("lưu lại", "allowed")])
def test_stop_while_a_quick_command_is_being_prepared(desk, monkeypatch, said, where):
    """What needs no model is stopped just the same."""
    import threading

    async def go():
        d, did = desk(), []
        h = d.host
        d.elements = [Element(1, "button", "Export", (10, 10, 60, 30))]
        waiting, may = threading.Event(), threading.Event()

        def slow(answer):
            def f(*a, **k):
                waiting.set()
                assert may.wait(5)
                return answer
            return f
        h.actor._open = lambda what: did.append(what)
        h.gamer = N(play=lambda *a: did.append("game") or N(moves=1, seconds=1, notes={}, said="Done."))
        if where == "look":
            h.eyes.look = slow(d.look())
        elif where == "places":
            h.places.find = slow((N(name="báo cáo", path="D:\\báo cáo.prproj", at=1.0), []))
        elif where == "board":
            monkeypatch.setattr(app, "find_board", slow((7, (0, 0, 400, 400))))
        elif where == "allowed":
            h.actor._front = slow(windows.foreground())
        else:
            monkeypatch.setattr(windows, "foreground", slow(windows.foreground()))
        task = d.hear(said)
        await until(waiting.is_set, what=f"{said} waits for {where}")
        await d.stop()
        may.set()
        await task
        await quiet()
        assert did == [] and d.sent == [] and d.model.asked == [] and d.idle
    run(go())
