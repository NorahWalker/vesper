"""Steps done while the mind still writes, places pointed at, two pairs of ears, files by name, and hiding."""
import threading
import time
from types import SimpleNamespace as N

import numpy as np
import pytest
from PIL import Image, ImageDraw

from emma import acts, instant, places
from emma.config import Settings
from emma.live import Live
from emma.voice.hearing import Said, combine, fbank
from emma.win import pointer as pt
from emma.win import screen as scr
from emma.win.screen import Element, View
from test_flow import host, run


# -- live steps ----------------------------------------------------------
def view(elements=(), others=(), screen=1, origin=(0, 0), rect=(0, 0, 1920, 1080)):
    full = Image.new("RGB", (1920, 1080), (20, 20, 20))
    win = N(hwnd=1, pid=9, exe="app.exe", title="App", rect=rect, minimized=False) if screen == 1 else None
    return View(full.resize((1280, 720)), origin, 1.5, win, list(elements), screen=screen, full=full, others=list(others))


class Actor(acts.Actor):
    """Writes down what it would do. `bad`: the step that does not work."""

    def __init__(self, bad="", change=True):
        self.log, self.bad, self.look, self.pic = [], bad, view(), 0
        eyes = N(last=None, settle=lambda *a: None, look=lambda: self.look, zoom=lambda v, *b: Image.new("RGB", (400, 300)),
                 thumb=lambda size: Image.new("L", (48, 27), self.pic))
        self.change = change
        super().__init__(N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: self.log.append("released")), eyes, None,
                         lambda: Settings(), lambda why: self.log.append(f"asked {why}") or self.yes)
        self.yes = True

    def _one(self, s, v, said):
        if s.line == self.bad:
            raise acts.BadStep("it is greyed out")
        self.log.append(s.line)
        self.pic += 40 * self.change
        self.hit = "button"
        return ""


def play(actor, reply, size=3, **kw):
    said = []
    live = Live(actor, "", view(), said.append, **kw)
    for i in range(0, len(reply), size):
        live.feed(reply[i:i + size])
    return live, live.finish(), "".join(said)


@pytest.mark.parametrize("size", [1, 3, 500])
def test_words_and_steps_are_told_apart(size):
    a = Actor()
    live, more, said = play(a, "Okay.\n> click #12\n> press ctrl+c\n>type \"a > b\"\nThere.", size)
    assert a.log[:2] == ["click #12", "press ctrl+c"] and more is None and said.split() == ["Okay.", "There."]
    assert live.outcome == "all 3 steps were done" or "stopped" in live.outcome or "then:" in live.outcome


def test_a_step_is_done_while_the_mind_still_writes():
    a, done = Actor(), threading.Event()
    real = a._one
    a._one = lambda *x: (real(*x), done.set())[0]
    live = Live(a, "", view(), lambda t: None)
    live.feed("> press ctrl+s\n")
    assert done.wait(1) and a.log == ["press ctrl+s"]
    live.feed("> cli")
    time.sleep(0.05)
    assert a.log == ["press ctrl+s"]
    live.finish()


def test_what_comes_after_a_failed_step_is_dropped():
    a = Actor(bad="click #3")
    live, more, said = play(a, "> press tab\n> click #3\n> press enter\nAll done!")
    assert a.log == ["press tab", "released"] and said == "" and "greyed out" in more.report and more.view is a.look and len(more.pictures) == 1


def test_half_a_step_is_never_done():
    a = Actor()
    live = Live(a, "", view(), lambda t: None)
    live.feed("> press tab\n> click #1")  # the connection broke here; it was going to be #12
    assert live.finish(False) is None and a.log == ["press tab", "released"]


def test_looking_ends_the_reply():
    a = Actor()
    _, more, said = play(a, "> open Premiere\n> look\n> click #5\nDone.")
    assert a.log == ["open Premiere", "released"] and said == "" and more.view is a.look
    _, more, _ = play(Actor(), "> zoom 10 20 100 80")
    assert more.zoomed and "10 20 100 80" in more.report
    a.look = view(others=[view(screen=2, origin=(0, -1080))])
    assert len(play(a, "> look s2")[1].pictures) == 2


def test_a_no_ends_it():
    a = Actor()
    a.yes = False
    live, more, said = play(a, "> press tab\n> confirm send the mail to Nam\n> press enter\nSent.")
    assert a.log == ["press tab", "asked send the mail to Nam", "released"] and more is None and live.declined and said == ""


