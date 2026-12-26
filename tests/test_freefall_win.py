"""Tests for Vesper's Windows-optimized Freefall foundation."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as N

import httpx
import pytest
from PIL import Image, ImageDraw

from vesper import acts, first_model, first_press, prompt, providers, redact
from vesper.brain import Brain
from vesper.config import Settings, Store
from vesper.live import Live
from vesper.providers import chatgpt
from vesper.providers.base import Delta, ImageFrame, Message, ProviderError
from vesper.providers.deepseek import DeepSeekProvider
from vesper.providers.fake import FakeProvider
from vesper.providers.gemini import GeminiProvider
from vesper.providers.openai_compatible import OpenAICompatibleProvider, OpenRouterProvider
from vesper.providers.openai_responses import OpenAIResponses
from vesper.providers.anthropic import AnthropicProvider
from vesper.providers.stream_guard import StreamGuard
from vesper.providers.vercel import VercelProvider
from vesper.win import hook, inputs
from vesper.win.inputs import VESPER_TAG, Hands, Takeover, normalize_absolute, parse_combo
from vesper.win.ring import ChangeGate
from vesper.win.screen import Element, View
from vesper.win.settle import adaptive_settle


# -- 1. Input normalization, key aliases, hold/release, background & hook ----
def test_normalize_absolute_multi_monitor_and_clamp():
    # Single 1920x1080 screen
    assert normalize_absolute(0, 0, 0, 0, 1920, 1080) == (17, 30)
    assert normalize_absolute(1919, 1079, 0, 0, 1920, 1080) == (65519, 65506)
    # Negative-origin secondary screen on the left (-1920..0)
    nx, ny = normalize_absolute(-1920, 0, -1920, 0, 3840, 1080)
    assert nx == 9 and ny == 30
    # Out-of-range values clamp cleanly
    assert normalize_absolute(-5000, 9999, 0, 0, 1920, 1080) == (0, 65535)


def test_freefall_key_aliases_and_hold_release(monkeypatch):
    assert parse_combo("cmd+return") == [0x5B, 0x0D]
    assert parse_combo("option+forwarddelete") == [0xA4, 0x2E]
    assert parse_combo("rightshift+f5") == [0xA1, 0x74]

    sent = []
    monkeypatch.setattr(inputs, "_send", lambda *items: sent.append(len(items)))
    h = Hands()
    h.begin()
    h.hold_key("shift")
    assert 0x10 in h._held_keys
    h.release_key("shift")
    assert 0x10 not in h._held_keys

    steps = acts.parse('hold ctrl\nrelease all\npress #4\nfocus #5\ntype #6 "hi"\ndone')
    assert [s.verb for s in steps] == ["hold", "release", "press_el", "focus_el", "type_el", "done"]
    assert steps[2].element == 4 and steps[3].element == 5 and steps[4].element == 6 and steps[4].text == "hi"


def test_type_aborts_on_user_key_takeover(monkeypatch):
    monkeypatch.setattr(inputs, "_send", lambda *items: None)
    count = [0]
    h = Hands(user_event_count=lambda: count[0])
    h.begin()

    orig_sleep = inputs.time.sleep

    def bump_after_first(_sec):
        count[0] += 1
        orig_sleep(0)

    monkeypatch.setattr(inputs.time, "sleep", bump_after_first)
    with pytest.raises(Takeover):
        h.type("abc", pace=0.001)


def test_input_monitor_filters_vesper_tag_and_detects_double_esc():
    killed = []
    mon = hook.InputMonitor(on_double_esc=lambda: killed.append(1))
    # Tagged Vesper input must be ignored
    mon.handle("key_down", hook.VK_ESCAPE, tagged=True, now=1.0)
    mon.handle("key_down", hook.VK_ESCAPE, tagged=True, now=1.1)
    assert mon.user_key_count == 0 and killed == []
    # User Esc x2 within 0.6s triggers kill callback
    mon.handle("key_down", hook.VK_ESCAPE, tagged=False, now=2.0)
    mon.handle("key_down", hook.VK_ESCAPE, tagged=False, now=2.2)
    mon.stop()  # another thread calls it; this waits until it has
    assert mon.user_key_count == 2 and killed == [1]

    # Hook struct parsing verifies VESPER_TAG check
    k_tagged = hook.KBDLLHOOKSTRUCT(vkCode=0x1B, scanCode=1, flags=0, time=0, dwExtraInfo=VESPER_TAG)
    assert hook.key_event(hook.WM_KEYDOWN, k_tagged) == ("key_down", 0x1B, True)


def test_norm1000_coordinate_mapping_and_same_line_breaker(monkeypatch):
    clicked = []
    full = Image.new("RGB", (1920, 1080), (0, 0, 0))
    win = N(hwnd=1, pid=9, exe="app.exe", title="App", rect=(0, 0, 1920, 1080), minimized=False)
    v = View(full.resize((1280, 720)), (0, 0), 1.5, win, [Element(1, "button", "Save", (100, 100, 200, 140))])

    actor = acts.Actor(
        N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None,
          click=lambda *a, **k: clicked.append(a), scroll=lambda *a, **k: None),
        N(last=v, look=lambda: v, uia=N(focused_password=lambda: False), still_there=lambda *a: True,
          thumb=lambda *a: Image.new("L", (48, 27), 0), settle=lambda *a: None),
        None,
        lambda: Settings(),
        lambda _r: True,
    )
    monkeypatch.setattr(acts.windows, "foreground", lambda: win)
    monkeypatch.setattr(acts.windows, "at", lambda x, y: 1)
    monkeypatch.setattr(acts.windows, "is_elevated", lambda pid: False)

    r = acts.Run(actor, "click center", v, coord_space="norm1000")
    assert r.do(acts.parse("click 500 500")[0])
    assert clicked == [(960, 540)]

    # Same-line loop breaker stops after SAME_LINE_LIMIT when screen stays quiet
    step = acts.parse("scroll down 2")[0]
    assert r.do(step) is True
    r._same_since = 0.0
    for _ in range(acts.SAME_LINE_LIMIT - 2):
        assert r.do(step) is True
    assert r.do(step) is False
    assert "repeated the same step" in r.report.problem


def test_live_accepts_done_marker():
    a = acts.Actor(
        N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None),
        N(last=None, settle=lambda *a: None, thumb=lambda *a: Image.new("L", (48, 27), 0)),
        None, lambda: Settings(), lambda _r: True,
    )
    said = []
    live = Live(a, "", None, said.append)
    live.feed("> done\nAll good.")
    more = live.finish()
    assert more is None and "All good." in "".join(said)


# -- 2. Speed engine: ChangeGate, adaptive_settle, first_press -------------
def test_change_gate_ignores_caret_and_detects_local_change():
    gate = ChangeGate(threshold=1.5, heartbeat_s=5.0)
    base = Image.new("RGB", (400, 300), (20, 20, 20))
    keep0, ch0, _ = gate.check(base, 0.0)
    assert keep0 and ch0

    # Identical frame -> skipped before heartbeat
    keep1, ch1, _ = gate.check(base.copy(), 0.2)
    assert not keep1 and not ch1

    # Caret-sized blink (2x20) -> ignored
    caret = base.copy()
    ImageDraw.Draw(caret).rectangle((50, 50, 51, 69), fill=(255, 255, 255))
    _, ch2, _ = gate.check(caret, 0.4)
    assert not ch2

    # Larger typed label / popup (60x20) -> detected locally even if mean < 1.5
    label = base.copy()
    ImageDraw.Draw(label).rectangle((50, 50, 110, 70), fill=(255, 255, 255))
    keep3, ch3, _ = gate.check(label, 0.6)
    assert keep3 and ch3 and gate.rect[2] >= 50


def test_adaptive_settle_ignores_pre_busy_rect():
    tick = [0]

    def grab():
        tick[0] += 1
        img = Image.new("L", (160, 90), 20)
        # Animated video region inside pre_busy_rects keeps changing every poll
        ImageDraw.Draw(img).rectangle((0, 0, 30, 30), fill=(tick[0] * 40) % 250)
        return img

    elapsed = adaptive_settle(
        grab,
        timeout=0.8,
        quiet=0.06,
        poll_s=0.01,
        pre_busy_rects=[[0, 0, 300, 300]],
        base_size=(1600, 900),
    )
    assert elapsed < 0.25


def test_first_press_guess_and_prefetch():
    els = [
        Element(1, "button", "Cancel", (0, 0, 50, 30)),
        Element(2, "button", "Send email", (60, 0, 150, 30)),
        Element(3, "field", "Send", (0, 40, 200, 70)),
    ]
    g = first_press.guess("please click send", els)
    assert g is not None and g.id == 2
    risk = first_press.prefetch_risk("open the window", els[:2])
    # "Send email" doesn't match "open the window" -> empty; if guessed, computes click_risk
    assert risk == {}
    risk2 = first_press.prefetch_risk("click email", els)
    assert 2 in risk2 and risk2[2] is not None  # "click email" didn't authorize sending


# -- 3. Redact, StreamGuard, Direct Providers & Brain ----------------------
def test_redact_and_stream_guard():
    msg = "Authorization: Bearer sk-secret-1234567890 and https://x?key=AIzaSyDummyKey12345678901234567890"
    cleaned = redact.scrub(msg, secrets=("my-custom-secret-token",))
    assert "sk-secret-1234567890" not in cleaned and "AIzaSyDummy" not in cleaned

    g = StreamGuard()
    assert g.feed(Delta("world", offset=6)) == ""
    assert g.feed(Delta("hello ", offset=0)) == "hello world"
    assert g.feed(Delta("hello ", offset=0)) == ""
    assert g.repeats == 1 and g.reordered == 1
    assert g.feed(Delta("hello world!", offset=0, attempt=1)) == "!"
    assert g.restarts == 1 and not g.diverged
    assert g.feed(Delta("other", offset=0, attempt=2)) == ""
    assert g.diverged is not None


def _sse_response(events: list[dict], status: int = 200) -> httpx.Response:
    body = "".join(f"data: {json.dumps(ev)}\n\n" for ev in events) + "data: [DONE]\n\n"
    return httpx.Response(status, content=body.encode("utf-8"), headers={"content-type": "text/event-stream"})


def test_direct_providers_stream_and_retries(monkeypatch):
    from vesper.providers import _http

    calls = {"gem": 0, "or": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/responses" in url:
            return _sse_response([
                {"type": "response.output_text.delta", "delta": "> click 10 20\n"},
                {"type": "response.completed", "response": {"usage": {"input_tokens": 30, "output_tokens": 4}}},
            ])
        if "generativelanguage" in url:
            calls["gem"] += 1
            if calls["gem"] == 1:
                return httpx.Response(400, json={"error": {"message": "thinkingConfig is not supported"}})
            return _sse_response([
                {"candidates": [{"content": {"parts": [{"text": "> click 500 500\n"}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "Done."}]}, "finishReason": "STOP"}],
                 "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 8}},
            ])
        if "openrouter" in url:
            calls["or"] += 1
            if calls["or"] == 1:
                return httpx.Response(400, json={"error": {"message": "Reasoning is mandatory for this model"}})
            return _sse_response([
                {"choices": [{"delta": {"content": "Hi"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 50, "completion_tokens": 2}},
            ])
        if "anthropic" in url:
            return _sse_response([
                {"type": "message_start", "message": {"usage": {"input_tokens": 40}}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
                {"type": "message_stop"},
            ])
        if "deepseek" in url:
            body = json.loads(request.content.decode("utf-8"))
            assert body.get("thinking") == {"type": "disabled"}
            return _sse_response([{"choices": [{"delta": {"content": "> click 250 500"}}]}])
        return _sse_response([{"choices": [{"delta": {"content": "OK"}}]}])

    async def go():
        transport = httpx.MockTransport(handler)
        loop = asyncio.get_running_loop()
        for u in ("https://api.openai.com/v1", "https://generativelanguage.googleapis.com/v1beta",
                  "https://openrouter.ai/api/v1", "https://api.anthropic.com/v1",
                  "https://api.deepseek.com/v1", "https://ai-gateway.vercel.sh/v1",
                  "http://127.0.0.1:11434/v1"):
            _http._clients[u] = (loop, httpx.AsyncClient(transport=transport))

        oar = OpenAIResponses("gpt-6-luna", api_key="sk-test-oa")
        assert "".join([c async for c in oar.stream([Message("user", "hi")], images=[ImageFrame(b"jpg")])]) == "> click 10 20\n"
        assert oar.coordinate_space == "pixels" and oar.timing.input_tokens == 30

        gem = GeminiProvider("gemini-2.5-flash", "AIzaFakeKeyForTest1234567890", "https://generativelanguage.googleapis.com/v1beta")
        assert "".join([c async for c in gem.stream([Message("user", "click")], images=[ImageFrame(b"jpg")])]) == "> click 500 500\nDone."
        assert gem.timing.input_tokens == 120 and gem.coordinate_space == "norm1000"

        orp = OpenRouterProvider("google/gemini-3.8-flash", "sk-or-test-key", "https://openrouter.ai/api/v1")
        assert "".join([c async for c in orp.stream([Message("user", "hi")])]) == "Hi"
        assert orp.reasoning_required is True

        ant = AnthropicProvider("claude-haiku-5-5", "sk-ant-test-key", "https://api.anthropic.com/v1")
        assert "".join([c async for c in ant.stream([Message("system", "sys"), Message("user", "hi")])]) == "Hello"

        ds = DeepSeekProvider("deepseek-flash", "sk-ds-test-key", "https://api.deepseek.com/v1")
        assert ds.coordinate_space == "norm1000"
        assert "".join([c async for c in ds.stream([Message("user", "hi")])]) == "> click 250 500"

        vc = VercelProvider("google/gemini-2.5-flash", "vck-test-key")
        assert "".join([c async for c in vc.stream([Message("user", "hi")])]) == "OK"

        loc = OpenAICompatibleProvider("qwen3-vl:8b", "ollama", "http://127.0.0.1:11434/v1", vendor="ollama", require_key=False)
        assert loc.coordinate_space == "norm1000"
        assert "".join([c async for c in loc.stream([Message("user", "hi")])]) == "OK"

        fk = FakeProvider("demo", script="Demo hi\n> done\n")
        assert "".join([c async for c in fk.stream([Message("user", "hi")])]) == "Demo hi\n> done\n"
        _http._clients.clear()

    asyncio.run(go())


def test_first_model_and_chatgpt_codex_lockdown(tmp_path, monkeypatch):
    # first_model priority matches Freefall: openai/openrouter -> chatgpt -> other API keys -> ollama -> fake:demo
    assert first_model.pick(lambda v: v == "gemini", lambda: True, lambda: ["qwen3-vl:4b-instruct"]) == "chatgpt:default"
    assert first_model.pick(lambda v: v == "openrouter", lambda: True, lambda: []) == "openrouter:anthropic/claude-haiku-5.5"
    assert first_model.pick(lambda v: False, lambda: False, lambda: ["qwen3-vl:8b"]) == "ollama:qwen3-vl:8b"
    assert first_model.pick(lambda v: False, lambda: False, lambda: []) == "fake:demo"

    # Codex CLI discovery on Windows ignores relative PATH and finds %APPDATA%\npm\codex.cmd
    npm_dir = tmp_path / "AppData" / "Roaming" / "npm"
    npm_dir.mkdir(parents=True)
    codex_cmd = npm_dir / "codex.cmd"
    codex_cmd.write_text("@echo off\n", encoding="utf-8")
    assert chatgpt.find_codex(env={"PATH": ".\\relative"}, home=tmp_path) == str(codex_cmd)

    # launch_argv enforces shell_tool disabled and web_search="disabled" and disables MCP servers
    monkeypatch.setattr(chatgpt, "_run", lambda argv, env, cwd: (
        (0, "shell_tool  disabled\nunified_exec  disabled\n") if argv[1] == "features"
        else (0, json.dumps([{"name": "github"}]))
    ))
    argv = chatgpt.launch_argv(str(codex_cmd), {}, str(tmp_path))
    assert argv[:2] == [str(codex_cmd), "app-server"]
    assert "--disable" in argv and "shell_tool" in argv
    assert 'web_search="disabled"' in argv and "mcp_servers.github.enabled=false" in argv


def test_brain_direct_multi_round_and_picture_shows(tmp_path):
    from vesper.providers import _http

    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        rounds["n"] += 1
        if rounds["n"] == 1:
            return _sse_response([
                {"type": "response.output_text.delta", "delta": "> click 100 100\n> look"},
                {"type": "response.completed"},
            ])
        if rounds["n"] == 2:
            return _sse_response([
                {"type": "response.output_text.delta", "delta": "Clicked it."},
                {"type": "response.completed"},
            ])
        return _sse_response([
            {"type": "response.output_text.delta", "delta": "yes"},
            {"type": "response.completed"},
        ])

    async def go():
        st = Store(tmp_path)
        st.update({"provider": "openai", "model": "gpt-4.1-mini", "api_key": "sk-test-openai-key",
                   "base_url": "https://api.openai.com/v1"}, by_user=True)
        host = N(store=st, stopping=False, spawn=lambda c: None)
        b = Brain(host)
        b._ensure_provider()
        assert b.coord_space == "pixels" and b.model == "openai:gpt-4.1-mini"
        _http._clients["https://api.openai.com/v1"] = (asyncio.get_running_loop(), httpx.AsyncClient(transport=httpx.MockTransport(handler)))

        seen = []
        step = [0]

        async def after(_complete):
            step[0] += 1
            return ("<result>ok</result>", [b"img2"]) if step[0] == 1 else None

        reply = await b.ask("click ok", "click ok", [b"img1"], seen.append, after=after)
        assert "> click 100 100" in reply and "Clicked it." in reply
        assert await b.picture_shows(Image.new("RGB", (20, 20), (0, 255, 0)), "is green") is True
        _http._clients.clear()

    asyncio.run(go())


def test_settings_validation_and_prompt_grid(tmp_path):
    s = Settings()
    assert s.provider == "auto" and s.assistant_name == "Vesper" and s.input_mode == "coexist" and s.problems() == []
    st = Store(tmp_path)
    assert st.update({"provider": "invalid_vendor"}, by_user=True)
    assert st.update({"input_mode": "background"}, by_user=True) == []
    assert st.update({"api_key": "sk-blocked"})  # model cannot change api_key

    txt = prompt.screen_text(None, [], coord_space="norm1000")
    assert txt == "(no screen available)"
    full = Image.new("RGB", (1920, 1080), (0, 0, 0))
    win = N(hwnd=1, pid=9, exe="app.exe", title="App", rect=(0, 0, 1920, 1080), minimized=False)
    v = View(full.resize((1280, 720)), (0, 0), 1.5, win, [])
    stxt = prompt.screen_text(v, [], coord_space="norm1000")
    assert "0..1000 normalized grid" in stxt
