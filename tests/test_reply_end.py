"""A reply that ends before its own end mark was cut off: its last line may be half a step ("click #1" of "click #12") and is never done."""

import asyncio
import json

import pytest
from desk import N, Wire, desk, pretend_internet, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper import providers
from vesper.providers import base, chatgpt
from vesper.providers.base import Message, ProviderError, blip_delay

TASK = "soạn mail cho Nam hẹn mai gặp"
KEY = "test-key-12345"
URL = "https://model.test/v1"
DONE = "[DONE]"
BEAT = "{}\n\n: keep-alive"  # an event that says nothing, and a comment


def claude(kind, **more) -> str:
    return json.dumps({"type": kind, **more})


def claude_says(text) -> str:
    return claude("content_block_delta", index=0, delta={"type": "text_delta", "text": text})


def claude_ends(why) -> list[str]:
    return [claude("content_block_stop", index=0), claude("message_delta", delta={"stop_reason": why}, usage={"output_tokens": 5}), claude("message_stop")]


def openai(kind, **more) -> str:
    return json.dumps({"type": f"response.{kind}", **more})


def openai_says(text) -> str:
    return openai("output_text.delta", delta=text)


def openai_ends(kind="completed", **more) -> str:
    return openai(kind, response={"usage": {"input_tokens": 9, "output_tokens": 5}, **more})


def gemini(text="", why=None, **more) -> str:
    return json.dumps({"candidates": [{"content": {"parts": [{"text": text}] if text else []}, **({"finishReason": why} if why else {})}], **more})


def chat(text="", why=None, **more) -> str:
    return json.dumps({"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": why}], **more})


CHAT_USAGE = json.dumps({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 5}})
GEMINI_USAGE = json.dumps({"usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 5}})
CHATS = ("openrouter", "deepseek", "vercel", "ollama", "openai-compatible")
SAYS = {"anthropic": claude_says, "openai": openai_says, "gemini": gemini, **dict.fromkeys(CHATS, chat)}
# What each may send after (or together with) its last text when it has really finished.
ENDS = {
    "anthropic": [
        lambda t: [claude_says(t), *claude_ends("end_turn")],
        lambda t: [claude_says(t), *claude_ends("stop_sequence")],
        lambda t: [claude_says(t), BEAT, claude("message_delta", delta={"stop_reason": None}), claude("message_stop")],
    ],
    "openai": [
        lambda t: [openai_says(t), openai("output_text.done", text=t), openai_ends()],
        lambda t: [openai_says(t), openai_ends(status="completed")],
        lambda t: [openai_says(t), DONE],
    ],
    "gemini": [
        lambda t: [gemini(t, "STOP")],
        lambda t: [gemini(t), gemini("", "STOP")],
        lambda t: [gemini(t, "STOP"), GEMINI_USAGE],
        lambda t: [json.dumps({"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": None}]}), gemini("", "STOP")],
        lambda t: [gemini(t), BEAT, gemini("", "STOP", usageMetadata={"promptTokenCount": 9}), GEMINI_USAGE],
    ],
    **dict.fromkeys(CHATS, [
        lambda t: [chat(t), DONE],
        lambda t: [chat(t), chat("", "stop")],
        lambda t: [chat(t, "stop")],
        lambda t: [chat(t), chat("", "stop"), CHAT_USAGE],
        lambda t: [chat(t), chat("", "stop"), BEAT, CHAT_USAGE, DONE],
        lambda t: [chat(t), chat("", "stop"), chat("", None, usage={"prompt_tokens": 9}), DONE],
        lambda t: [chat(t, ""), chat("", "STOP"), DONE],
        lambda t: [chat(t), chat("", "eos"), DONE],
    ]),
}
# The connection closes properly after these, but the model had more to say.
EARLY = {
    "anthropic": [
        lambda t: [claude("message_start", message={"usage": {"input_tokens": 9}}), claude_says(t), BEAT],
        lambda t: [claude_says(t), claude("content_block_stop", index=0)],
        lambda t: [claude_says(t), '{"type": "message_st'],
    ],
    "openai": [
        lambda t: [openai("created"), openai_says(t), BEAT],
        lambda t: [openai_says(t), openai("output_text.done", text=t)],
        lambda t: [openai_says(t), '{"type": "response.compl'],
    ],
    "gemini": [
        lambda t: [gemini(t), BEAT],
        lambda t: [gemini(t, usageMetadata={"promptTokenCount": 9})],
        lambda t: [gemini(t), '{"candidates": [{"finishReas'],
    ],
    **dict.fromkeys(CHATS, [
        lambda t: [chat(t), BEAT],
        lambda t: [chat(t, ""), CHAT_USAGE],
        lambda t: [chat(t), '{"choices": [{"finish_reas'],
    ]),
}
# The end mark came, but the model was stopped by the token limit, a filter or a full server.
CUT = {
    "anthropic": [lambda t, why=why: [claude_says(t), *claude_ends(why)] for why in ("max_tokens", "model_context_window_exceeded", "refusal")],
    "openai": [
        lambda t: [openai_says(t), openai_ends("incomplete", status="incomplete", incomplete_details={"reason": "max_output_tokens"})],
        lambda t: [openai_says(t), openai_ends("incomplete", status="incomplete", incomplete_details={"reason": "content_filter"})],
        lambda t: [openai_says(t), openai_ends("completed", status="incomplete")],  # as some gateways put it
        lambda t: [openai_says(t), openai_ends("failed", status="failed", error={"message": "the model broke"})],
        lambda t: [openai_says(t), openai("refusal.done", refusal="No.")],
    ],
    "gemini": [lambda t, why=why: [gemini(t), gemini("", why)] for why in ("MAX_TOKENS", "SAFETY", "RECITATION", "PROHIBITED_CONTENT", "OTHER")]
    + [lambda t: [gemini(t, "MAX_TOKENS"), GEMINI_USAGE]],
    **dict.fromkeys(CHATS, [lambda t, why=why: [chat(t), chat("", why), CHAT_USAGE, DONE]
                            for why in ("length", "content_filter", "insufficient_system_resource", "error")]
                    + [lambda t: [chat(t, "length")]]),
}


