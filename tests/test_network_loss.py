"""The connection breaks in the middle of a reply: one more try when nothing was done yet, plain words when not, and nothing left behind."""

import httpx
import pytest
from desk import N, Wire, desk, pretend_internet, quiet, run, steps_threads, until  # noqa: F401 - desk is a fixture

from vesper.providers import base
from vesper.providers.anthropic import AnthropicProvider
from vesper.providers.base import Message, ProviderError
from vesper.providers.openai_responses import OpenAIResponses

TASK = "soạn mail cho Nam hẹn mai gặp"
NEXT = "đặt tên cho thư mục này là nháp"
KEY = "test-key-12345"
CLAUDE = '{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "%s"}}'
END = '{"type": "message_stop"}'
LOST = httpx.ReadError("the network is gone")


def claude() -> AnthropicProvider:
    return AnthropicProvider("claude-test", KEY, "https://model.test/v1")


def problems(d) -> list[str]:
    return [s[1] for s in d.shown if s[0] == "caption" and ("can't reach the AI" in s[1] or "connection to the AI was lost" in s[1])]


def test_lost_after_a_step(desk, monkeypatch):
    async def go():
        made = pretend_internet(monkeypatch, Wire(CLAUDE % "> hold shift\\n> press", LOST), Wire(CLAUDE % "On it. \\n> press b\\n", END))
        d = desk(model=claude())
        await d.hear(TASK)
        assert len(made) == 1  # something was done already, so it is not simply done again
        assert d.held == [] and not steps_threads() and d.idle and len(problems(d)) == 1
        await d.hear(NEXT)
        await until(lambda: "On it." in d.said)
        assert d.sent == ["+shift", "-shift", "+b", "-b"] and "connection to the AI was lost" in d.said[0] and d.said[-1] == "On it."
    run(go())


@pytest.mark.parametrize("first", [LOST, httpx.ConnectError("no route"), httpx.ReadTimeout(""), Wire(LOST)])
def test_lost_before_anything_was_done_is_tried_once_more(desk, monkeypatch, first):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)

    async def go():
        made = pretend_internet(monkeypatch, first, Wire(CLAUDE % "Okay. \\n> press a\\n", END))
        d = desk(model=claude())
        await d.hear(TASK)
        await until(lambda: d.said)
        assert len(made) == 2 and d.sent == ["+a", "-a"] and d.said == ["Okay."] and not problems(d) and d.idle
    run(go())


def test_lost_twice_is_told(desk, monkeypatch):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)

    async def go():
        made = pretend_internet(monkeypatch, httpx.ConnectError("no route"), httpx.ConnectError("no route"))
        d = desk(model=claude())
        await d.hear(TASK)
        assert len(made) == 2 and len(problems(d)) == 1 and d.sent == [] and d.idle
    run(go())


def test_any_other_error_leaves_nothing_behind_either(desk):
    async def go():
        d = desk(["I'm on ", "it. \n> hold shift\n> wait 300\n> press a\nAll d", ValueError("nobody expected this")], ["On it. \n> press b\n"])
        await d.hear(TASK)
        assert d.held == [] and not steps_threads() and d.idle and ("state", "problem") in d.shown
        await d.hear(NEXT)
        await until(lambda: "On it." in d.said)
        await quiet()
        assert "+a" not in d.sent and d.sent[-2:] == ["+b", "-b"] and d.said[-1] == "On it."
    run(go())


@pytest.mark.parametrize("make", [claude, lambda: OpenAIResponses("gpt-test", api_key=KEY, base_url="https://model.test/v1")])
@pytest.mark.parametrize("error", [LOST, httpx.LocalProtocolError(f"Illegal header value b'{KEY}'")])
def test_every_connection_error_is_a_provider_error_without_the_key(monkeypatch, make, error):
    async def go():
        pretend_internet(monkeypatch, Wire(error))
        with pytest.raises(ProviderError) as e:
            async for _ in make().stream([Message("user", "hi")]):
                pass
        assert KEY not in str(e.value) and "network" in str(e.value)
    run(go())
