"""Stop, said while the model is silent: the request to it is dropped, nothing stays held, and the stopped reply is over."""

import asyncio
import threading

import pytest
from desk import SILENCE, N, Wire, desk, pretend_internet, quiet, run, steps_threads, until  # noqa: F401 - desk is a fixture

from vesper.providers import base, chatgpt
from vesper.providers.anthropic import AnthropicProvider
from vesper.providers.base import Message, ProviderError
from vesper.win import inputs
from vesper.win.inputs import Hands, Stopped
from vesper.win.pointer import Mark
from vesper.win.screen import Element

TASK = "soạn mail cho Nam hẹn mai gặp"
NEXT = "đặt tên cho thư mục này là nháp"
CLAUDE = '{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "%s"}}'


def test_stop_drops_a_silent_request(desk):
    async def go():
        d = desk(["Okay. \n> hold shift\n", SILENCE])
        task = d.hear(TASK)
        await until(lambda: d.held == ["shift"])
        await d.stop()
        await until(lambda: task.done() and d.idle, 1, "free again")
        assert d.model.let_go == 1 and d.held == [] and not steps_threads()
    run(go())


def test_stop_before_the_first_word(desk):
    async def go():
        d = desk([SILENCE])
        task = d.hear(TASK)
        await until(lambda: d.model.asked)
        await d.stop()
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert d.said == [] and d.sent == [] and ("state", "problem") not in d.shown
        heard, did = d.host.brain.recent[-1]
        assert heard == TASK and "stopped" in did  # and not "did it without speaking"
    run(go())


def test_what_is_asked_after_a_stop_does_not_wait(desk):
    async def go():
        d = desk([SILENCE], ["On it. \n> press b\n"])
        first = d.hear(TASK)
        await until(lambda: d.model.asked)
        await d.stop()
        await asyncio.wait_for(d.hear(NEXT), 1)
        await until(lambda: first.done() and d.said)
        assert len(d.model.asked) == 2 and NEXT in d.model.asked[1] and d.sent == ["+b", "-b"] and d.said == ["On it."]
    run(go())


@pytest.mark.parametrize("hold", [lambda h: h.hold_key("shift"), lambda h: h.hold_mouse()])
def test_stop_itself_lets_go_of_what_is_held(monkeypatch, hold):
    """At once, not when the rest of the reply has been dealt with."""
    sent = []
    monkeypatch.setattr(inputs, "_send", lambda *items: sent.extend(items))
    h = Hands()
    hold(h)
    h.stop()
    up = [i.ki.dwFlags & 2 if i.type == 1 else i.mi.dwFlags & 4 for i in sent]
    assert len(sent) == 2 and not up[0] and up[1]


@pytest.mark.parametrize("work", [lambda h: h.press("shift"), lambda h: h.drag([(10, 10), (20, 20)], duration=0.01)])
def test_stop_while_a_key_or_button_is_being_let_go(monkeypatch, work):
    """Two threads let go of the same thing: one of them does, and neither breaks."""
    h, others = Hands(), []

    def send(*items):
        up = items[0].ki.dwFlags & 2 if items[0].type == 1 else items[0].mi.dwFlags & 4
        if up and not others:
            others.append(threading.Thread(target=h.stop))
            others[0].start()
            others[0].join(0.1)
    monkeypatch.setattr(inputs, "_send", send)
    monkeypatch.setattr(inputs, "cursor", lambda: (5, 5))
    monkeypatch.setattr(inputs, "virtual_screen", lambda: (0, 0, 800, 600))
    try:
        work(h)
    except Stopped:
        pass
    others[0].join(2)
    assert h._held_keys == [] and h._held_buttons == []


def test_stop_between_a_word_and_the_voice(desk):
    async def go():
        d = desk(["Okay. \n", SILENCE])
        real, stopped = d.host.voice.feed, []

        def feed(text):
            if not stopped:
                stopped.append(text)
                d.host.stop_all()  # from another thread, at just this moment
            real(text)
        d.host.voice.feed = feed
        await d.hear(TASK)
        await quiet()
        assert stopped and d.said == [] and d.idle
    run(go())


