import json
import time

import numpy as np
import pytest

from emma.ink import Ink
from emma import acts, instant, safety
from emma.config import Settings, Store
from emma.prompt import no_mentions, settings_line, turn
from emma.voice.ears import BLOCK, RATE, Ears
from emma.voice.hearing import Said, is_ghost
from emma.voice.tts import Chunker, language_of, speakable, shown

APPS = {"premiere": "Adobe Premiere Pro 2026", "chrome": "Google Chrome", "capcut": "CapCut"}


@pytest.mark.parametrize("said,action,args", [
    ("Dừng lại!", "stop", {}), ("stop", "stop", {}), ("Emma ơi dừng", None, None),
    ("tắt mic", "mic", {}), ("nói lại đi", "repeat", {}), ("say that again", "repeat", {}),
    ("Im lặng", "speak_mode", {"value": "silent"}), ("Chỉ nói khi cần thiết", "speak_mode", {"value": "important"}),
    ("cuộn xuống", "scroll", {"notches": 5}), ("Cuộn lên một chút", "scroll", {"notches": -2}),
    ("scroll down 3", "scroll", {"notches": 12}), ("kéo xuống cuối trang", "press", {"keys": "end"}),
    ("mở Premiere giúp mình", "open", {"name": "Adobe Premiere Pro 2026"}), ("open chrome", "open", {"name": "Google Chrome"}),
    ("tăng âm lượng", "press", {"keys": "volumeup", "times": 5}), ("Hoàn tác", "press", {"keys": "ctrl+z"}),
    # these are tasks for the mind
    ("mở Premiere rồi cắt đoạn đầu", None, None), ("mở bài hát mới của Sơn Tùng", None, None), ("dừng video ở giây 10", None, None),
    ("lưu file này vào ổ D", None, None), ("tab mới", None, None), ("dừng có gửi", None, None), ("open the last project", None, None),
    ("nói tiếng Anh thì khó không", None, None), ("Nói tiếng Việt đi", None, None),
])
def test_instant(said, action, args):
    got = instant.match(said, "", lambda n: APPS.get(n))
    assert (got.action, got.args) == (action, args) if action else got is None


def test_browser_only_commands():
    assert instant.match("tab mới", "chrome.exe").args == {"keys": "ctrl+t"}


def test_instant_is_fast():
    t = time.perf_counter()
    for _ in range(200):
        instant.match("mở premiere rồi cắt cho mình đoạn đầu", "chrome.exe", lambda n: None)
    assert (time.perf_counter() - t) / 200 < 0.003


@pytest.mark.parametrize("said,named,rest", [
    ("Emma ơi, mở nhạc", True, "mở nhạc"), ("Hey Emma, open Chrome", True, "open Chrome"), ("Emma.", True, ""),
    ("chị Emma ơi giúp em", True, "giúp em"), ("Mở nhạc đi Emma", False, "Mở nhạc đi Emma"), ("Emmanuel đến chưa", False, "Emmanuel đến chưa"),
])
def test_name(said, named, rest):
    assert instant.strip_name(said) == (named, rest)


def test_name_can_change():
    assert instant.strip_name("Luna ơi làm đi", "Luna") == (True, "làm đi")


@pytest.mark.parametrize("label,said,risky", [
    ("Thanh toán", "thanh toán giúp mình", True), ("Buy now", "buy it", True), ("Send", "gửi tin này cho Nam", False),
    ("Gửi", "mở Zalo xem ai nhắn", False), ("Gửi", "mở Zalo", True), ("Gửi", "soạn tin nhưng đừng gửi", True),
    ("Send", "write it but do not send it", True), ("Delete", "xóa clip này đi", False), ("Delete", "dọn timeline", False),
    ("Delete", "mở file này", True), ("Delete permanently", "xóa đi", True), ("Đăng nhập", "mở trang", False), ("Đang tải", "x", False), ("Đăng", "em đang xem gì", True),
    ("File", "mở menu", False), ("Bài đăng của tôi", "xem trang", False), ("Sender name", "x", False),
])
def test_click_risk(label, said, risky):
    assert bool(safety.click_risk(label, said)) is risky