DIFFERENT = ("anthropic", "openai", "gemini", "openrouter")  # the others read their replies as openrouter does


def every(table, vendors=tuple(SAYS)) -> list:
    return [pytest.param(vendor, case, id=f"{vendor}-{n}") for vendor in vendors for n, case in enumerate(table[vendor], 1)]


def make(vendor):
    return providers.get_provider(vendor, "test-model", KEY, URL)


async def read(p) -> str:
    return "".join([piece async for piece in p.stream([Message("user", "hi")])])


@pytest.mark.parametrize("vendor, case", every(ENDS))
def test_a_real_end_is_the_end(monkeypatch, vendor, case):
    async def go():
        pretend_internet(monkeypatch, Wire(*case("> press a")))
        p = make(vendor)
        assert await read(p) == "> press a" and not p.timing.truncated and p.timing.done
    run(go())


@pytest.mark.parametrize("vendor, case", [*every(EARLY), *[pytest.param(v, lambda t: [], id=f"{v}-nothing") for v in SAYS]])
def test_an_early_end_is_a_lost_connection(monkeypatch, vendor, case):
    async def go():
        pretend_internet(monkeypatch, Wire(*case("> press a")))
        with pytest.raises(ProviderError) as e:
            await read(make(vendor))
        assert str(e.value).startswith("network error: ") and "ended early" in str(e.value)
        assert KEY not in str(e.value) and "model.test" not in str(e.value)
        assert blip_delay(e.value) == base.BLIP_WAIT_S
    run(go())


@pytest.mark.parametrize("vendor, case", every(CUT))
def test_a_cut_reply_is_not_a_lost_connection(monkeypatch, vendor, case):
    async def go():
        pretend_internet(monkeypatch, Wire(*case("> press a")))
        p = make(vendor)
        try:
            assert await read(p) == "> press a" and p.timing.truncated
        except ProviderError as e:
            assert "network" not in str(e) and blip_delay(e) is None  # told, and not asked again
    run(go())


