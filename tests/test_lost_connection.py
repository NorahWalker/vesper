"""The connection breaks in the middle of a reply. It is tried again only while nothing has been said, asked or done: otherwise the
user would hear the answer twice, or be asked again what they have just said no to. Then they are told."""

import json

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
        assert len([s for s in d.said if "connection" not in s and "missing" not in s]) == 1 and "connection to the AI was lost" in d.said[1]  # her words once, then what happened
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


def test_it_is_not_told_after_a_stop(desk):
    """Not even on the screen. And what was asked after the stop is not thrown away with it."""
    async def go():
        d = desk()

        async def ask(*a, **k):
            d.host.stop_all()  # at the same moment
            d.host.todo.append("asked since")
            raise RuntimeError("connection lost: gone")
        d.host.brain.ask = ask
        await d.host._think(app.Ask(TASK))
        await quiet()
        assert d.said == [] and not told(d) and ("state", "problem") not in d.shown and list(d.host.todo) == ["asked since"]
    run(go())


def test_it_is_told_when_nobody_said_stop(desk):
    """The turn number also changes when the brain settings do."""
    async def go():
        d = desk()

        async def ask(*a, **k):
            d.host.brain.turn_id += 1
            raise RuntimeError("HTTP 401 from anthropic: invalid x-api-key")
        d.host.brain.ask = ask
        await d.hear(TASK)
        assert ("state", "problem") in d.shown
    run(go())


@pytest.mark.parametrize("mode,aloud", [("all", 1), ("important", 1), ("silent", 0)])
def test_it_is_told_aloud_unless_she_is_to_be_silent(desk, monkeypatch, mode, aloud):
    async def go():
        pretend_internet(monkeypatch, Wire(CLAUDE % "The answer is forty", LOST))
        d = desk(model=claude())
        d.host.store.settings.speak_mode = mode
        await d.hear(TASK)
        await quiet()
        assert len([s for s in d.said if "connection" in s]) == aloud and len(told(d)) == 1 + aloud
    run(go())


def test_the_next_request_knows_what_it_was_about(desk, monkeypatch):
    """She asks what is still missing, so the model has to know what was asked and how far it came."""
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % "Which Nam do you mean? \\n", END), Wire(CLAUDE % "I will write it. \\n> press a\\n", LOST), Wire(CLAUDE % "Okay. \\n", END))
        d = desk(model=claude())
        await d.hear("gửi mail cho Nam đi")
        await d.hear("Nam Trần, " + TASK)
        await until(lambda: told(d))
        assert d.host.last_reply == "I will write it."  # for "say that again", and it is no question
        await d.hear("phần còn lại đi")
        sent = json.loads(made[2].content)
        assert TASK in str(sent) and "I will write it." in str(sent) and "connection was lost here" in str(sent)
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


@pytest.mark.parametrize("error", ["Codex app-server exited", "HTTP 500 from ollama:big: model requires more system memory than is available", "HTTP 404 from openrouter:x: This model is unavailable"])
def test_a_hard_task_that_never_began_was_not_lost(desk, error):
    """She has only said that it takes a minute. The user has to know what is really wrong, or it fails like that every time."""
    async def go():
        d = desk([base.ProviderError(error)])
        await d.hear(HARD)
        await quiet()
        assert ("state", "problem") in d.shown and "was lost" not in str(d.shown) + str(d.said)
        assert "unavailable" in error or error.split(": ")[-1] in str(d.shown)
    run(go())


@pytest.mark.parametrize("error", ["openrouter error: socket hang up", "openrouter error: connect ECONNREFUSED", "Codex error: network error", "Codex turn timed out"])
def test_it_is_never_all_of_it_again_after_a_step(desk, error):
    async def go():
        d = desk(["> press a\n", base.ProviderError(error)])
        await d.hear(TASK)
        await until(lambda: any("connection to the AI was lost" in s for s in d.said), what="told aloud")
        assert d.sent == ["+a", "-a"] and "tell me again" not in str(d.shown)
    run(go())


def test_another_error_leaves_no_old_question_open_either(desk):
    """The words after an open question count as its answer, so an old "gửi" would let the next request send something unasked."""
    async def go():
        d = desk(["Which Nam do you mean? \n"], ["I will write it. \n> press a\n", base.ProviderError("Anthropic error: api_error")], ["Okay. \n"])
        await d.hear("gửi mail cho Nam đi")
        await d.hear("Nam Trần")
        assert d.host.last_reply == "I will write it."
        await d.hear("mở lịch ra")
        assert "Nam Trần" in d.model.asked[2] and "I will write it." in d.model.asked[2] and d.host.said == "mở lịch ra"
    run(go())


@pytest.mark.parametrize("error,word", [(CERTIFICATE, "secure connection"), (PROXY, "proxy")])
def test_the_reason_is_told_for_a_hard_task_too(desk, monkeypatch, error, word):
    async def go():
        pretend_internet(monkeypatch, error)
        d = desk(model=claude())
        await d.hear(HARD)
        await until(lambda: any(word in s for s in d.said), what="told aloud")
        assert word in [s[1] for s in d.shown if s[0] == "caption"][-1]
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


@pytest.mark.parametrize("error,word", [("HTTP 401 from anthropic: invalid x-api-key", "API key"), ("HTTP 429 from anthropic", "limit"), ("Codex is not logged in", "API key"),
                                        ("connection lost: Codex error: you have hit your usage limit", "limit")])
def test_a_wrong_key_still_is_one(error, word):
    assert word in app.friendly(error)


@pytest.mark.parametrize("before", ["", "connection lost: "])
@pytest.mark.parametrize("error,word", [("HTTP 500 from openai-compatible:x: certificate verify failed: self-signed certificate", "secure connection"),
                                        ("Codex error: unexpected status 407 Proxy Authentication Required", "proxy")])
def test_what_somebody_else_reports_is_not_a_wrong_key_either(before, error, word):
    assert word in app.friendly(before + error)


@pytest.mark.parametrize("error", ["HTTP 407 from ollama:x: Proxy Authentication Required", "HTTP 407 from ollama:x: "])
def test_a_proxy_that_answers_itself_is_not_a_wrong_key(error):
    """An address without https goes through a proxy as an ordinary request, so its refusal comes as an ordinary answer."""
    assert "proxy" in app.friendly(error)