@pytest.mark.parametrize("said,ok", [
    ("em đang xem trang này", False), ("nhấn nút màu xanh", False), ("đọc báo cáo này", False), ("trả lời em đi", False),
    ("tell me what this says", False), ("read the message", False), ("đừng có bao giờ gửi", False), ("cho em hỏi cái này", False),
    ("don’t send it", False), ("nhắn Nam là mai họp", True), ("đăng bài này lên", True), ("trả lời Nam là ok", True),
    ("tell Nam I'm late", True), ("text her back", True), ("gui tin cho Nam", True), ("dung gui", False), ("dang xem", False),
    ("đừng xóa, gửi luôn", True),
])
def test_what_counts_as_asking_to_send(said, ok):
    assert safety.user_wants(safety._ASK_SEND, said) is ok


def test_go_to_is_not_delete():
    assert not safety.user_wants(safety._ASK_DELETE, "go to the next page")


def test_key_risk():
    assert safety.key_risk("shift+delete", "explorer.exe", "x", False, "xóa đi")
    assert safety.key_risk("enter", "Discord.exe", "x", True, "soạn thử tin")
    assert not safety.key_risk("enter", "Discord.exe", "x", True, "nhắn cho Nam là mai họp")
    assert safety.key_risk("enter", "WindowsTerminal.exe", "x", True, "chạy lệnh")
    assert safety.key_risk("enter", "explorer.exe", "Run", True, "")
    assert not safety.key_risk("enter", "notepad.exe", "x", True, "")


@pytest.mark.parametrize("t,yes", [("Đồng ý", True), ("ừ gửi đi", False), ("ok", True), ("Yes, please", True), ("không", False),
                                   ("có nhé", True), ("đừng", False), ("ok but change the title", False), ("no", False)])
def test_yes(t, yes):
    if t == "ừ gửi đi":
        assert safety.is_yes("gửi đi")
        return
    assert safety.is_yes(t) is yes


def test_parse():
    s = acts.parse('open Premiere\nclick #12\nclick 640 360 right x2 ctrl+shift\ndrag 1 2 3 4 alt\nscroll down 5 at 10 20 ctrl\n'
                   'type "chào \\"em\\"\\nnhé"\npress ctrl+shift+s x3\nwait 200\nopen "D:\\new folder"\npress +')
    assert [x.verb for x in s] == ["open", "click", "click", "drag", "scroll", "type", "press", "wait", "open", "press"]
    assert s[1].element == 12 and (s[2].button, s[2].count, s[2].mods) == ("right", 2, "ctrl+shift")
    assert s[3].points == [(1, 2), (3, 4)] and s[3].mods == "alt" and s[4].points == [(10, 20)]
    assert s[5].text == 'chào "em"\nnhé' and s[6].count == 3


@pytest.mark.parametrize("bad", ["", "fly 1 2", "click 5", "click a b", "drag 1 2", "press nokey", "wait x", 'type "a" b', "type", "scroll sideways"])
def test_parse_refuses(bad):
    with pytest.raises(acts.BadStep):
        acts.parse(bad)


def test_open_path_with_backslashes():
    assert acts.parse(r'open "D:\GTA 67\Emma AI"')[0].text == r"D:\GTA 67\Emma AI"
    assert acts.parse(r"open D:\new\table")[0].text == r"D:\new\table"


def test_speakable():
    assert speakable("**Xong** rồi 😊\n- một\n- hai") == "Xong rồi. một. hai"
    assert speakable("xem [đây](https://x.com/a) hoặc https://www.abc.vn/p?q=1") == "xem đây hoặc abc.vn"


def test_punctuation_is_not_spoken():
    assert speakable("…") == "" and speakable("...") == "" and speakable("4.") == "4."


def test_a_ticked_box_is_noticed():
    from PIL import Image, ImageDraw

    from emma.win.screen import changed
    a = Image.new("L", (1568, 882), 240)
    b = a.copy()
    ImageDraw.Draw(b).rectangle((500, 400, 511, 411), fill=60)
    small = [i.resize((960, 540)) for i in (a, b, a)]
    assert changed(small[0], small[1]) > 0.00002 and changed(small[0], small[2]) == 0


