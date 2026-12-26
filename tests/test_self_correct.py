"""Cross-site reflex generalization, closed-loop self-correction, and Skydive-grade streaming tests."""

from __future__ import annotations

import asyncio
import concurrent.futures
import time
from types import SimpleNamespace as N

import numpy as np
import pytest
from PIL import Image, ImageDraw
from arcade import (
    H,
    W,
    DarkModeAimWeb,
    GenericFlashReaction,
    GridCanvasAim,
    PopupInterruptedAim,
    SmallCircleReaction,
    ThemeShiftAim,
    World,
)

from vesper import acts, demo, instant, live
from vesper.app import Ask
from vesper.games.play import GameError, Gamer, Spec, detect_play_region
from vesper.win.screen import Element, View


@pytest.fixture(autouse=True)
def no_hooks(monkeypatch):
    monkeypatch.setattr(
        demo,
        "Listener",
        type("L", (), {"__init__": lambda s, *a: None, "start": lambda s: None, "stop": lambda s: None}),
    )


def ocr_find_text(a: np.ndarray, wanted: str) -> tuple[int, int] | None:
    """Fast deterministic OCR stand-in for tests using RapidOCR/pytesseract-free pixel matching or exact known labels."""
    from rapidfuzz import fuzz
    from vesper.win.reading import Reader
    from vesper.win.windows import fold

    if not hasattr(ocr_find_text, "_reader"):
        ocr_find_text._reader = Reader()
    for text, (x0, y0, x1, y1) in ocr_find_text._reader.read(Image.fromarray(a.copy())):
        if fuzz.ratio(fold(text), fold(wanted)) >= 80:
            return (x0 + x1) // 2, (y0 + y1) // 2
    return None


def make_gamer(world, find_text=ocr_find_text):
    return Gamer(world, lambda: None, lambda: 0, world.grabber, find_text=find_text)


# -- 1. Cross-site Aim Trainer & adaptive perception -------------------------
def test_dark_mode_aim_web_generalization():
    w = DarkModeAimWeb(total=15)
    box = detect_play_region((0, 0, W, H), w.grabber())
    assert box[1] >= 20 and box[2] <= 640  # navbar and right sidebar trimmed
    g = make_gamer(w, find_text=lambda a, t: None)
    r = g.play(Spec("targets", box, seconds=8))
    assert w.hits == 15
    assert w.hud_clicks == 0
    assert r.notes["hits"] == 15


def test_grid_canvas_aim_clicks_start_and_hits_moving_targets():
    w = GridCanvasAim()
    g = make_gamer(w)
    r = g.play(Spec("targets", (0, 0, W, H), colour="orange", avoid="green", seconds=3.5))
    assert w.started is True
    assert w.hits >= 10
    assert w.wrong == 0
    assert r.notes["hits"] >= 10


def test_theme_shift_aim_auto_recalibrates():
    w = ThemeShiftAim(total=12)
    g = make_gamer(w, find_text=lambda a, t: None)
    r = g.play(Spec("targets", (0, 0, W, H), seconds=8))
    assert w.hits == 12
    assert r.notes["hits"] == 12


def test_popup_interrupted_aim_raises_diagnostic_error():
    w = PopupInterruptedAim()
    g = make_gamer(w, find_text=lambda a, t: None)
    with pytest.raises(GameError, match="popup|overlay|had no effect"):
        g.play(Spec("targets", (0, 0, W, H), seconds=8))
    assert w.hits == 3


# -- 2. Universal Reaction Websites (non-green flash, small circle, errors) --
def test_generic_flash_reaction_dark_to_white_3_rounds():
    w = GenericFlashReaction(rounds=3)
    g = make_gamer(w)
    r = g.play(Spec("reaction", (0, 0, W, H), count=5, seconds=6))
    assert r.over is True
    assert w.round == 3
    assert w.early_clicks == 0
    assert r.notes["rounds"] == 3


def test_small_central_circle_reaction_with_start_button():
    w = SmallCircleReaction(rounds=3)
    g = make_gamer(w)
    r = g.play(Spec("reaction", (0, 0, W, H), colour="green", avoid="red", count=3, seconds=6))
    assert r.over is True
    assert w.round == 3
    assert w.early_clicks == 0


def test_unresponsive_reaction_page_raises_error_instead_of_fake_done():
    class StaticPage(World):
        def clicked(self, x, y, t):
            pass

        def draw(self, t):
            return Image.new("RGB", (W, H), "#334155")

    w = StaticPage()
    g = make_gamer(w, find_text=lambda a, t: None)
    with pytest.raises(GameError, match="no reaction signal appeared"):
        g.play(Spec("reaction", (0, 0, W, H), count=3, seconds=5))


