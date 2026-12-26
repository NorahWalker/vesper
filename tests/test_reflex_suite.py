"""Comprehensive stress tests for Vesper's reflex engine, Midnight Sapphire virtual cursor, mouse coexistence, and intent discrimination."""

from __future__ import annotations

import os
import threading
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw
from arcade import H, W, HumanBenchmarkAim, Range, ReactionTest, RespawnRange

from vesper import addressed, demo, instant, tools
from vesper.games import play
from vesper.games.play import Gamer, Spec, find_hero_banner, find_reaction_area
from vesper.win import inputs
from vesper.win.inputs import Hands, Stopped, Takeover


@pytest.fixture(autouse=True)
def no_hooks(monkeypatch):
    monkeypatch.setattr(
        demo,
        "Listener",
        type("L", (), {"__init__": lambda s, *a: None, "start": lambda s: None, "stop": lambda s: None}),
    )


def run_game(world, game, more=lambda: True, **k):
    g = Gamer(world, lambda: None, lambda: 0, world.grabber)
    return g.play(Spec(game, (0, 0, W, H), **k), more), g


# -- 1. Reaction time reflex tests -------------------------------------------
def test_reaction_5_rounds_completes_cleanly():
    w = ReactionTest(rounds=5, delays=[0.12, 0.14, 0.10, 0.15, 0.11])
    r, _ = run_game(w, "reaction", count=5, seconds=10)
    assert r.over is True
    assert w.round == 5
    assert w.early_clicks == 0
    assert len(r.notes["times_ms"]) == 5
    assert sum(r.notes["times_ms"]) / 5 < 80.0


def test_reaction_long_wait_never_clicks_early():
    w = ReactionTest(rounds=2, delays=[0.85, 0.90])
    r, _ = run_game(w, "reaction", count=2, seconds=8)
    assert w.round == 2
    assert w.early_clicks == 0


def test_reaction_custom_trigger_colour():
    w = ReactionTest(rounds=3, delays=[0.10, 0.12, 0.10], trigger_hex="#f4d35e")
    r, _ = run_game(w, "reaction", colour="yellow", count=3, seconds=6)
    assert w.round == 3
    assert w.early_clicks == 0


def test_reaction_recovers_from_too_soon():
    w = ReactionTest(rounds=3, delays=[0.12, 0.12, 0.12], force_too_soon_once=True)
    r, _ = run_game(w, "reaction", count=3, seconds=8)
    assert w.round == 3
    assert len(r.notes["times_ms"]) == 3


def test_find_reaction_area_detects_hero_banner():
    img = Image.new("RGB", (1000, 700), "#ffffff")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1000, 50), fill="#f0f2f5")       # navbar
    d.rectangle((0, 50, 1000, 460), fill="#2b87d1")     # colored hero banner
    arr = np.asarray(img)
    box = find_reaction_area((0, 0, 1000, 700), lambda _b: arr)
    assert box[1] >= 25 and box[3] <= 500
    assert (box[1] + box[3]) // 2 in range(180, 340)


# -- 2. Aim trainer & moving targets stress tests ----------------------------
def test_aim_trainer_30_sequential_targets():
    spots = [(150 + (i * 73) % 500, 120 + (i * 59) % 360) for i in range(30)]
    w = RespawnRange(spots)
    r, _ = run_game(w, "targets", colour="red", count=30, seconds=10)
    assert w.hits == 30
    assert r.notes["clicks"] == 30


def test_aim_trainer_same_spot_respawn():
    # Consecutive targets at the exact same coordinates must not get locked out by dead-spot cooldown
    spots = [(400, 300)] * 12 + [(250, 220)] * 8
    w = RespawnRange(spots)
    r, _ = run_game(w, "targets", colour="red", count=20, seconds=8)
    assert w.hits == 20


def test_moving_targets_with_decoys_400px():
    w = Range(live=3, speed=400, decoys=2)
    run_game(w, "targets", colour="red", seconds=3.5)
    assert w.hits >= 18
    assert w.wrong == 0