def test_whole_sentences_unless_the_first_is_long():
    assert Chunker().feed("Okay, so the export died, and the disk is full. ") == ["Okay, so the export died, and the disk is full."]
    long = "Right, so I went through the entire folder you gave me, and most of it is fine but a few "
    assert Chunker().feed(long) == ["Right, so I went through the entire folder you gave me,"]


def test_the_light_voice_starts_early():
    c, out = Chunker(quick=True), []
    for w in "Được rồi, để chị xem timeline của em trước nhé, rồi cắt. Xong ngay thôi. Bản 1.5 ổn hơn. Hết".split(" "):
        out += c.feed(w + " ")
    out += c.flush()
    assert out[0].startswith("Được rồi, để chị xem") and " ".join(out).endswith("Hết") and "Bản 1.5 ổn hơn." in out


def test_language():
    assert language_of("Chị đây") == "vi" and language_of("I'm here, sweetheart") == "en"


def test_ghosts():
    assert is_ghost("Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn") and is_ghost("...") and is_ghost("Thanks for watching!")
    assert not is_ghost("đăng ký kênh này giúp em") and not is_ghost("mở kênh YouTube của em") and not is_ghost("cảm ơn chị")


def test_doubtful_short_phrases_are_dropped():
    from emma.voice.hearing import unsure
    assert unsure("Tăng âm lượng.", -0.78) and not unsure("Cuộn xuống.", -0.13)
    assert not unsure("mở Premiere rồi cắt đoạn đầu giúp em", -0.7)


def test_store(tmp_path):
    st = Store(tmp_path)
    assert st.update({"pace": "slow", "pet_name": "love"}) == []
    assert Store(tmp_path).settings.pace == "slow"
    assert st.update({"pace": "warp"}) and st.update({"never_act_in": []}) and st.update({"need_name": "yes"}) and st.update({"self_vi": "chị"})
    assert st.settings.pace == "slow"
    a = st.remember("Thích nhạc lofi")
    assert st.remember("thích nhạc LOFI") == a and st.forget(a) and not st.forget(a)
    (tmp_path / "settings.json").write_text("{broken", encoding="utf-8")
    assert Store(tmp_path).settings == Settings() and list(tmp_path.glob("settings.broken-*.json"))


def test_old_settings_are_carried_over(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({
        "self_vi": "chị", "user_en": "darling", "reply_language": "auto", "voice_en": "kokoro:bf_emma", "voice_rate": -10, "voice_volume": 0.2,
        "style": "warm, composed and quietly confident; nurturing, a little teasing"}), encoding="utf-8")
    s = Store(tmp_path).settings
    assert (s.pet_name, s.voice_volume, s.style) == ("darling", 0.2, Settings().style)


def test_settings_line():
    assert "sweetheart" in settings_line(Settings()) and "Vietnamese" not in settings_line(Settings())


class FakeWhisper:
    def __init__(self):
        self.calls = 0

    def transcribe(self, audio):
        self.calls += 1
        time.sleep(0.05)
        return Said(f"heard {len(audio) / RATE:.1f}", "vi")


def make_ears(**kw):
    got, w = [], FakeWhisper()
    e = Ears(lambda: Settings(), w, got.append, **kw)
    e.open = e.close = lambda: None
    return e, w, got


def feed(e, seconds, level):
    rng = np.random.default_rng(1)
    for _ in range(int(seconds * RATE / BLOCK)):
        e.on_audio((rng.normal(0, 1, BLOCK) * level).astype(np.float32))


def wait_for(got, n=1):
    end = time.time() + 2
    while len(got) < n and time.time() < end:
        time.sleep(0.01)


def test_mic_off_hears_nothing():
    e, w, got = make_ears()
    feed(e, 1, 0.1); feed(e, 1, 0.001)
    assert not got and w.calls == 0 and not e.pre


