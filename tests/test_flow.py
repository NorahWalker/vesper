"""Requests waiting for their turn, and watching the user to repeat what they did."""
import ast
import asyncio
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace as N

import numpy as np
import pytest

from vesper.ink import Ink
from vesper import demo, instant
from vesper.config import Settings
from vesper.voice import tts
from vesper.win.inputs import Hands, Stopped, Takeover


# -- phrases -------------------------------------------------------------
@pytest.mark.parametrize("said,fresh,action,args", [
    ("nhìn tôi thao tác rồi lát nữa thực hiện theo", False, "watch", {"then": None}), ("Nhìn mình làm nhé", False, "watch", {"then": None}),
    ("nhìn tôi làm rồi lặp lại 5 lần", False, "watch", {"then": 5}), ("Watch me, then do it 10 times.", False, "watch", {"then": 10}),
    ("watch me, then do it twice", False, "watch", {"then": 2}), ("nhìn tôi làm rồi làm theo luôn", False, "watch", {"then": 1}),
    ("nhìn tôi làm rồi làm lại hai lần", False, "watch", {"then": 2}), ("do that once more", True, "again", {"times": 1}),
    ("do it at once", False, None, None), ("Do it twice", True, "again", {"times": 2}),
    ("Làm theo đi", False, "again", {"times": 1}), ("do what I did 3 times", False, "again", {"times": 3}),
    ("làm lại 5 lần", True, "again", {"times": 5}), ("lặp lại liên tục cho tới khi tôi bảo dừng", True, "again", {"times": 0}),
    ("Do it again.", True, "again", {"times": 1}), ("keep doing it until I say stop", True, "again", {"times": 0}),
    # not about a recording
    ("làm lại 5 lần", False, None, None), ("làm lại", False, None, None), ("xem tôi làm đúng chưa", False, None, None),
    ("làm lại cái slide 3", True, None, None), ("play music", True, None, None), ("Watch the video and tell me", True, None, None),
])
def test_demo_phrases(said, fresh, action, args):
    got = instant.demo(said, fresh)
    assert (got.action, got.args) == (action, args) if action else got is None


@pytest.mark.parametrize("said,tail", [("xong rồi", ""), ("That's it.", ""), ("Xong rồi, làm lại 5 lần đi", "làm lại 5 lần đi"),
                                       ("chỗ này bấm vào đây", None), ("xong chỗ này thì qua đây", None)])
def test_finished_showing(said, tail):
    assert instant.finished(said) == tail


@pytest.mark.parametrize("said,yes", [("khoan, mở file khác đi", True), ("No, the other one", True), ("đừng mở Chrome", True), ("make it red instead", True),
                                      ("dùng màu đỏ đi", False), ("wait until the render finishes", False), ("rồi mở nhạc lên", False), ("note this down", False)])
def test_corrections(said, yes):
    assert instant.changes_mind(said) is yes


# -- the queue -----------------------------------------------------------
class Mind:
    def __init__(self):
        self.asked, self.turn_id, self.busy, self.go, self.recent, self.talks = [], 0, False, asyncio.Event(), [], True
        self.words = "Sure. "

    async def ask(self, said, full, pictures, on_text, on_tool, begin, on_hard, after):
        self.busy = True
        begin()
        self.asked.append((said, full))
        if self.talks:
            on_text(self.words)
        await self.go.wait()
        await after(True)
        self.busy = False

    async def interrupt(self):
        self.turn_id += 1
        self.go.set()

    async def after_turn(self):
        pass