def test_nothing_is_done_after_stop_or_while_watching():
    a = Actor()
    assert play(a, "> press tab\n> press enter", over=lambda: True)[1] is None and "press tab" not in a.log
    assert "watching" in play(a, "> press tab", refuse=lambda: "you are watching the user")[1].report and "press tab" not in a.log


def test_a_click_that_changed_nothing_is_reported():
    assert "nothing on the screen changed" in play(Actor(change=False), "> click #5\nThere.")[1].report
    assert play(Actor(change=False), "> press ctrl+s")[1] is None and play(Actor(), "> click #5")[1] is None


def test_a_nonsense_step_is_told_to_the_mind():
    assert "unknown step" in play(Actor(), "> frobnicate 12")[1].report


def test_a_tool_waits_for_the_steps_before_it():
    a = Actor(bad="click #9")
    live = Live(a, "", view(), lambda t: None)
    live.feed("> press tab")
    live.tool_called()
    assert live.pause() == "" and a.log == ["press tab"]
    live.feed("\n> click #9\n")
    live.tool_called()
    assert "greyed out" in live.pause() and live.run.moved_on and not live.run.over
    live.feed("> press esc\n")
    assert live.finish() is None and "press esc" in a.log


def test_steps_with_places():
    assert acts.parse("click P1")[0].points == ["P1"] and acts.parse("drag p1 P2 alt")[0].points == ["P1", "P2"]
    assert acts.parse("click 640 360 s2 x2")[0].points == [(640.0, 360.0, 2)] and acts.parse("drag #4 700 300")[0].points == ["#4", (700.0, 300.0)]
    assert acts.parse("scroll down 5 at P1 ctrl")[0].points == ["P1"]
    with pytest.raises(acts.BadStep):
        acts.parse("click P1 P2")


# -- the right place -----------------------------------------------------
def test_second_screen_coordinates():
    v = view(others=[view([Element(501, "text", "Bin", (100, -1000, 200, -980))], screen=2, origin=(0, -1080))])
    a = Actor()
    assert a._screen(v, (640.0, 360.0)) == (960, 540) and a._screen(v, (640.0, 360.0, 2)) == (960, -540)
    assert a._element(v, 501).name == "Bin" and v.holding(5, -5) is v.others[0] and v.holding(5000, 5) is None
    with pytest.raises(acts.BadStep):
        a._screen(v, (1.0, 1.0, 3))


def test_named_things_are_only_clicked_when_there_is_one():
    v = view([Element(1, "button", "Export", (0, 0, 50, 20)), Element(2, "button", "Export Media", (0, 40, 50, 60)), Element(3, "text", "How to export a sequence", (0, 80, 50, 99)),
              Element(4, "button", "OK", (0, 100, 50, 120)), Element(5, "button", "OK", (100, 100, 150, 120)), Element(6, "text", "another create", (0, 200, 90, 220)),
              Element(7, "button", "Delete", (0, 300, 9, 309), enabled=False)])
    assert v.named("export").id == 1 and v.named("ok") is None and v.named("another create").id == 6 and v.named("delete") is None and v.named("import") is None


def test_a_changed_place_is_noticed():
    def pic(text, ink=(230, 230, 230), paper=(20, 20, 20)):
        i = Image.new("RGB", (120, 30), paper)
        ImageDraw.Draw(i).text((8, 8), text, fill=ink)
        return i
    assert scr.same_shapes(pic("Export"), pic("Export")) and scr.same_shapes(pic("Export"), pic("Export", (255, 255, 255), (30, 60, 160)))
    assert scr.same_shapes(pic("Export"), pic("Export", (0, 0, 0), (240, 240, 240))) and not scr.same_shapes(pic("Export"), pic("My cat video"))
    assert not scr.same_shapes(pic("Export"), pic("")) and scr.same_shapes(pic(""), pic(""))