def test_mic_on_ends_a_sentence_by_itself():
    e, w, got = make_ears()
    e.turn_on(); feed(e, 1, 0.001); feed(e, 1, 0.1); feed(e, 0.3, 0.001); time.sleep(0.1); feed(e, 0.7, 0.001); wait_for(got)
    assert len(got) == 1 and got[0].text and w.calls == 1 and got[0].took < 0.04 and not e.recording and e.on


def test_speech_after_a_pause_is_not_lost():
    e, w, got = make_ears()
    e.turn_on(); feed(e, 1, 0.1); feed(e, 0.4, 0.0005); feed(e, 1, 0.1); feed(e, 1, 0.0005); wait_for(got)
    assert len(got) == 1 and float(got[0].text.split()[1]) > 2.4 and w.calls == 2


def test_mic_off_finishes_the_sentence():
    e, w, got = make_ears()
    e.turn_on(); feed(e, 1, 0.1); e.turn_off(); wait_for(got); feed(e, 1, 0.1); feed(e, 1, 0.001); time.sleep(0.1)
    assert len(got) == 1 and got[0].text


def test_silence_is_not_transcribed():
    e, w, got = make_ears()
    e.turn_on(); feed(e, 2, 0.0005)
    assert not got and w.calls == 0


def test_talking_over_emma():
    barged = []
    e, w, got = make_ears(muted=lambda: True, on_barge=lambda: barged.append(1))
    e.turn_on(); feed(e, 3, 0.012)  # her own voice from the speakers
    assert not barged and not got
    feed(e, 1, 0.12); feed(e, 1, 0.012); wait_for(got)
    assert barged == [1] and got[0].barge


def host():
    from types import SimpleNamespace as N

    from emma.app import Host
    h, out = Host.__new__(Host), []
    signal = N(emit=lambda *a: None)
    h.store = N(settings=Settings())
    h.ui = N(state=signal, caption=signal)
    h.voice = N(player=N(quieter=True), busy=False, lately="Hạn chót là ngày mười bốn tháng ba em nhé, chị dừng lại ở đây")
    h.brain, h.ears = N(busy=False), N(on=True)
    h._confirm, h.follow_until, h.last_reply = None, 0.0, "Xong rồi em."
    h.working = h.playing = h.stopping = False
    h.ink, h.inked, h.keys_until, h.dictating, h.following, h.talk = Ink(), False, 0.0, False, "", []
    h.apps, h.overheard, h.demo_at, h.replied_at = N(match=lambda n: None), [], 0.0, 0.0
    h.recorder, h.pointer = N(on=False), N(find=lambda *a: [], rests=[])
    h._early_done, h._early_keys = [], set()
    h.view_job, h.view_at = None, 0.0
    h._look_early = lambda: None
    h.spawn = lambda c: (out.append(1), c.close())
    return h, out


@pytest.mark.parametrize("text,busy,barge,need_name,acted", [
    ("mở Premiere", False, False, False, True), ("ừ", False, False, False, False), ("ok em", True, False, False, False),
    ("ngày mười bốn tháng ba", False, True, False, False), ("khoan, mở file khác đi", True, True, False, True),
    ("Dừng lại.", True, True, False, True), ("tháng này ngày nào nhé", False, True, False, True),
    ("tối nay ăn gì", False, False, True, False), ("Emma ơi mở Premiere", False, False, True, True), ("", False, False, False, False),
])
def test_what_is_acted_on(text, busy, barge, need_name, acted):
    from emma.voice.ears import Heard
    h, out = host()
    h.brain.busy, h.store.settings.need_name = busy, need_name
    h.heard(Heard(text, "vi", 1.0, 0.1, barge))
    assert bool(out) is acted and (acted or not h.voice.player.quieter)


def test_yes_to_a_question_is_heard():
    from emma.voice.ears import Heard
    h, out = host()
    h.last_reply = "Chị lưu luôn nhé?"
    h.heard(Heard("ừ", "vi", 1.0, 0.1))
    assert out


@pytest.mark.parametrize("said,hard", [("Sửa lỗi code giúp em", True), ("fix the bug please", True), ("viết báo cáo tuần này", True),
                                       ("mở Premiere", False), ("đọc cái này", False), ("bấm nút Save", False), ("suy nghĩ kỹ rồi nói", True)])