# -- 3. Virtual cursor & mouse coexistence -----------------------------------
def test_hands_coexist_mode_does_not_move_os_cursor_on_move_and_no_takeover(monkeypatch):
    os_pos = [100, 100]
    sent = []
    events = []

    monkeypatch.setattr(inputs, "cursor", lambda: (os_pos[0], os_pos[1]))
    monkeypatch.setattr(inputs, "virtual_screen", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(inputs, "_send", lambda *items: sent.append(len(items)))
    monkeypatch.setattr(Hands, "_jump_raw", lambda self, x, y: os_pos.__setitem__(0, int(x)) or os_pos.__setitem__(1, int(y)))

    h = Hands(coexist=lambda: True, on_cursor=lambda x, y, s: events.append((x, y, s)))
    h.begin()
    h.move(500, 400, duration=0.02)
    # Physical OS cursor must remain untouched during move()
    assert tuple(os_pos) == (100, 100)
    assert any(s == "move" for _, _, s in events)

    # User moves physical mouse wildly -> must NOT raise Takeover when coexist=True
    os_pos[:] = [900, 800]
    h.check()

    # Atomic click warps to target, clicks, and restores user's OS cursor back to (900, 800)
    h.click(640, 360)
    assert tuple(os_pos) == (900, 800)
    assert any(x == 640 and y == 360 and s == "click" for x, y, s in events)


def test_hands_non_coexist_still_raises_takeover(monkeypatch):
    os_pos = [100, 100]
    monkeypatch.setattr(inputs, "cursor", lambda: (os_pos[0], os_pos[1]))
    monkeypatch.setattr(inputs, "virtual_screen", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(inputs, "_send", lambda *items: None)

    h = Hands(coexist=lambda: False)
    h.begin()
    h._jump(300, 300)
    os_pos[:] = [600, 600]
    with pytest.raises(Takeover):
        h.check()


def test_guard_coexist_ignores_mouse_move_but_respects_stop():
    h = Hands(coexist=lambda: True)
    g = demo.Guard(h, lambda: None, lambda: 0, coexist=lambda: True)
    g._user(time.perf_counter(), "move", 200, 200, 0, 0)
    assert g.taken is False
    g._user(time.perf_counter(), "wheel", 120, 0, 0, 0)
    assert g.taken is False
    h.stop()
    with pytest.raises(Stopped):
        g._check()


def test_cursor_overlay_smoke():
    if os.name != "nt":
        return
    from PySide6.QtWidgets import QApplication
    from vesper.cursor import CursorOverlay

    app = QApplication.instance() or QApplication([])
    c = CursorOverlay()
    c.at(320, 240, "move")
    c.at(340, 260, "click")
    assert c.isVisible()
    c.at(0, 0, "hide")
    assert not c.isVisible()
    c.close()


# -- 4. Addressed-speech & task discrimination stress suite ------------------
@pytest.mark.parametrize("said,around,want", [
    # Directed to Vesper (tasks, reflex tests, direct questions, follow-ups)
    ("làm bài test phản xạ giúp tôi", {}, "vesper"),
    ("test aim trainer đi", {}, "vesper"),
    ("click when it turns green", {}, "vesper"),
    ("mấy giờ rồi", {}, "vesper"),
    ("tính giùm 125 nhân 8", {}, "vesper"),
    ("cảm ơn nhé", {"quiet_s": 5}, "vesper"),
    ("sai rồi, bấm lại đi", {"quiet_s": 6}, "vesper"),
    ("chưa xong mà, bấm tiếp đi", {"quiet_s": 8}, "vesper"),
    ("sao nó báo lỗi hoài vậy", {}, "unsure"),  # goes to brain to inspect screen
    # Not for Vesper (third-person about Vesper, bystanders, calls, self-talk)
    ("con Vesper này hay ghê", {}, "other"),
    ("Vesper nó bị chậm rồi", {}, "other"),
    ("cái AI này nghe được tiếng Việt đó", {}, "other"),
    ("bắn nó đi bắn nó đi", {}, "other"),
    ("cứu tao với bro", {}, "other"),
    ("vợ ơi lấy giùm anh cốc nước", {}, "other"),
    ("alo tí tao gọi lại nha", {}, "other"),
    ("một hai ba bốn thử mic", {}, "other"),
    ("hello guys welcome back", {}, "other"),
    ("đau lưng quá", {"quiet_s": 120}, "other"),
    ("để tôi nghĩ đã", {"quiet_s": 120}, "other"),
])
def test_addressed_discrimination_suite(said, around, want):
    who, _ = addressed.judge(said, addressed.calls(said), addressed.Heard(**around))
    assert who == want


# -- 5. Instant commands & local watch fast-path -----------------------------
@pytest.mark.parametrize("said,expected_game", [
    ("chơi 2048 nhanh đi", "2048"),
    ("play two thousand forty-eight", "2048"),
    ("làm bài test phản xạ", "reaction"),
    ("do the reaction time test", "reaction"),
    ("chơi aim trainer đi", "targets"),
    ("làm sequence memory", "sequence"),
    ("chơi chimp test", "numbers"),
])
def test_instant_game_phrases(said, expected_game):
    got = instant.game(said)
    assert got is not None and got["game"] == expected_game


@pytest.mark.parametrize("said,action,key_or_val", [
    ("snap left", "press", "win+left"),
    ("chia cửa sổ sang phải", "press", "win+right"),
    ("chụp màn hình", "press", "win+shift+s"),
    ("ẩn chuột vesper", "cursor", False),
    ("show vesper cursor", "cursor", True),
])
def test_instant_desktop_and_cursor_commands(said, action, key_or_val):
    got = instant.match(said)
    assert got is not None and got.action == action
    val = got.args.get("keys") if action == "press" else got.args.get("value")
    assert val == key_or_val


def test_local_watch_color_fast_path():
    assert tools._local_color_condition("the screen turns green") == "green"
    assert tools._local_color_condition("khi nào chuyển sang đỏ") == "red"
    assert tools._local_color_condition("the export progress window is gone") is None


# -- 6. Human Benchmark Aim Trainer replica & mid-sentence streaming ----------
def test_human_benchmark_aim_trainer_30_of_30():
    w = HumanBenchmarkAim(30)
    grab = w.grabber()
    box = find_hero_banner((0, 0, W, H), grab)
    assert box[1] >= 20  # navbar excluded
    g = Gamer(w, lambda: None, lambda: 0, w.grabber)
    r = g.play(Spec("targets", box, seconds=12))
    assert w.hits == 30
    assert w.remaining == 0
    assert w.chrome_clicks == 0
    assert r.notes["clicks"] == 30


def test_early_prefix_mid_sentence_extraction():
    apps = {"microsoft edge": "Microsoft Edge", "chrome": "Google Chrome", "premiere": "Adobe Premiere Pro"}
    match = lambda q: apps.get(q.lower())  # noqa: E731

    e1 = instant.early_prefix("mở microsoft edge lên để vào trang A copy mục C rồi qua trang B paste lại", match)
    assert e1 is not None and e1.action == "open" and e1.args["name"] == "Microsoft Edge"

    e2 = instant.early_prefix("open chrome and search for weather", match)
    assert e2 is not None and e2.action == "open" and e2.args["name"] == "Google Chrome"

    e3 = instant.early_prefix("chuyển sang premiere rồi cắt đoạn đầu", match)
    assert e3 is not None and e3.action == "open" and e3.args["name"] == "Adobe Premiere Pro"

    e4 = instant.early_prefix("dừng lại ngay đừng bấm nữa", match)
    assert e4 is not None and e4.action == "stop"

    # Unfinished app name or destructive text must NOT trigger early
    assert instant.early_prefix("mở", match) is None
    assert instant.early_prefix("xóa hết file này đi", match) is None


def test_mid_sentence_executes_before_finish_and_remembers_rest(tmp_path):
    import asyncio
    import concurrent.futures
    from test_flow import N, host, run
    from vesper.voice.ears import Heard

    async def go():
        h, _ = host(tmp_path)
        opened = []
        h.apps = N(match=lambda q: "Microsoft Edge" if "edge" in q.lower() else None)
        h.actor._open = lambda name: opened.append(name)
        h.pointer = N(find=lambda *a: [], rests=[], refresh=lambda: None)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        h._early_done, h._early_keys = [], set()
        h.brain.go.set()

        # Simulate mid-sentence partial transcription while user is still talking
        h._on_speech_start()
        h._on_partial("mở microsoft edge lên để vào")
        h.pool.shutdown(wait=True)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        assert opened == ["Microsoft Edge"]

        # User finishes speaking the full multi-step sentence
        h.heard(Heard("mở microsoft edge lên để vào trang A copy mục C rồi qua trang B paste lại", "vi", 3.5, 0.1))
        await asyncio.sleep(0.15)
        h.pool.shutdown(wait=True)

        # Edge was NOT opened twice, and the rest of the sentence reached the brain with the early-done hint
        assert opened == ["Microsoft Edge"]
        assert len(h.brain.asked) == 1
        assert "Already done mid-speech" in h.brain.asked[0][1]
        assert "copy mục C" in h.brain.asked[0][0]

    run(go())


def test_mid_sentence_only_open_does_not_duplicate(tmp_path):
    import asyncio
    import concurrent.futures
    from test_flow import N, host, run
    from vesper.voice.ears import Heard

    async def go():
        h, _ = host(tmp_path)
        opened = []
        h.apps = N(match=lambda q: "Microsoft Edge" if "edge" in q.lower() else None)
        h.actor._open = lambda name: opened.append(name)
        h.pointer = N(find=lambda *a: [], rests=[], refresh=lambda: None)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        h._early_done, h._early_keys = [], set()
        h.brain.go.set()

        h._on_speech_start()
        h._on_partial("mở microsoft edge lên")
        h.pool.shutdown(wait=True)
        h.pool = concurrent.futures.ThreadPoolExecutor(1)
        assert opened == ["Microsoft Edge"]

        h.heard(Heard("mở microsoft edge lên", "vi", 1.2, 0.1))
        await asyncio.sleep(0.1)
        h.pool.shutdown(wait=True)
        assert opened == ["Microsoft Edge"]
        assert h.brain.asked == []

    run(go())

