"""Who is spoken to, ink on the glass, called-out keys, dictation, following a conversation, the mind that waits for the end of a sentence."""

import asyncio
import threading
import time

import pytest
from test_flow import N, host, run
from vesper import acts, addressed, instant
from vesper.ink import BadInk, Ink
from vesper.live import Live
from vesper.voice.ears import Heard


# -- is it for Vesper? ---------------------------------------------------
@pytest.mark.parametrize("said,yes", [
    ("Vesper ơi mở nhạc", True), ("Nhìn vào icon này đi vesper, có thấy không", True), ("mở cái đó giùm Vesper", True), ("Vesper, is this right?", True),
    ("con Vesper này hay ghê", False), ("hỏi Vesper đi", False), ("is Vesper listening", False), ("Vesper nó bị lag rồi mày ơi", False), ("I'm using Vesper for this", False)])
def test_called_or_talked_about(said, yes):
    assert addressed.calls(said) is yes


@pytest.mark.parametrize("said,around,who", [
    ("mở Premiere lên", {"command": True}, "vesper"), ("xuất cái video này ra cho tôi", {}, "vesper"), ("mày ơi tối nay đi ăn lẩu không", {}, "other"),
    ("alo, tao đang edit, tí gọi lại nha", {}, "other"), ("hello guys welcome back to my channel", {}, "other"), ("ừ gửi đi", {"asked": True, "quiet_s": 3}, "vesper"),
    ("tối nay ăn gì ta", {}, "unsure"), ("đưa tao cái điều khiển coi", {}, "unsure"), ("không phải, cái bên cạnh kìa", {"quiet_s": 3}, "vesper"),
    ("mày mở file project hôm qua lên coi", {}, "unsure")])
def test_who_is_meant(said, around, who):
    assert addressed.judge(said, addressed.calls(said), addressed.Heard(**around))[0] == who


def test_reading_aloud_is_not_talking_to_her():
    page = ("Quarterly results came in above expectations this year", "Revenue grew by twelve percent")
    assert addressed.judge("quarterly results came in above expectations", False, addressed.Heard(screen=page))[0] == "other"
    assert not addressed.read_aloud("open the quarterly results", page)