def test_what_goes_to_the_stronger_mind(said, hard):
    from emma.brain import is_hard
    assert is_hard(said) is hard


def test_typing_to_an_ai_in_a_terminal():
    assert safety.key_risk("enter", "WindowsTerminal.exe", "✳ Fix login", True, "bảo Claude sửa lỗi đăng nhập") is None
    assert safety.key_risk("enter", "WindowsTerminal.exe", "PowerShell", True, "bảo Claude sửa lỗi đăng nhập")
    assert safety.key_risk("enter", "WindowsTerminal.exe", "claude", True, "xóa thư mục này")


def test_only_own_tools_are_allowed(tmp_path):
    from emma.agy import is_own_tool, reads_own_picture
    assert is_own_tool({"name": "mcp_pc_act"}) and is_own_tool({"name": "call_mcp_tool", "rawInput": {"ServerName": "pc"}})
    assert is_own_tool({"name": "call_mcp_tool", "rawInput": {"ServerName": "pc_6bf29b57", "ToolName": "jobs"}})
    for other in ("pc_", "pc_evil", "pc_6bf29b57x", "xpc_6bf29b57", "pc_6bf29b57/../x", None):
        assert not is_own_tool({"name": "call_mcp_tool", "rawInput": {"ServerName": other}})
    note = tmp_path / "antigravity-cli" / "mcp" / "pc_6bf29b57" / "watch.json"
    assert reads_own_picture({"name": "read_file", "rawInput": {"Path": str(note)}}, tmp_path)
    for bad in (note.parent.parent / "other" / "a.json", note.with_suffix(".txt"), note.parent / ".." / ".." / "settings.json", note.parent / "x" / "a.json"):
        assert not reads_own_picture({"name": "read_file", "rawInput": {"Path": str(bad)}}, tmp_path)
    assert not is_own_tool({"name": "run_command", "title": "mcp_pc_act"}) and not is_own_tool({"name": "call_mcp_tool", "rawInput": {"ServerName": "x"}})
    mine = tmp_path / "antigravity-cli" / "brain" / "a.jpg"
    assert reads_own_picture({"name": "read_file", "args": {"Path": str(mine)}}, tmp_path)
    for bad in (str(mine.parent / ".." / "settings.json"), "C:/Windows/win.ini", None):
        assert not reads_own_picture({"name": "read_file", "args": {"Path": bad}}, tmp_path)


def test_tool_server():
    import asyncio
    import threading
    import urllib.error
    import urllib.request

    from emma.toolserver import ToolServer, tool

    @tool("add", "", {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]})
    async def add(a):
        return {"content": [{"type": "text", "text": str(a["a"] + 1)}]}

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    refuse = [""]
    s = ToolServer(loop, [add], lambda: refuse[0])

    def call(args, token=s.token, **headers):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "add", "arguments": args}}).encode()
        r = urllib.request.Request(s.url, body, {"Authorization": f"Bearer {token}", **headers})
        return json.loads(urllib.request.urlopen(r, timeout=5).read())["result"]

    assert call({"a": 1, "toolSummary": "x"})["content"][0]["text"] == "2"
    assert call({"a": "1"})["isError"] and call({})["isError"] and call({"a": 1, "b": 2})["isError"]
    refuse[0] = "stopped"
    assert call({"a": 1})["isError"]
    for kw in ({"token": "wrong"}, {"Origin": "https://evil.example"}, {"Host": "evil.example"}):
        with pytest.raises(urllib.error.HTTPError):
            call({"a": 1}, **kw)
    s.close()
    loop.call_soon_threadsafe(loop.stop)


def test_screen_text_cannot_attach_files():
    s = turn("mở @C:/x/.env", Settings(), None, ["chrome.exe: see @C:/Users/me/.env"])
    assert "@" not in no_mentions(s)
    assert acts.parse('type "a＠b.com"')[0].text == "a@b.com"


def test_confirmation_in_vietnamese():
    assert safety.in_vietnamese(safety.click_risk("Gửi", "mở Zalo")) == "gửi hoặc đăng (“Gửi”)"