def test_a_click_follows_what_moved(monkeypatch):
    a, clicked = acts.Actor(None, None, None, lambda: Settings(), lambda w: True), []
    old, now = view([Element(3, "listitem", "clip 7", (0, 100, 90, 120))]), view([Element(8, "listitem", "clip 7", (0, 300, 90, 320))])
    a.eyes, a.hands = N(still_there=lambda v, r: False, look=lambda: now), N(click=lambda *p, **k: clicked.append(p))
    monkeypatch.setattr(acts, "windows", N(foreground=lambda: N(hwnd=1, pid=9, exe="app.exe", title="App"), at=lambda x, y: 1, is_elevated=lambda p: False))
    a._one(acts.parse("click #3")[0], old, "")
    now.elements.append(Element(9, "listitem", "clip 7", (0, 400, 90, 420)))
    with pytest.raises(acts.BadStep):
        a._one(acts.parse("click #3")[0], old, "")
    assert clicked == [(45, 310)]


# -- pointing ------------------------------------------------------------
@pytest.mark.parametrize("said,want", [
    ("Nhìn vào icon này đi Emma và sau đó hãy copy icon này paste vào timeline này", ["vào icon này", "copy icon này", "vào timeline này"]),
    ("copy this icon and put it over here", ["this icon and", "here"]), ("để cái đó qua bên kia", ["để cái đó", "qua bên kia"]),
    ("lúc này tôi đang mệt", []), ("sau đó thì mở nhạc", []), ("tuần này có gì", []), ("I think that is fine", []), ("do it this way", []), ("mở Premiere", []),
    ("làm như thế này nè", []), ("is there any mail", ["there any mail"]),
])
def test_pointing_words(said, want):
    assert [p[0] for p in pt.points(pt.spread(said, 0, 5), 5)] == want


def pointer(rests, trail=()):
    p = pt.Pointer(N(), lambda: True)
    done = p.pool.submit(lambda: None)
    p.rests.extend(pt.Rest(a, b, x, y, hwnd=7, exe="premiere.exe", title="Cut", what=w, job=done) for a, b, x, y, w in rests)
    p.trail.extend(trail)
    return p


def test_each_word_gets_the_place_it_was_said_at():
    p = pointer([(9.0, 11.2, 100, 100, "item 'a'"), (12.0, 13.0, 600, 300, "item 'b'"), (13.6, 15.0, 900, 800, "")])
    words = [("copy", 10.0), ("icon", 10.4), ("này", 10.8), ("rồi", 11.3), ("paste", 13.2), ("vào", 13.6), ("timeline", 13.8), ("này", 14.4)]
    got = p.find("Copy icon này rồi paste vào timeline này.", words, (10.0, 14.8))
    assert [(m.name, m.words, m.x) for m in got] == [("P1", "copy icon này", 100), ("P2", "vào timeline này", 900)] and list(p.marks) == ["P1", "P2"]
    # said twice about the same place: one mark
    again = p.find("nhìn icon này, copy icon này", [("nhìn", 9.1), ("icon", 9.3), ("này", 9.6), ("copy", 10.0), ("icon", 10.4), ("này", 10.8)], (9.0, 11.0))
    assert [m.name for m in again] == ["P3"] and "copy icon này" in again[0].words


def test_going_around_several_things():
    path = [(10 + i * 0.02, int(400 + 150 * np.cos(i / 8)), int(400 + 100 * np.sin(i / 8))) for i in range(60)]
    p = pointer([], path)
    p.pool.submit(lambda: None).result()
    p._look = lambda r: setattr(r, "exe", "explorer.exe")
    m = p.find("xóa mấy cái này", [("xóa", 10.1), ("mấy", 10.3), ("cái", 10.5), ("này", 10.7)], (10.0, 11.0))[0]
    assert m.area[2] - m.area[0] > 250 and "went around" in (m.__setattr__("name", "P1") or m.line(view()))


def test_a_mark_is_described_and_followed(monkeypatch):
    v = view([Element(4, "text", "Glow.png", (90, 150, 160, 165))])
    m = pt.Mark("P1", "icon này", 120, 120, 7, "premiere.exe", "Cut", (0, 0, 800, 600))
    assert "near text 'Glow.png'" in m.line(v) and "at 80,80" in m.line(v)
    a = Actor()
    a.marks["P1"] = m
    monkeypatch.setattr(acts, "windows", N(user32=N(IsWindow=lambda h: 1), describe=lambda h: N(minimized=False, rect=(50, 20, 850, 620)), at=lambda x, y: 7))
    assert a._screen(None, "P1") == (170, 140)
    with pytest.raises(acts.BadStep):
        a._screen(None, "P9")
    pic = pt.strip([pt.Mark("P1", "", 0, 0, picture=(Image.new("RGB", (pt.W, pt.H)), (10, 10)))])
    assert pic.height == 224 and pt.strip([m]) is None