def test_words_that_arrive_after_a_stop_are_neither_said_nor_done(desk):
    async def go():
        d = desk(["Okay. \n", SILENCE])
        task = d.hear(TASK)
        await until(lambda: d.said)
        live = d.host.live
        d.host.stop_all()
        live.feed("And one more thing. \n> press a\nDone. \n")  # it was already on its way
        await until(task.done)
        await quiet()
        assert d.said == ["Okay."] and d.sent == []
    run(go())


def test_stop_at_a_question_is_not_answered_aloud(desk):
    async def go():
        d = desk(["> confirm delete the report\n> press a\n", SILENCE])
        task = d.hear(TASK)
        await until(lambda: d.host._confirm)
        await until(lambda: d.said)
        asked = list(d.said)  # her question
        await d.stop()
        await until(task.done, 1, "free again")
        await quiet()
        assert d.said == asked and d.sent == []
    run(go())


@pytest.mark.parametrize("marks", [[], [Mark("P1", "nút này", 20, 20, 7, "notepad.exe", "Untitled", (0, 0, 800, 600), "button 'Checkout'")]])
def test_stop_at_a_question_about_a_quick_click(desk, marks):
    async def go():
        d = desk()
        d.elements = [Element(1, "button", "Checkout", (10, 10, 60, 30))]
        d.host.actor.marks.update({m.name: m for m in marks})
        task = asyncio.ensure_future(d.host.handle("bấm vào nút này" if marks else "bấm vào Checkout", "vi", marks=marks))
        await until(lambda: d.host._confirm)
        await until(lambda: d.said)
        asked = list(d.said)
        await d.stop()
        await until(task.done, 1, "free again")
        await quiet()
        assert d.said == asked and d.sent == [] and d.model.asked == []
    run(go())


def test_stop_while_waiting_to_try_again(desk, monkeypatch):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.4)

    async def go():
        d = desk([ProviderError("HTTP 503 from scripted", status=503)], ["Okay. \n> press a\n"])
        task = d.hear(TASK)
        await until(lambda: d.model.asked)
        await asyncio.sleep(0.05)
        await d.stop()
        await until(lambda: task.done() and d.idle, 0.2, "free again")
        await asyncio.sleep(0.5)
        assert len(d.model.asked) == 1 and d.said == [] and d.sent == [] and ("state", "problem") not in d.shown
    run(go())


def test_other_settings_for_the_mind_do_not_wait_for_a_silent_one(desk):
    async def go():
        d = desk(["> hold shift\n", SILENCE])
        task = d.hear(TASK)
        await until(lambda: d.held)
        await asyncio.wait_for(d.host.brain.reconfigure(), 1)
        await until(lambda: task.done() and d.idle, 1, "free again")
        assert d.model.let_go == 1 and d.held == []
    run(go())


def test_stop_closes_the_connection(desk, monkeypatch):
    async def go():
        wire = Wire(CLAUDE % "Okay. \\n", SILENCE)
        pretend_internet(monkeypatch, wire)
        d = desk(model=AnthropicProvider("claude-test", "test-key-12345", "https://model.test/v1"))
        task = d.hear(TASK)
        await until(lambda: d.said)
        await d.stop()
        await until(lambda: task.done() and wire.closed, 1, "closed")
    run(go())


def test_a_codex_that_is_still_starting_is_ended_with_the_request(desk, monkeypatch, tmp_path):
    killed = []

    async def go():
        async def start(*a, **k):
            return N(pid=0, returncode=None, stdin=N(write=lambda b: None, drain=lambda: asyncio.sleep(0)),
                     stdout=N(readline=lambda: asyncio.Event().wait()))
        monkeypatch.setattr(chatgpt, "launch_argv", lambda *a: ["codex"])
        monkeypatch.setattr(chatgpt, "kill_tree", killed.append)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
        codex = tmp_path / "codex.exe"
        codex.touch()
        reading = asyncio.ensure_future(anext(chatgpt.ChatGPTProvider(codex_bin=str(codex), workdir=str(tmp_path)).stream([Message("user", "hi")])))
        await asyncio.sleep(0.05)
        assert not killed
        reading.cancel()
        await asyncio.wait({reading})
        assert reading.cancelled() and len(killed) == 1
    run(go())