# -- 3. Closed-loop desktop self-verification & error recovery ---------------
def test_live_unexpected_modal_halts_remaining_steps_and_requests_look(monkeypatch):
    done = []
    fg = [N(hwnd=1, title="Notepad")]

    class FakeEyes:
        def thumb(self, _sz):
            return Image.new("L", (48, 27), 10)

        def settle(self, *_a):
            pass

        def look(self):
            return View(Image.new("RGB", (800, 600), "white"), (0, 0), 1, None, [])

    def fake_one(s, v, said):
        done.append(s.line)
        if s.verb == "click":
            fg[0] = N(hwnd=2, title="Warning - Unsaved Changes")
        return ""

    actor = N(
        settings=lambda: N(mode="act"),
        hands=N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None),
        _one=fake_one,
        hit="",
        eyes=FakeEyes(),
    )
    monkeypatch.setattr(live, "_front_window", lambda: fg[0])

    lv = live.Live(actor, "save and type", None, lambda _t: None)
    lv.feed("> click 100 100\n> type \"secret\"\n> press enter\n")
    again = lv.finish(True)
    assert done == ["click 100 100"]  # steps 2 and 3 halted immediately
    assert again is not None
    assert "unexpected dialog" in again.report
    assert len(again.pictures) >= 1


def test_live_near_zero_change_click_triggers_self_verification():
    img1 = Image.new("L", (480, 270), 100)
    img2 = img1.copy()
    img2.putpixel((5, 5), 105)  # tiny cursor-blink pixel delta (< 0.0001)
    thumbs = [img1, img2]

    class FakeEyes:
        def thumb(self, _sz):
            return thumbs.pop(0)

        def settle(self, *_a):
            pass

        def look(self):
            return View(Image.new("RGB", (800, 600), "white"), (0, 0), 1, None, [])

    actor = N(
        settings=lambda: N(mode="act"),
        hands=N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None),
        _one=lambda s, v, said: "",
        hit="button",
        eyes=FakeEyes(),
    )
    lv = live.Live(actor, "click button", None, lambda _t: None)
    lv.feed("> click 200 200\n")
    again = lv.finish(True)
    assert again is not None
    assert "nothing on the screen changed" in again.report


def test_actor_found_again_self_heals_shifted_element():
    old = Element(1, "button", "Export", (100, 100, 180, 130), True, False, False)
    # Shifted 35px right and lowercased, plus a distant duplicate
    near = Element(2, "button", "export", (135, 105, 215, 135), True, False, False)
    far = Element(3, "button", "export", (600, 500, 680, 530), True, False, False)

    actor = acts.Actor.__new__(acts.Actor)
    actor.eyes = N(look=lambda: View(Image.new("RGB", (800, 600)), (0, 0), 1, None, [near, far]))
    got = actor._found_again(old)
    assert got.id == 2


# -- 4. Mid-sentence streaming invalidation, scroll, and rapid queueing ------
def test_mid_sentence_open_invalidates_stale_view_and_queues_fast_followups(tmp_path):
    from test_flow import host, run
    from vesper.voice.ears import Heard

    async def go():
        h, _ = host(tmp_path)
        opened = []
        h.apps = N(match=lambda q: "Microsoft Edge" if "edge" in q.lower() else None)
        h.actor._open = lambda name: opened.append(name)
        h.pointer = N(find=lambda *a: [], rests=[], refresh=lambda: None)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        h._early_done, h._early_keys = [], set()
        h.view_job = "stale-pre-open-screenshot"
        h._look_early = lambda: None
        h.brain.go.set()

        h._on_speech_start()
        h._on_partial("mở microsoft edge lên để vào")
        h.pool.shutdown(wait=True)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        assert opened == ["Microsoft Edge"]
        assert h.view_job is None  # stale desktop view cleared!

        # 3 rapid sentences back to back while brain is busy
        h.brain.go.clear()
        f1 = asyncio.ensure_future(h.handle("mở microsoft edge lên để vào trang A", "vi", early_done=["opened Microsoft Edge"], early_keys={"open:[('name', 'Microsoft Edge')]"}))
        await asyncio.sleep(0.05)
        await h.handle("copy mục C", "vi")
        await h.handle("rồi qua trang B paste lại", "vi")
        assert [a.text for a in h.todo] == ["copy mục C", "rồi qua trang B paste lại"]
        h.brain.go.set()
        await f1
        assert [s for s, _ in h.brain.asked] == [
            "mở microsoft edge lên để vào trang A",
            "copy mục C",
            "rồi qua trang B paste lại",
        ]

    run(go())


def test_early_prefix_scroll_and_generic_reaction():
    s1 = instant.early_prefix("cuộn xuống rồi đọc trang này", lambda q: None)
    assert s1 is not None and s1.action == "scroll" and s1.args["notches"] > 0

    g_generic = instant.game("làm bài test phản xạ")
    assert g_generic == {"game": "reaction"}

    g_green = instant.game("bấm khi xanh")
    assert g_green == {"game": "reaction", "colour": "green"}


def test_game_error_wakes_brain_for_self_recovery(tmp_path):
    from test_flow import host, run

    async def go():
        h, _ = host(tmp_path)
        h.gamer = N(play=lambda *a: (_ for _ in ()).throw(GameError("stopped after 3 hits: popup blocking")))
        h.brain.go.set()
        await h._game({"game": "targets", "box": (0, 0, 800, 600)})
        assert len(h.todo) == 1
        assert h.todo[0].kind == "report"
        assert "popup blocking" in h.todo[0].text

    run(go())