# -- two pairs of ears ---------------------------------------------------
def times(text):
    return [(w, i * 0.3) for i, w in enumerate(text.split())]


def test_two_hearings_become_one():
    s = combine("Mở project another create.", times("mở projec a nớ đờ cờ rết"))
    assert s.text == "Mở project another create." and s.lang == "vi" and s.other.startswith("mở projec") and s.words[1] == ("projec", 0.3)
    assert combine("Lưu lại đi.", times("lưu lại đi")).other == "" and combine("", times("mở nhạc lên")).text == "Mở nhạc lên"
    assert combine("Thank you.", []) == Said() and combine("", times("ừ")) == Said() and combine("Thanks for watching!", []) == Said()
    en = combine("Open the last project and export it.", times("ô bần đờ lát pờ ro ghét en ít bót ít"))
    assert en.lang == "en" and not en.words and combine("hide", [], both=False).text == "hide"


def test_sound_features_match_the_expected_shape():
    x = np.sin(2 * np.pi * 1000 * np.arange(16000) / 16000).astype(np.float32)
    f = fbank(x)
    assert f.shape == (100, 80) and 25 < int(f[50].argmax()) < 32 and np.isfinite(f).all()


# -- names ---------------------------------------------------------------
def test_projects_are_found_by_sound():
    names = ["another create", "gunsync xấu", "cứ thế mong chờ", "final v2", "final v3"]
    for said, want in (("another react", 0), ("gun sync xau", 1), ("cứ thế mong chờ", 2), ("final", None), ("something else", None)):
        assert places.best(said, names)[0] == want, said


@pytest.mark.parametrize("said,name,projects,kind", [
    ("Mở project another create", "another create", True, ""), ("open the another create project please", "another create", True, ""),
    ("mở dự án cứ thế mong chờ trong Premiere", "cu the mong cho", True, ".prproj"), ("open my last Premiere project", "", True, ".prproj"),
    ("mở file báo cáo tuần", "bao cao tuan", False, "")])
def test_which_project(said, name, projects, kind):
    assert instant.project(said) == instant.Named(name, projects, kind)


@pytest.mark.parametrize("said", ["mở project này", "mở project mới", "tạo project mới", "mở Premiere", "open a new file", "project này sao rồi"])
def test_not_a_project_name(said):
    assert instant.project(said) is None


def test_click_by_name_phrases():
    assert instant.target("Bấm vào Export").args == {"name": "export", "count": 1, "button": "left"} and instant.target("chuột phải vào Track 1").args["button"] == "right"
    for s in ("bấm vào cái này", "click the first one", "nhấn enter", "bấm vào Export rồi chọn H264", "mở Chrome", "nhìn vào Export"):
        assert instant.target(s) is None, s
    assert instant.match("press control shift s").args == {"keys": "ctrl+shift+s"} and instant.match("nhấn enter").args == {"keys": "enter"}


def test_when_a_sentence_is_over():
    for s in ("mở file này và", "copy icon này rồi", "open the", "paste vào", "Then,"):
        assert instant.unfinished(s), s
    for s in ("mở file này đi ạ", "gửi cho tôi", "open Chrome", "cắt đoạn này đi", "xong"):
        assert not instant.unfinished(s), s