def test_a_question_that_gemini_blocks_is_told_as_that(monkeypatch):
    async def go():
        pretend_internet(monkeypatch, Wire(json.dumps({"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 9}})))
        with pytest.raises(ProviderError) as e:
            await read(make("gemini"))
        assert "blocked" in str(e.value) and "SAFETY" in str(e.value) and blip_delay(e.value) is None
    run(go())


# -- the whole Vesper ------------------------------------------------------
@pytest.mark.parametrize("vendor", DIFFERENT)
def test_half_a_step_is_not_done_after_an_early_end(desk, monkeypatch, vendor):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)

    async def go():
        pretend_internet(monkeypatch, *[Wire(SAYS[vendor]("> press b\n> press a")) for _ in range(2)])  # "> press alt+f4" was coming
        d = desk(model=make(vendor))
        await d.hear(TASK)
        await quiet()
        assert d.sent == ["+b", "-b"] and d.held == [] and d.idle and ("state", "problem") in d.shown
    run(go())


@pytest.mark.parametrize("vendor", DIFFERENT)
def test_an_early_end_before_any_step_is_tried_once_more(desk, monkeypatch, vendor):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)

    async def go():
        made = pretend_internet(monkeypatch, Wire(SAYS[vendor]("> press a")), Wire(*ENDS[vendor][0]("> press b")))
        d = desk(model=make(vendor))
        await d.hear(TASK)
        await quiet()
        assert len(made) == 2 and d.sent == ["+b", "-b"] and d.idle and ("state", "problem") not in d.shown
    run(go())


@pytest.mark.parametrize("vendor", DIFFERENT)
def test_no_reply_at_all_is_not_taken_for_a_job_done(desk, monkeypatch, vendor):
    monkeypatch.setattr(base, "BLIP_WAIT_S", 0.01)

    async def go():
        made = pretend_internet(monkeypatch, Wire(), Wire())
        d = desk(model=make(vendor))
        await d.hear(TASK)
        assert len(made) == 2 and ("state", "problem") in d.shown and "did it" not in str(d.host.brain.recent) and d.idle
    run(go())


@pytest.mark.parametrize("vendor, case", every(CUT, DIFFERENT))
def test_half_a_step_is_not_done_when_the_model_was_cut_off(desk, monkeypatch, vendor, case):
    async def go():
        made = pretend_internet(monkeypatch, Wire(*case("> press b\n> press a")))
        d = desk(model=make(vendor))
        await d.hear(TASK)
        await quiet()
        assert len(made) == 1 and d.sent == ["+b", "-b"] and d.idle
    run(go())


@pytest.mark.parametrize("vendor, case", every(ENDS, DIFFERENT))
def test_the_last_step_of_a_whole_reply_is_done_without_a_newline(desk, monkeypatch, vendor, case):
    async def go():
        made = pretend_internet(monkeypatch, Wire(*case("> press b\n> press a")))
        d = desk(model=make(vendor))
        await d.hear(TASK)
        await quiet()
        assert len(made) == 1 and d.sent == ["+b", "-b", "+a", "-a"] and d.idle and ("state", "problem") not in d.shown
    run(go())


# -- Codex -----------------------------------------------------------------
class Codex:
    """The Codex program: answers every request, and plays one turn when it is asked to."""

    def __init__(self, *turn) -> None:
        self.turn, self.out = turn, asyncio.Queue()
        self.proc = N(pid=0, returncode=None, stdin=N(write=self.write, drain=lambda: asyncio.sleep(0)), stdout=N(readline=self.out.get))

    def write(self, line: bytes) -> None:
        asked = json.loads(line)
        if "method" in asked and "id" in asked:
            self.tell(id=asked["id"], result={"thread": {"id": "t1"}, "turn": {"id": "u1"}})
        if asked.get("method") == "turn/start":
            for method, params, *call in self.turn:
                self.tell(method=method, params={"threadId": "t1", **params}, **({"id": call[0]} if call else {}))

    def tell(self, **msg) -> None:
        self.out.put_nowait(json.dumps(msg).encode() + b"\n")


def codex(monkeypatch, *turn) -> chatgpt.ChatGPTProvider:
    async def client(self):
        c = chatgpt.CodexClient(Codex(*turn).proc)
        c.start()
        return c
    monkeypatch.setattr(chatgpt.ChatGPTProvider, "_client", client)
    return chatgpt.ChatGPTProvider()


def codex_ends(status, **more):
    return "turn/completed", {"turn": {"id": "u1", "status": status, **more}}


CODEX_SAYS = ("item/agentMessage/delta", {"delta": "> press b\n> pr"}), ("item/agentMessage/delta", {"delta": "ess a"})
CODEX_CALLS = ("item/tool/call", {"tool": chatgpt.TOOL_NAME, "callId": "c1", "arguments": {"lines": ["press b", "> press a"]}}, 77)


@pytest.mark.parametrize("end, sent, problem", [
    (codex_ends("completed"), ["+b", "-b", "+a", "-a"], False),
    (("turn/completed", {}), ["+b", "-b", "+a", "-a"], False),
    (codex_ends("interrupted"), [], True),
    (codex_ends("inProgress"), [], True),
    (codex_ends("failed", error={"message": "the model broke"}), [], True),
    (("error", {"error": {"message": "the model broke"}, "willRetry": False}), [], True),
], ids=["completed", "no status", "interrupted", "in progress", "failed", "error"])
def test_what_codex_was_writing_is_done_only_when_its_turn_was_completed(desk, monkeypatch, end, sent, problem):
    async def go():
        d = desk(model=codex(monkeypatch, *CODEX_SAYS, end))
        await d.hear(TASK)
        await quiet()
        assert d.sent == sent and d.idle and (("state", "problem") in d.shown) == problem
    run(go())


@pytest.mark.parametrize("message", ["stream disconnected before completion", "timed out", "service unavailable"])
def test_steps_that_codex_has_handed_over_are_not_asked_for_again(desk, monkeypatch, message):
    """It hands over the lines first and ends its turn later. If that breaks, "tell me again" would have them done twice."""
    async def go():
        d = desk(model=codex(monkeypatch, CODEX_CALLS, ("error", {"error": {"message": message}, "willRetry": False})))
        await d.hear(TASK)
        await until(lambda: any("connection to the AI was lost" in s for s in d.said), what="told aloud")
        assert d.sent == ["+a", "-a"] and "tell me again" not in str(d.shown)
    run(go())


@pytest.mark.parametrize("vendor", ["gemini", "openrouter"])
def test_a_connection_that_breaks_after_the_end_mark_took_nothing(desk, monkeypatch, vendor):
    async def go():
        import httpx
        made = pretend_internet(monkeypatch, Wire(SAYS[vendor]("On it. \n> press a", "STOP" if vendor == "gemini" else "stop"), httpx.ReadError("gone")))
        d = desk(model=make(vendor))
        await d.hear(TASK)
        await quiet()
        assert len(made) == 1 and d.sent == ["+a", "-a"] and d.said == ["On it."] and ("state", "problem") not in d.shown
    run(go())


@pytest.mark.parametrize("status", ["interrupted", "failed"])
def test_codex_ends_its_turn_too_soon(monkeypatch, status):
    async def go():
        with pytest.raises(ProviderError, match=f"Codex turn {status}") as e:
            await read(codex(monkeypatch, *CODEX_SAYS, codex_ends(status)))
        assert blip_delay(e.value) is None
    run(go())


def test_codex_hands_over_whole_lines(monkeypatch):
    async def go():
        got = []
        with pytest.raises(ProviderError):
            async for piece in codex(monkeypatch, CODEX_CALLS, codex_ends("interrupted")).stream([Message("user", "hi")]):
                got.append(piece)
        assert got == ["press b\n", "> press a\n"]
    run(go())