def host(tmp_path):
    from vesper.app import Host
    h, seen = Host.__new__(Host), []
    h.store = N(settings=Settings(), folder=tmp_path)
    h.ui = type("Ui", (), {"__getattr__": lambda s, name: N(emit=lambda *a: seen.append((name, *a)))})()
    h.voice = N(player=N(quieter=True), busy=False, first_audio_at=None, interrupt=lambda: seen.append(("hushed",)), flush=lambda: None,
                feed=lambda t: None, say=lambda t: seen.append(("said", t)))
    h.brain, h.ears, h.hands = Mind(), N(on=True, recording=False, hearing_more=False), N(stop=lambda: seen.append(("hands stop",)))
    h.actor, h.jobs = N(typed_since_ask=False, marks={}, settings=lambda: Settings()), N(items={})
    h.places, h.live, h.did, h.hidden = N(find=lambda *a: (None, []), latest=lambda *a: []), None, "", False
    h.recorder, h.shelf, h.player = N(on=False), demo.Shelf(tmp_path), None
    h._confirm, h.last_reply, h.last_said, h.replied_at, h.demo_at, h.t_end = None, "", "", 0.0, 0.0, 0.0
    h.current, h.brain.go = None, asyncio.Event()
    h.todo, h.working, h.playing, h.stopping, h._line, h.then = deque(), False, False, False, "", None
    h.ink, h.inked, h.keys_until, h.dictating, h.following, h.talk = Ink(), False, 0.0, False, "", []
    h.focus_log, h.overheard = N(text=lambda: ""), deque(maxlen=5)
    h._demo_lock = threading.Lock()
    h.apps = N(match=lambda n: None)
    h._early_done, h._early_keys = [], set()
    h.view_job, h.view_at = None, 0.0
    h._look_early = lambda: None
    h.ring = None
    h.hook = N(user_key_count=0, user_mouse_count=0)
    h._last_brain_cfg = ()
    h.spawn = lambda c: asyncio.ensure_future(c)

    async def view():
        return None
    h._view = view
    return h, seen


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def test_a_second_request_waits_and_is_done_next(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        first = asyncio.ensure_future(h.handle("cắt đoạn đầu video này", "vi"))
        await asyncio.sleep(0.1)
        await h.handle("rồi mở nhạc lofi cho tôi nghe", "vi")
        await h.handle("and tell me the weather", "en")
        assert [a.text for a in h.todo] == ["rồi mở nhạc lofi cho tôi nghe", "and tell me the weather"] and len(h.brain.asked) == 1
        assert ("later", "and tell me the weather") in seen and ("waiting", 2) in seen and ("hushed",) not in seen and ("hands stop",) not in seen
        h.brain.go.set()
        await first
        assert [s for s, _ in h.brain.asked] == ["cắt đoạn đầu video này", "rồi mở nhạc lofi cho tôi nghe", "and tell me the weather"]
        assert "said for later" in h.brain.asked[1][1] and "weather" in h.brain.asked[1][1].split("</context>")[0]
        assert not h.working and seen[-1] == ("state", "listening") and not h.voice.player.quieter
    run(go())


def test_words_in_the_same_breath_belong_together(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        h.brain.talks, h.last_said, h.last_reply, h.replied_at = False, "soạn mail cho Nam", "Shall I send it?", 1.0
        first = asyncio.ensure_future(h.handle("ừ gửi đi", "vi"))
        await asyncio.sleep(0.1)
        await h.handle("thêm lời chào ở cuối nữa", "vi")  # Vesper has not said or done anything yet
        await first
        assert [s for s, _ in h.brain.asked] == ["ừ gửi đi", "ừ gửi đi thêm lời chào ở cuối nữa"] and not h.todo
        assert h.last_said == "soạn mail cho Nam. ừ gửi đi thêm lời chào ở cuối nữa" and h.current is None
    run(go())


def test_stop_never_waits_and_forgets_the_rest(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        first = asyncio.ensure_future(h.handle("cắt đoạn đầu video này", "vi"))
        await asyncio.sleep(0.1)
        await h.handle("rồi mở nhạc lofi cho tôi nghe", "vi")
        await h.handle("Dừng lại!", "vi")
        await first
        assert len(h.brain.asked) == 1 and not h.todo and ("hands stop",) in seen and ("hushed",) in seen and ("waiting", 0) in seen
    run(go())


def test_a_correction_goes_first(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        first = asyncio.ensure_future(h.handle("mở file báo cáo tuần này", "vi"))
        await asyncio.sleep(0.1)
        await h.handle("rồi mở nhạc lofi cho tôi nghe", "vi")
        await h.handle("khoan, mở file tháng trước", "vi")
        await first
        assert [s for s, _ in h.brain.asked] == ["mở file báo cáo tuần này", "khoan, mở file tháng trước", "rồi mở nhạc lofi cho tôi nghe"]
        assert "changed their mind" in h.brain.asked[1][1] and "changed their mind" not in h.brain.asked[2][1]
    run(go())


def test_what_was_said_before_the_question_is_not_its_answer(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        said = []
        real = h.brain.ask

        async def ask(*a, **k):
            await real(*a, **k)
            said.append(h.said)
        h.brain.ask, h.brain.words = ask, "Shall I send it?"
        first = asyncio.ensure_future(h.handle("soạn mail cho Nam", "vi"))
        await asyncio.sleep(0.1)
        await h.handle("sau đó đọc tin mới", "vi")
        h.brain.go.set()
        await first
        await h.handle("ừ làm luôn đi", "vi")
        await h.handle("không, đừng gửi", "vi")
        assert said == ["soạn mail cho Nam", "sau đó đọc tin mới", "sau đó đọc tin mới. ừ làm luôn đi", "không, đừng gửi"]
    run(go())


def test_vesper_answers_only_in_english():
    """Every fixed sentence she says or shows as her own words."""
    import vesper.app as app
    vi = tts._VI_CHARS
    lines = [x for group in app.LINES.values() for x in group]
    tree = ast.parse(Path(app.__file__).read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            name = ast.unparse(n.func)
            if name.endswith(("_reply_locally", "voice.say", "speak_now", "problem", "caption.emit")) or name == "friendly":
                lines += [c.value for a in n.args for c in ast.walk(a) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
        if isinstance(n, ast.FunctionDef) and n.name == "friendly":
            lines += [c.value for r in ast.walk(n) if isinstance(r, ast.Return) for c in ast.walk(r) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    assert len(lines) > 40 and not [x for x in lines if vi.search(x)]


# -- the voice -----------------------------------------------------------
def test_laughing_is_for_the_ear():
    assert tts.shown("Oh! (laugh) It works. (si") == "Oh! It works." and tts.shown("f(x) is fine (really).") == "f(x) is fine (really)."
    assert tts.speakable("*sighs* Okay. (laughs softly) Fine.") == "(sigh) Okay. (laugh) Fine."


def test_the_light_voice_takes_over():
    v = tts.Voice.__new__(tts.Voice)
    v.settings, v.slow_until, v.last_error = lambda: Settings(), 0.0, ""

    def broken(*_a):
        raise OSError("gone")
        yield
    v.natural, v.light = N(stream=broken), N(stream=lambda t, p, c: iter([np.ones(4, np.float32) * 0.5]))
    v._get_light = lambda: v.light
    assert [a.tolist() for a in v.synth("Hey.")] == [[0.5] * 4]
    v.natural = N(stream=lambda t, p, c: iter([np.ones(2, np.float32) * 0.1]))
    assert [len(a) for a in v.synth("Hey.")] == [2]


# -- watching ------------------------------------------------------------
def key(t, vk, up=False, scan=30, ext=False, win=0):
    return [t, "key", vk, scan | (up + 2 * ext) << 16, 0, 0, win]


def test_a_recording_is_cleaned():
    raw = [key(0.2, 0x11, ext=True), key(0.3, 0x11, True, ext=True),  # Right Ctrl, meant for Vesper's microphone
           [3.0, "move", 0, 0, 5, 5, 0], [5.0, "move", 0, 0, 90, 90, 0],
           [5.2, "down", "left", 0, 100, 100, 0], [5.3, "up", "left", 0, 100, 100, 0],
           key(6.0, 0x41), key(6.1, 0x41, True), key(7.0, 0x53), key(7.1, 0x53, True),  # the second one goes into a password field
           [8.0, "down", "left", 0, 9, 9, -1], [8.1, "up", "left", 0, 9, 9, -1],  # a click on Vesper
           key(9.0, 0x11), key(9.1, 0x43), key(9.2, 0x43, True), key(9.3, 0x11, True),
           key(9.9, 0x1B), key(9.95, 0x1B, True), key(10.2, 0x1B), key(10.25, 0x1B, True), [10.4, "move", 0, 0, 7, 7, 0]]
    d = demo.clean(raw, [(0.0, 0)], [(0.0, False), (6.6, False), (6.9, True), (7.4, False), (7.8, False)], {4: "Save"})
    assert [(e[1], e[2]) for e in d.events] == [("move", 0), ("down", "left"), ("up", "left"), ("key", 0x41), ("key", 0x41),
                                                ("key", 0x11), ("key", 0x43), ("key", 0x43), ("key", 0x11)]
    assert d.secrets and d.names == {"1": "Save"} and d.events[0][0] == pytest.approx(0.05)
    d.windows = [{"exe": "x.exe", "title": "X", "rect": [0, 0, 9, 9]}]
    assert [x.split("s ", 1)[1] for x in d.lines()] == ["clicked at 100,100 on 'Save' in x.exe", "typed the keys 'a'", "pressed ctrl+c"]


def test_shelf(tmp_path):
    s = demo.Shelf(tmp_path)
    with pytest.raises(demo.DemoError):
        s.save("x")
    s.keep(demo.Demo([key(0.1, 0x41)], pictures=[(0, "picture")]))
    assert s.save("Farm gỗ") == "Farm gỗ" and s.names() == ["Farm gỗ"]
    fresh = demo.Shelf(tmp_path)
    assert fresh.last.events == [key(0.1, 0x41)] and fresh.get("farm go").name == "Farm gỗ" and not fresh.get("farm go").pictures
    with pytest.raises(demo.DemoError):
        fresh.get("something else entirely")
    assert fresh.delete("farm gỗ") == "Farm gỗ" and not fresh.names()


@pytest.fixture
def stage(monkeypatch):
    """A desktop of paper: one window, and a list of what would have been sent."""
    sent, w = [], {"rect": [100, 100, 500, 400], "exe": "game.exe"}
    monkeypatch.setattr(demo, "_send", lambda i: sent.append((time.perf_counter(), i)))
    monkeypatch.setattr(demo, "Listener", lambda on: N(start=lambda: w.update(user=on), stop=lambda: None))
    monkeypatch.setattr(demo, "virtual_screen", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(demo, "cursor_hidden", lambda: False)
    win = lambda h=7: N(hwnd=7, exe=w["exe"], title="Game", rect=tuple(w["rect"]), minimized=False)
    inside = lambda x, y: 7 if w["rect"][0] <= x < w["rect"][2] and w["rect"][1] <= y < w["rect"][3] else 0
    monkeypatch.setattr(demo, "windows", N(at=inside, describe=win, list_windows=lambda: [win()], focus=lambda h: True, Win=object))
    d = demo.Demo([[0.02, "down", "left", 0, 150, 150, 0], [0.04, "up", "left", 0, 150, 150, 0], [0.05, "look", 30, -4, 0, 0, 0],
                   key(0.06, 0x57, scan=17), key(0.16, 0x57, True, scan=17)], [{"hwnd": 0, "exe": "game.exe", "title": "Game", "rect": [100, 100, 500, 400]}])
    return d, demo.Player(Hands(), lambda: None, lambda: 0xA3), sent, w


def test_replay_keeps_the_timing(stage):
    d, p, sent, _ = stage
    rounds = []
    assert p.play(d, 3, 1.0, rounds.append) == 3 and rounds == [1, 2, 3]
    keys = [(t, i.ki.wScan, i.ki.dwFlags) for t, i in sent if i.type == 1]
    assert [k[1:] for k in keys] == [(17, 8), (17, 10)] * 3 and 0.09 < keys[1][0] - keys[0][0] < 0.13
    looks = [(i.mi.dx, i.mi.dy) for _, i in sent if i.type == 0 and i.mi.dwFlags == 1]
    assert looks == [(30, -4)] * 3 and not p.held


def test_replay_follows_a_window_that_moved(stage):
    d, p, sent, w = stage
    w["rect"] = [300, 200, 700, 500]
    p.play(d)
    x, y = next((i.mi.dx, i.mi.dy) for _, i in sent if i.type == 0 and i.mi.dwFlags & 0x8000)
    assert (round(x * 1919 / 65535), round(y * 1079 / 65535)) == (350, 250)


def test_replay_never_clicks_into_another_program(stage):
    d, p, sent, w = stage
    w["exe"] = "bank.exe"
    with pytest.raises(demo.DemoError):
        p.play(d)
    assert not [i for _, i in sent if i.type == 0 and i.mi.dwFlags & 0x0002]


@pytest.mark.parametrize("how,error", [("mouse", Takeover), ("stop", Stopped)])
def test_replay_ends_at_once(stage, how, error):
    d, p, sent, w = stage
    act = (lambda: w["user"](time.perf_counter(), "move", 80, 0, 0, 0)) if how == "mouse" else p.hands.stop
    threading.Timer(0.1, act).start()  # while W is held down
    t = time.perf_counter()
    with pytest.raises(error):
        p.play(d, 0)
    assert time.perf_counter() - t < 0.2 and [i.ki.dwFlags for _, i in sent if i.type == 1] == [8, 10] and not p.held


def test_a_waiting_request_ends_endless_repeating(stage):
    d, p, _, _ = stage
    assert p.play(d, 0, 4.0, more=lambda: False) == 1


def test_repeating_something_risky_is_asked_about():
    d = demo.Demo(names={"1": "Thanh toán", "2": "Gửi"})
    assert len(d.risks(1)) == 1 and len(d.risks(5)) == 2 and not demo.Demo(names={"1": "Attack"}).risks(0)


def test_a_recording_that_gets_too_long_is_kept(monkeypatch):
    told = threading.Event()
    r = demo.Recorder(None, lambda: 0xA3, told.set)
    monkeypatch.setattr(demo, "Listener", lambda on: N(start=lambda: None, stop=lambda: None))
    monkeypatch.setattr(demo.Recorder, "_notice", lambda self: None)
    monkeypatch.setattr(demo, "MAX_EVENTS", 3)
    r.start()
    for i in range(9):
        r._event(r.t0 + 1 + i * 0.1, "key", 0x41, 30 + (i % 2 << 16), 0, 0)
    assert told.wait(2) and r.on and len(r.stop().events) == 4 and not r.on


def test_a_game_gets_the_graphics_memory(monkeypatch):
    v, log_ = tts.Voice.__new__(tts.Voice), []
    monkeypatch.setattr(tts.time, "monotonic", lambda: 1e9)
    monkeypatch.setattr(tts.Voice, "busy", False)
    free = iter([4000, 1700, 1700, 1700, 1700, 6000, None])  # comes full screen after the third look; closed before the last
    turns = iter([False, False, False, True, True, True, False])
    v._closing = N(wait=lambda s: setattr(v, "fullscreen", next(turns)))
    v.natural, v.fullscreen = N(program=N(alive=True, stop=lambda: log_.append("off"))), False
    v._get_light = lambda: log_.append("light")
    v._start_natural = lambda: log_.append("on") or True
    monkeypatch.setattr(tts.breeze, "free_mb", lambda: next(free))
    v._mind_the_card()
    assert log_ == ["light", "off"]  # 6000 MB is not enough to come back while the game fills the screen


def test_show_once_then_it_is_repeated_without_asking(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        shown = demo.Demo([key(0.1, 0x57, scan=17), key(0.3, 0x57, True, scan=17)], [{"hwnd": 0, "exe": "game.exe", "title": "Game", "rect": [0, 0, 9, 9]}])
        h.recorder = N(on=False)
        h.recorder.start, h.recorder.stop = lambda: setattr(h.recorder, "on", True), lambda: setattr(h.recorder, "on", False) or shown
        played = []
        h.player = N(play=lambda d, times, speed, on_round, more: played.append((d, times)) or times)
        h.demo_start(2)
        await h.handle("Xong rồi.", "vi")
        assert played == [(shown, 2)] and not h.brain.asked and not h.playing and not h.working
        assert ("said", h._line) in seen and "How many" not in str(seen)
        await h.handle("làm lại 5 lần", "vi")
        assert played[1][1] == 5
    import vesper.app as app
    old, app.windows = app.windows, N(foreground=lambda: None)
    try:
        run(go())
    finally:
        app.windows = old


def test_the_voice_program_never_outlives_vesper():
    """Killed the hard way, she leaves nothing behind that holds the graphics card."""
    import subprocess
    import sys

    import psutil
    code = ("import os, subprocess, sys, time; from vesper.voice.breeze import Breeze; b = Breeze();"
            "p = subprocess.Popen(['ping', '-n', '60', '127.0.0.1'], stdout=subprocess.DEVNULL); b._tie(p);"
            "print(os.getpid(), p.pid, flush=True); time.sleep(60)")
    started = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=Path(__file__).parent.parent)
    vesper, voice = (psutil.Process(int(n)) for n in started.stdout.readline().split())
    assert voice.is_running()
    vesper.kill()
    voice.wait(5)  # raises when it is still there