# -- the host ------------------------------------------------------------
def test_hiding_and_coming_back(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        await h.handle("Emma, hide from my screen", "en")
        assert h.hidden and ("hidden", True) in seen and not h.brain.asked and any(s[0] == "said" for s in seen)
        h.brain.go.set()
        await h.handle("soạn mail cho Nam", "vi")  # she goes on working
        assert h.hidden and len(h.brain.asked) == 1
        await h.handle("Emma ơi", "vi")
        assert not h.hidden and seen.count(("hidden", False)) == 1
        await h.handle("ẩn đi Emma", "vi")
        assert h.hidden
        await h.handle("hiện ra đi", "vi")
        assert not h.hidden and len(h.brain.asked) == 1
    run(go())


def test_hiding_also_works_while_busy(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        first = __import__("asyncio").ensure_future(h.handle("cắt đoạn đầu video này", "vi"))
        await __import__("asyncio").sleep(0.1)
        await h.handle("Emma, hide yourself", "en")
        assert h.hidden and not h.todo and not h.stopping
        h.brain.go.set()
        await first
    run(go())


@pytest.mark.parametrize("said,yes", [("ẩn đi", True), ("ăn đi", False), ("ẩn cửa sổ này", False), ("hide the sidebar", False), ("biến khỏi màn hình của tôi", True),
                                      ("get off my screen", True), ("ẩn cái quả cầu đi", True)])
def test_what_means_hide(said, yes):
    assert instant.hides(said) is yes


def test_a_project_is_opened_without_the_mind(tmp_path):
    async def go():
        h, seen = host(tmp_path)
        asked = []
        place = places.Place("another create", "D:\\v\\another create.prproj", 1.0)
        h.places = N(find=lambda n, *a: asked.append(n) or ((place, []) if "create" in n else (None, [place])), latest=lambda *a: [place])
        h.actor._open = lambda p: seen.append(("opened", p))
        import emma.app as app
        old, app.windows = app.windows, N(foreground=lambda: None, list_windows=lambda: [])
        try:
            await h.handle("Mở project a nớ đờ cờ rết", "vi", "mở project another create")  # one pair of ears had it right
            assert ("opened", place.path) in seen and not h.brain.asked and h.did == f"opened {place.path}"
            h.brain.go.set()
            await h.handle("mở project trát đây", "vi")
            assert len(h.brain.asked) == 1 and place.path in h.brain.asked[0][1] and seen.count(("opened", place.path)) == 1
        finally:
            app.windows = old
    run(go())


def test_the_mind_hears_both_ears(tmp_path):
    async def go():
        h, _ = host(tmp_path)
        h.brain.go.set()
        await h.handle("cắt đoạn intro này đi", "vi", "cắt đoạn in trô này đi", [pt.Mark("P1", "intro này", 5, 5, 1, "p.exe", "Cut")])
        text = h.brain.asked[0][1]
        assert "also heard as: cắt đoạn in trô này đi" in text and 'P1 = "intro này"' in text
    run(go())


def test_the_screen_a_window_is_on_comes_along():
    from emma.app import Host
    two = view(screen=2, origin=(0, -1080))
    v = view(others=[two])
    wins = [N(hwnd=5, exe="Discord.exe", title="general - Discord", rect=(0, -1080, 800, -100), minimized=False)]
    for said, n in (("mở Premiere", 0), ("nhìn vào Discord xem ai nhắn", 1), ("màn hình phụ có gì", 1), ("what is on my second screen", 1)):
        assert len(Host._other_screens(said, v, wins, [])) == n, said
    assert Host._other_screens("copy cái này", v, wins, [pt.Mark("P1", "", 50, -500)]) == [two]


def test_a_picture_is_only_sent_when_it_helps():
    from emma.app import Host
    v = view([Element(i, "button", f"b{i}", (0, i, 9, i + 9)) for i in range(20)])
    need = lambda said, more=False: Host._needs_picture(said, v, more)
    assert not need("soạn mail cho Nam hẹn mai gặp") and not need("mệt quá") and need("bấm nút màu xanh") and need("what is this error") and need("dán vào", True)
    v.window.exe = "Adobe Premiere Pro.exe"
    assert need("cắt đoạn đầu")
    v.window.exe, v.elements = "game.exe", []
    assert need("mở túi đồ") and not Host._needs_picture("x", None, True)
    pic = pt.under(Image.new("RGB", (1568, 882)), Image.new("RGB", (3000, 224)))
    assert pic.width == 1568 and 882 < pic.height < 1010


def test_a_fresh_conversation_knows_what_was_said_meanwhile(tmp_path):
    import asyncio

    from emma.brain import ROTATE_TOKENS, Brain

    async def go():
        b, sent = Brain(N(store=N(folder=tmp_path, settings=Settings(), memory_text=lambda: ""), spawn=lambda c: jobs.append(asyncio.ensure_future(c)))), []
        jobs = b.jobs = []
        gate = asyncio.Event()

        async def call(what, args, *_):
            if what == "session/new":
                return {"sessionId": "new"}
            if what == "session/prompt":
                sent.append((args["sessionId"], args["prompt"][-1]["text"]))
                if "system check" in sent[-1][1]:
                    await gate.wait()
                return {"stopReason": "end_turn"}
            return {}
        b.agy, b.server, b.session = N(call=call, alive=True, on_update={}, refused=False), N(url="u", token="t"), "old"
        b.tokens = ROTATE_TOKENS + 1
        await b.after_turn(); await b.after_turn()
        await asyncio.sleep(0.02)
        await b.ask("mở nhạc", "mở nhạc", [], lambda t: None)  # while the new one is being prepared
        gate.set()
        await jobs[0]
        await b.ask("to hơn chút", "to hơn chút", [], lambda t: None)
        await b.ask("thôi", "thôi", [], lambda t: None)
        assert len(jobs) == 1 and [s for s, _ in sent] == ["new", "old", "new", "new"]
        assert "User: mở nhạc" in sent[2][1] and sent[3][1] == "thôi"
    run(go())


def test_simple_actions_on_pointed_places_need_no_mind(tmp_path):
    from emma.acts import BadStep, Declined
    from emma.app import Host

    def mark(name, exe="adobe premiere pro.exe", what="", area=None):
        return pt.Mark(name, "này", 5, 5, 1, exe, "Cut", (0, 0, 9, 9), what, area)

    async def go(text, marks, fail=None):
        h, seen = host(tmp_path)
        did = []

        def one(s, view, said):
            if fail and s.verb == fail[0]:
                raise fail[1]
            did.append(s.line)
            return ""
        h.actor._one, h.actor.hit = one, ""
        h.actor.hands = N(begin=lambda: None, pause=lambda s: None, check=lambda: None, release_all=lambda: None)
        a = N(text=text, other="", marks=marks, view=None, hint="")
        return await Host._local(h, a), did, a, seen

    two = [mark("P1"), mark("P2")]
    ok, did, _, _ = run(go("copy icon này rồi paste vào timeline này", two))
    assert ok and did == ["click P1", "press ctrl+c", "click P2", "press ctrl+v"]
    ok, did, _, _ = run(go("kéo cái này xuống track này", two))
    assert ok and did == ["drag P1 P2"]
    # one place for two "this", a circled area, a longer wish, text that may be selected: the mind decides
    assert not run(go("copy icon này rồi paste vào timeline này", two[:1]))[0]
    assert not run(go("bấm vào đây", [mark("P1", area=(0, 0, 200, 200))]))[0]
    assert not run(go("bấm vào nút này rồi kể tôi nghe nó là gì", two[:1]))[0]
    assert not run(go("copy cái này", [mark("P1", "chrome.exe", "text 'hello'")]))[0]
    assert run(go("copy cái này rồi dán vào đây", [mark("P1", "explorer.exe", "listitem 'a.png'"), mark("P2", "chrome.exe", "pane 'x'")]))[0]
    # what went wrong half-way is told to the mind; a refused step ends it
    ok, did, a, _ = run(go("copy icon này rồi paste vào timeline này", two, ("press", BadStep("no window"))))
    assert not ok and did == ["click P1"] and "click P1" in a.hint and "no window" in a.hint
    ok, _, _, seen = run(go("bấm vào nút này", two[:1], ("click", Declined("no"))))
    assert ok and any(s[0] == "said" for s in seen)


def test_a_risky_button_is_asked_about_even_when_only_pointed_at(monkeypatch):
    from emma import safety
    from emma.win import windows
    monkeypatch.setattr(windows, "at", lambda x, y: 0)
    from emma.acts import Actor, Declined, parse
    a, asked = Actor.__new__(Actor), []
    name = next(n for n in ("Delete", "Send", "Xóa", "Buy now") if safety.click_risk(n, "bấm vào đây"))
    a.marks = {"P1": pt.Mark("P1", "đây", 5, 5, 0, "x.exe", "X", (0, 0, 9, 9), f"button '{name}'")}
    a.confirm = lambda why: asked.append(why) or False
    a.hands = N(click=lambda *b, **k: asked.append("clicked"))
    a._front = lambda: N(hwnd=0, pid=0, exe="x.exe", title="X")
    with pytest.raises(Declined):
        a._one(parse("click P1")[0], None, "bấm vào đây")
    assert len(asked) == 1 and asked[0] != "clicked"


def test_after_only_her_name_she_waits_for_the_rest(tmp_path):
    from emma.app import Host
    h, _ = host(tmp_path)
    h.apps = N(match=lambda n: None)
    assert Host.patience(h, "Emma ơi") >= 0.8 > Host.patience(h, "Emma, soạn mail cho Nam")