def test_not_for_me_leaves_no_trace(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        h.brain.words, h.last_reply, h.replied_at = "> not for me\n", "Saved it.", 5.0
        h.brain.go.set()
        await h.handle("thằng này chơi ngu thật sự", "vi", sure=False, called=False)
        assert len(h.brain.asked) == 1 and "not sure it is for you" in h.brain.asked[0][1]
        assert (h.last_reply, h.replied_at) == ("Saved it.", 5.0) and not h.inked
        assert not [s for s in seen if s[0] in ("heard", "said") or s == ("state", "thinking")]
        h.brain.words = "Sure thing. "
        await h.handle("tính giùm hai cộng hai", "vi", sure=False, called=False)
        assert ("heard", "tính giùm hai cộng hai") in seen and h.last_reply == "Sure thing."
    run(go())


def test_talk_is_dropped_but_remembered(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        h.brain.go.set()
        h.heard(Heard("mày ơi tối nay đi ăn lẩu ở quận một không", "vi", 2.0, 0.1))
        await asyncio.sleep(0.05)
        assert not h.brain.asked and h.overheard
        await h.handle("tìm quán đó đi", "vi")
        assert "lẩu ở quận một" in h.brain.asked[0][1]
    run(go())


def test_a_request_goes_before_talk_that_is_being_judged(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        h.brain.talks = False
        first = asyncio.ensure_future(h.handle("nhạc này nghe chill ghê", "vi", sure=False, called=False))
        await asyncio.sleep(0.1)
        await h.handle("Vesper mở file báo cáo tuần này", "vi")
        await asyncio.sleep(0.1)
        h.brain.go.set()
        await first
        assert [s for s, _ in h.brain.asked][-1] == "mở file báo cáo tuần này"
    run(go())


# -- the mind may start before the user has really finished ----------------
def live(say, over=lambda: False, hold=lambda: False):
    done = []
    actor = N(settings=lambda: N(mode="act"), hands=N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None),
              _one=lambda s, v, said: done.append(s.line) or "", hit="", eyes=N(thumb=lambda size: None, settle=lambda *a: None))
    return Live(actor, "", None, say, over=over, hold=hold), done


def test_nothing_happens_while_the_user_still_talks():
    talking, said = [True], []
    l, done = live(said.append, hold=lambda: talking[0])
    l.feed("Okay. \n> press ctrl+s\n")
    time.sleep(0.15)
    assert not said and not done
    talking[0] = False
    l.finish()
    assert "".join(said).strip() == "Okay." and done == ["press ctrl+s"]


def test_what_was_held_back_is_dropped_when_the_request_changes():
    over, said = [False], []
    l, done = live(said.append, over=lambda: over[0], hold=lambda: True)
    l.feed("Okay. \n> press ctrl+s\n")
    threading.Timer(0.1, lambda: over.__setitem__(0, True)).start()
    l.finish()
    assert not said and not done


# -- ink -------------------------------------------------------------------
def test_ink_language():
    shown = []
    k = Ink(lambda items: shown.append(len(items)))
    at = lambda x, y, s=None: (int(x * 2), int(y * 2))  # noqa: E731
    k.do('t1 text 100 50 "What should it say?" red size 60', at, 2.0)
    assert k.items["t1"].points == ((200, 100),) and k.items["t1"].size == 120 and k.items["t1"].colour == "#ff4d5e"
    k.do('ideas list 10 10 "One" "Two, with \\"quotes\\""', at)
    k.do("ideas tick 2", at)
    k.do('ideas add "Three"', at)
    assert k.items["ideas"].texts == ("One", 'Two, with "quotes"', "Three") and k.items["ideas"].ticked == {2}
    k.do("a1 arrow 0 0 50 50 yellow", at)
    k.do("a1 move 10 10", at)
    assert k.items["a1"].points == ((20, 20), (120, 120)) and k.last == "a1"
    k.do("c1 circle 50 50 20", at)
    assert k.items["c1"].points == ((60, 60), (140, 140))
    k.do("t1 clear", at)
    assert "t1" not in k.items and "ideas list at 20,20" in k.told(lambda x, y: f"{x},{y}")
    k.do("clear", at)
    assert not k.items and shown[-1] == 0


@pytest.mark.parametrize("line", ["", "t1 text 10 10", "t1 red", 'x label 5 "a"', 'x text 1 1 hello', "x box 1 2 3", "x circle 1 2", "x wobble"])
def test_bad_ink_is_told(line):
    with pytest.raises(BadInk):
        Ink().do(line, lambda x, y, s: (int(x), int(y)))


@pytest.mark.parametrize("said,want", [("write that in red", ("colour", "red")), ("đổi sang màu xanh lá đi", ("colour", "green")), ("way bigger", ("size", 2.2)),
                                       ("chữ to hơn nhiều", ("size", 2.2)), ("get rid of that", ("clear", None)), ("xóa hết đi", ("clear", None)),
                                       ("xóa file này đi", None), ("mở to lên", None), ("tô đỏ đoạn đầu", None)])
def test_words_about_ink(said, want):
    assert instant.ink(said) == want


def test_ink_is_changed_at_once_but_only_right_after_writing(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        h.brain.go.set()
        h.ink.do('t1 text 5 5 "Hello"', lambda x, y, s: (5, 5))
        h.inked = True
        await h.handle("make it red", "en")
        assert h.ink.items["t1"].colour == "#ff4d5e" and not h.brain.asked
        h.inked = False
        await h.handle("make it blue", "en")
        assert len(h.brain.asked) == 1
        await h.handle("clear the screen", "en")
        assert not h.ink.items
    run(go())


# -- on the beat -------------------------------------------------------------
def test_every():
    s = acts.parse("every 0.1 x4 press right")[0]
    assert (s.amount, s.count, s.points[0].verb) == (0.1, 4, "press")
    at, a = [], acts.Actor.__new__(acts.Actor)
    a.hands = N(pause=time.sleep, press=lambda k, n: at.append(time.perf_counter()))
    a._front = lambda: N(exe="x.exe", title="x")
    a._ask, a.typed_since_ask = lambda r: None, False
    a._one(s, None, "")
    assert len(at) == 4 and all(0.08 < y - x < 0.13 for x, y in zip(at, at[1:]))
    for bad in ("every x3 press a", "every 1 press a", "every 1 x3 open Premiere", "every 100 x100 press a"):
        with pytest.raises(acts.BadStep):
            acts.parse(bad)


# -- called-out keys and dictation ---------------------------------------------
@pytest.mark.parametrize("said,keys", [("left, down, left, up", ["left", "down", "left", "up"]), ("trái, xuống, trái", ["left", "down", "left"]), ("sang phải rồi lên", ["right", "up"]),
                                       ("right again", ["right", "right"]), ("mở lên", []), ("kéo xuống dưới cùng", []), ("left align this", [])])
def test_called_out_keys(said, keys):
    assert instant.keys(said) == keys


def test_keys_are_pressed_without_the_mind_only_in_a_game(tmp_path, monkeypatch):
    from vesper import app
    pressed = []

    async def go(title):
        h, _ = host(tmp_path)
        h.brain.go.set()
        h.hands.begin, h.hands.pause = lambda: None, lambda s: None
        h.actor._one = lambda s, v, said: pressed.append(s.text)
        monkeypatch.setattr(app.windows, "foreground", lambda: N(title=title, exe="chrome.exe"))
        await h.handle("left, down, left", "en")
        return len(h.brain.asked)
    assert asyncio.run(go("2048 - Google Chrome")) == 0 and pressed == ["left", "down", "left"]
    assert asyncio.run(go("Inbox - Gmail")) == 1 and len(pressed) == 3


def test_dictation(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        typed = []
        h.hands.begin = lambda: None
        h.actor._one = lambda s, v, said: typed.append((s.verb, s.text))
        await h.handle("gõ theo lời tôi nhé", "vi")
        assert h.dictating
        h.heard(Heard("Chào mày, mai gặp nhé.", "vi", 2.0, 0.1))
        await asyncio.sleep(0.1)
        await h.handle("Mở đầu xuống dòng nội dung", "vi")
        await h.handle("that's it", "en")
        assert typed == [("type", "Chào mày, mai gặp nhé. "), ("type", "Mở đầu\nnội dung ")] and not h.dictating and not h.brain.asked
    run(go())


# -- following a conversation ----------------------------------------------------
def test_follows_a_conversation_in_silence(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        h.brain.go.set()
        h.follow("draw it")
        h.heard(Heard("khách vào web trước", "vi", 2.0, 0.1))
        h.heard(Heard("rồi họ bấm nút mua", "vi", 2.0, 0.1))
        await asyncio.sleep(1.0)
        assert len(h.brain.asked) == 1 and "khách vào web" in h.brain.asked[0][1] and "bấm nút mua" in h.brain.asked[0][1] and "draw it" in h.brain.asked[0][1]
        assert not [s for s in seen if s[0] == "caption" and s[1].strip()]
        h.heard(Heard("Vesper, mấy giờ rồi", "vi", 2.0, 0.1))
        await asyncio.sleep(0.2)
        assert h.brain.asked[1][0] == "mấy giờ rồi" and h.last_reply
        assert h.follow("") and not h.following
    run(go())


# -- done the moment something shows on the screen ---------------------------------
def watcher(tmp_path):
    from PIL import Image

    from vesper import tools
    h, seen = host(tmp_path)
    did, state = [], {"shade": 40, "true": False}
    h.eyes = N(look=lambda ui=True: N(image=Image.new("L", (1920, 1080), state["shade"])))
    h.jobs = tools.Jobs(h)
    h.wake = lambda text: seen.append(("woken", text))
    h.do_now = lambda steps, said, view: did.append(steps) or "ok"
    h.loop, h.said = asyncio.get_running_loop(), "tell me when"

    async def shows(img, claim):
        return state["true"]
    h.check_picture = shows
    return h, seen, did, state, {t.name: t for t in tools.build(h)}["watch"]


def test_steps_are_done_as_soon_as_the_screen_shows_it(tmp_path):
    async def go():
        h, seen, did, state, watch = watcher(tmp_path)
        await watch.run({"until": "Luke has won", "then": "> press space\n> wait 100"})
        await asyncio.sleep(0.6)
        assert not did
        state.update(shade=200, true=True)
        await asyncio.sleep(0.9)
        assert did == ["press space\nwait 100"] and [s for s in seen if s[0] == "woken"]
    run(go())


def test_stop_also_ends_what_would_happen_by_itself(tmp_path):
    async def go():
        h, seen, did, state, watch = watcher(tmp_path)
        h._line, h.answer = "", lambda yes: None

        async def nothing():
            pass
        h.brain.interrupt = nothing
        await watch.run({"until": "the window is gone", "then": "press space"})
        await watch.run({"until": "the export is ready"})
        h.stop_all()
        await asyncio.sleep(0.05)
        assert [j["status"] for j in h.jobs.items.values()] == ["stopped", "running"]
        state.update(shade=200, true=True)
        await asyncio.sleep(0.8)
        assert not did
        h.jobs.stop_all()
    run(go())


def test_steps_for_a_watch_must_be_valid(tmp_path):
    async def go():
        h, *_, watch = watcher(tmp_path)
        assert (await watch.run({"until": "x", "then": "dance wildly"}))["isError"] and not h.jobs.items
    run(go())
