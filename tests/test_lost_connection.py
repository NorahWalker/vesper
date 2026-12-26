"""The connection breaks in the middle of a reply. It is tried again only while nothing has been said, asked or done: otherwise the
user would hear the answer twice, or be asked again what they have just said no to. Then they are told."""

import httpx
import pytest
from desk import SILENCE, N, Wire, desk, pretend_internet, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper import app
from vesper.providers import base
from vesper.providers.anthropic import AnthropicProvider

TASK = "soạn mail cho Nam hẹn mai gặp"
HARD = "viết báo cáo tuần này giúp tôi"  # she says that this takes a minute, before the model says anything
CLAUDE = '{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "%s"}}'
END = '{"type": "message_stop"}'
LOST = httpx.ReadError("the network is gone")
CERTIFICATE = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate in certificate chain (_ssl.c:1081)")
PROXY = httpx.ProxyError("407 Proxy Authentication Required")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)


def claude() -> AnthropicProvider:
    return AnthropicProvider("claude-test", "test-key-12345", "https://model.test/v1")


def told(d) -> list[str]:
    """What the user was told about the connection, on the screen and aloud."""
    return [s[1] for s in d.shown if s[0] == "caption" and "connection" in s[1]] + [s for s in d.said if "connection" in s]


@pytest.mark.parametrize("before", ["The answer is forty", "The answer is forty two. \\n", "Okay. \\n> pre"])
def test_what_was_said_is_not_said_again(desk, monkeypatch, before):
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % before, LOST), Wire(CLAUDE % "The answer is forty two. \\n", END))
        d = desk(model=claude())
        await d.hear(TASK)
        await until(lambda: len(told(d)) == 2, what="told on the screen and aloud")
        await quiet()
        assert len(made) == 1 and d.sent == [] and d.idle
        assert len([s for s in d.said if "connection" not in s and "missing" not in s]) == 1 and "lost halfway" in d.said[1]  # her words once, then what happened
    run(go())


@pytest.mark.parametrize("yes", [False, True])
def test_what_was_asked_is_not_asked_again(desk, monkeypatch, yes):
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % "> confirm delete it\\n", LOST), Wire(CLAUDE % "> confirm delete it\\n> press a\\n", END))
        d, asked = desk(model=claude()), 0
        task = d.hear(TASK)
        await until(lambda: d.host._confirm)
        d.host.answer(yes)
        await until(lambda: task.done() or d.host._confirm and not d.host._confirm.is_set())
        assert task.done() and len(made) == 1 and d.sent == [] and [s[0] for s in d.shown].count("confirm") == 1 and told(d)
    run(go())


def test_what_was_done_is_not_done_again(desk, monkeypatch):
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % "> press a\\n", LOST), Wire(CLAUDE % "> press a\\n", END))
        d = desk(model=claude())
        await d.hear(TASK)
        assert len(made) == 1 and d.sent == ["+a", "-a"] and told(d)
    run(go())


def test_it_is_not_told_aloud_after_a_stop(desk):
    async def go():
        d = desk()

        async def ask(*a, **k):
            d.host.stop_all()  # at the same moment
            raise RuntimeError("connection lost: gone")
        d.host.brain.ask = ask
        await d.hear(TASK)
        await quiet()
        assert d.said == []
    run(go())


def test_half_a_step_is_nothing_yet(desk, monkeypatch):
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % "> press", LOST), Wire(CLAUDE % "> press a\\n", END))
        d = desk(model=claude())
        await d.hear(TASK)
        assert len(made) == 2 and d.sent == ["+a", "-a"] and not told(d)
    run(go())


@pytest.mark.parametrize("mode,tries", [("all", 1), ("silent", 2)])
def test_her_own_words_before_a_hard_task_count(desk, monkeypatch, mode, tries):
    async def go():
        made = pretend_internet(monkeypatch, LOST, Wire(CLAUDE % "> press a\\n", END))
        d = desk(model=claude())
        d.host.store.settings.speak_mode = mode
        await d.hear(HARD)
        await quiet()
        assert len(made) == tries and bool(told(d)) is (tries == 1)
    run(go())


@pytest.mark.parametrize("error,word", [(CERTIFICATE, "secure connection"), (PROXY, "proxy"), (httpx.ConnectError("All connection attempts failed"), "internet"),
                                        (httpx.ReadTimeout("the read operation timed out"), "internet"), (httpx.ConnectError("connection limit 401 login"), "internet")])
def test_no_connection_is_not_a_wrong_key(desk, monkeypatch, error, word):
    async def go():
        pretend_internet(monkeypatch, error, error)
        d = desk(model=claude())
        await d.hear(TASK)
        shown = [s[1] for s in d.shown if s[0] == "caption"][-1]
        assert word in shown and "API key" not in shown and "limit" not in shown
    run(go())


@pytest.mark.parametrize("error,word", [("HTTP 401 from anthropic: invalid x-api-key", "API key"), ("HTTP 429 from anthropic", "limit"), ("Codex is not logged in", "API key")])
def test_a_wrong_key_still_is_one(error, word):
    assert word in app.friendly(error)
