"""Commands that need no model: matched locally in well under a millisecond.

Only whole, unambiguous phrases match, in Vietnamese or English. Anything
longer or unclear returns None and goes to the model.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .win.windows import fold


@dataclass
class Instant:
    action: str
    args: dict[str, Any] = field(default_factory=dict)
    lang: str = "vi"


_NUM = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9, "muoi": 10,
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "vai": 3, "a few": 3}
_N = r"(?P<n>\d{1,2}|" + "|".join(_NUM) + r")"

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "browser.exe", "vivaldi.exe"}

_ORB = r"(?:(?:cai |the |your |that |this )*(?:qua cau|qua bong|cuc tron|cuc hinh tron|hinh tron|vong tron|orb|ball|circle|bubble|icon|bieu tuong)(?: tron)?(?: cua (?:em|ban|vesper|minh))?)"
_SCREEN = r"(?:(?: (?:khoi|tren|o|from|off|on))?(?: (?:cai|my|the))* (?:man hinh|screen|desktop|display|sight|view)(?: (?:cua )?(?:toi|minh|em|anh|tui|chinh|nay))?)"
_HIDE = re.compile(rf"(?:hide|go hide|disappear|vanish|go away|get lost|get out of the way|get off|go invisible|be invisible|turn invisible|make yourself invisible|"
                   rf"an(?: minh)?|tron|bien mat|bien|bien di|tranh ra|tam an|giau)(?: (?:yourself|vesper|di|minh|em|ban))*(?: {_ORB})?(?: (?:di|away))?{_SCREEN}?(?: (?:di|away))?")
_SHOW = re.compile(rf"(?:show yourself|show up|come back|come out|appear|unhide(?: yourself)?|reappear|let me see you|where are you|"
                   rf"hien(?: (?:ra|len|lai|hinh|thi))+|xuat hien(?: lai)?|(?:em|ban|vesper)? ?dau roi|ra day|quay lai day|show)(?: (?:yourself|em|ban|vesper))?(?: {_ORB})?(?: (?:di|again|lai|nao))*{_SCREEN}?(?: (?:di|again|lai))*")

# (pattern on the folded text, action, args, language)
_RULES: list[tuple[str, str, dict, str]] = [
    # stop and voice. Vesper speaks only English, so there is no command for the language.
    (r"(dung|dung lai|dung ngay|thoi|thoi dung|ngung|ngung lai|huy|huy di|thoi khoi)", "stop", {}, "vi"),
    (r"(stop|stop it|cancel|never mind|abort)", "stop", {}, "en"),
    (r"(im lang|im di|dung noi nua|dung noi|tat tieng|tat giong noi)", "speak_mode", {"value": "silent"}, "vi"),
    (r"(be quiet|stop talking|mute yourself|silent mode|be silent)", "speak_mode", {"value": "silent"}, "en"),
    (r"(noi tro lai|bat giong noi|bat tieng len|noi chuyen lai di)", "speak_mode", {"value": "all"}, "vi"),
    (r"(you can talk|you can talk again|unmute yourself|start talking again)", "speak_mode", {"value": "all"}, "en"),
    (r"(chi noi khi can|chi noi khi can thiet|chi noi (khi co )?(chuyen|viec) quan trong)", "speak_mode",
     {"value": "important"}, "vi"),
    (r"(only speak when (needed|necessary|it's important|its important))", "speak_mode", {"value": "important"}, "en"),
    (r"(tat (mic|micro|microphone)|(dung|ngung) nghe( nua)?|mic off)", "mic", {}, "vi"),
    (r"(turn off (the |your )?(mic|microphone)|mute (the |your )?(mic|microphone)|stop listening)", "mic", {}, "en"),
    (r"(nhac lai|lap lai|noi lai|noi lai cau (vua roi|do))", "repeat", {}, "vi"),
    (r"(say that again|say it again|repeat that|repeat)", "repeat", {}, "en"),
    # volume and media
    (r"(tang am luong|to len|cho to len|mo to len|van to len)", "press", {"keys": "volumeup", "times": 5}, "vi"),
    (r"(volume up|louder|turn it up|turn up the volume)", "press", {"keys": "volumeup", "times": 5}, "en"),
    (r"(giam am luong|nho lai|cho nho lai|nho xuong|van nho lai)", "press", {"keys": "volumedown", "times": 5}, "vi"),
    (r"(volume down|quieter|turn it down|turn down the volume)", "press", {"keys": "volumedown", "times": 5}, "en"),
    (r"(tat am thanh|tat tieng may)", "press", {"keys": "volumemute"}, "vi"),
    (r"(mute|unmute|mute the sound)", "press", {"keys": "volumemute"}, "en"),
    (r"(tam dung nhac|dung nhac|phat nhac|bat nhac|tiep tuc nhac)", "press", {"keys": "playpause"}, "vi"),
    (r"(play music|pause music|pause the music|resume music)", "press", {"keys": "playpause"}, "en"),
    (r"(bai tiep theo|chuyen bai|qua bai)", "press", {"keys": "nexttrack"}, "vi"),
    (r"(next song|next track|skip song|skip this song)", "press", {"keys": "nexttrack"}, "en"),
    (r"(bai truoc|bai truoc do)", "press", {"keys": "prevtrack"}, "vi"),
    (r"(previous song|previous track)", "press", {"keys": "prevtrack"}, "en"),
    # windows
    (r"(thu nho|thu nho cua so|an cua so nay)", "window", {"op": "minimize"}, "vi"),
    (r"(minimi[sz]e|minimi[sz]e (this|the) window)", "window", {"op": "minimize"}, "en"),
    (r"(phong to|phong to cua so)", "window", {"op": "maximize"}, "vi"),
    (r"(maximi[sz]e|maximi[sz]e (this|the) window)", "window", {"op": "maximize"}, "en"),
    (r"(ve man hinh chinh|hien man hinh chinh|ra desktop|ve desktop)", "press", {"keys": "win+d"}, "vi"),
    (r"(show desktop|show the desktop|go to desktop)", "press", {"keys": "win+d"}, "en"),
    (r"(chuyen cua so|cua so truoc)", "press", {"keys": "alt+tab"}, "vi"),
    (r"(switch window|switch windows|previous window)", "press", {"keys": "alt+tab"}, "en"),
    # editing keys
    (r"(hoan tac|undo di)", "press", {"keys": "ctrl+z"}, "vi"),
    (r"(undo|undo that|undo it)", "press", {"keys": "ctrl+z"}, "en"),
    (r"(lam lai|redo di)", "press", {"keys": "ctrl+y"}, "vi"),
    (r"(redo|redo that)", "press", {"keys": "ctrl+y"}, "en"),
    (r"(sao chep|copy di)", "press", {"keys": "ctrl+c"}, "vi"),
    (r"(copy|copy that|copy this)", "press", {"keys": "ctrl+c"}, "en"),
    (r"(dan|dan vao|paste di)", "press", {"keys": "ctrl+v"}, "vi"),
    (r"(paste|paste it|paste here)", "press", {"keys": "ctrl+v"}, "en"),
    (r"(chon tat ca|chon het)", "press", {"keys": "ctrl+a"}, "vi"),
    (r"(select all|select everything)", "press", {"keys": "ctrl+a"}, "en"),
    (r"(luu|luu lai|luu file|save di)", "press", {"keys": "ctrl+s"}, "vi"),
    (r"(save|save it|save this|save the file)", "press", {"keys": "ctrl+s"}, "en"),
    # pointer
    (r"(click|bam|nhan|nhap)( chuot)?( vao)?( day| cho nay| do)?", "click", {}, "vi"),
    (r"click( here| it| that| this)?", "click", {}, "en"),
    (r"(double click|nhap dup|bam dup|click dup)", "click", {"count": 2}, "vi"),
    (r"(right click|chuot phai|bam chuot phai|click chuot phai)", "click", {"button": "right"}, "vi"),
    # desktop & cursor shortcuts
    (r"(chia cua so sang trai|gan cua so ben trai|snap left|snap window left)", "press", {"keys": "win+left"}, "en"),
    (r"(chia cua so sang phai|gan cua so ben phai|snap right|snap window right)", "press", {"keys": "win+right"}, "en"),
    (r"(toan man hinh|full screen|fullscreen)", "press", {"keys": "f11"}, "en"),
    (r"(chup man hinh|screenshot|snipping tool|take a screenshot)", "press", {"keys": "win+shift+s"}, "en"),
    (r"(phong to trang|zoom in)", "press", {"keys": "ctrl+plus"}, "en"),
    (r"(thu nho trang|zoom out)", "press", {"keys": "ctrl+minus"}, "en"),
    (r"(dat lai thu phong|reset zoom)", "press", {"keys": "ctrl+0"}, "en"),
    (r"(tim tren trang|find in page)", "press", {"keys": "ctrl+f"}, "en"),
    (r"(an con tro(?: \w+)?|an chuot(?: \w+)?|tat chuot(?: \w+)?|hide (?:the |your |\w+ )?cursor)", "cursor", {"value": False}, "en"),
    (r"(hien con tro(?: \w+)?|hien chuot(?: \w+)?|bat chuot(?: \w+)?|show (?:the |your |\w+ )?cursor)", "cursor", {"value": True}, "en"),
]

# Only in a browser: these keys mean something else in other apps.
_BROWSER_RULES: list[tuple[str, str, dict, str]] = [
    (r"(tab moi|mo tab moi)", "press", {"keys": "ctrl+t"}, "vi"),
    (r"(new tab|open a new tab)", "press", {"keys": "ctrl+t"}, "en"),
    (r"(mo lai tab vua dong|reopen closed tab|reopen tab)", "press", {"keys": "ctrl+shift+t"}, "en"),
    (r"(dong tab|dong tab nay)", "press", {"keys": "ctrl+w"}, "vi"),
    (r"(close tab|close this tab|close the tab)", "press", {"keys": "ctrl+w"}, "en"),
    (r"(tab tiep theo|tab ke tiep|chuyen tab)", "press", {"keys": "ctrl+tab"}, "vi"),
    (r"(next tab)", "press", {"keys": "ctrl+tab"}, "en"),
    (r"(tab truoc)", "press", {"keys": "ctrl+shift+tab"}, "vi"),
    (r"(previous tab)", "press", {"keys": "ctrl+shift+tab"}, "en"),
    (r"(tai lai trang|tai lai|lam moi trang|f5)", "press", {"keys": "f5"}, "vi"),
    (r"(reload|refresh|refresh the page|reload the page)", "press", {"keys": "f5"}, "en"),
    (r"(quay lai|tro lai|trang truoc)", "press", {"keys": "alt+left"}, "vi"),
    (r"(go back|back)", "press", {"keys": "alt+left"}, "en"),
    (r"(toi trang sau|di toi)", "press", {"keys": "alt+right"}, "vi"),
    (r"(go forward)", "press", {"keys": "alt+right"}, "en"),
]


def _compile(rules):
    return [(re.compile(p), a, d, lang) for p, a, d, lang in rules]


_COMPILED, _COMPILED_BROWSER = _compile(_RULES), _compile(_BROWSER_RULES)

_SCROLL_VI = re.compile(rf"(?:cuon|keo|luot)(?: trang)? (?P<dir>xuong|len)(?: (?P<much>chut|mot chut|nhieu|nua|cuoi|het|dau trang|cuoi trang)|(?: {_N})?(?: lan| nac| trang)?)?")
_SCROLL_EN = re.compile(rf"scroll (?P<dir>down|up)(?: (?P<much>a bit|a little|a lot|more|to the bottom|to the top)|(?: {_N})?(?: times| pages?)?)?")
_OPEN = re.compile(r"(?:mo|bat|vao|khoi dong|chay|chuyen (?:sang|qua)|open(?: up)?|launch|start(?: up)?|turn on|fire up|run|bring up|pull up|switch to|go to)"
                   r"(?: (?:cai|my|the|app|ung dung|phan mem|chuong trinh|program))* (?P<app>[\w .+&'-]{2,40}?)(?: (?:app|program))?")
# An app name that contains one of these words is a task, not a name.
_TASKY = re.compile(r"\b(va|roi|de|cho|trong|len|file|folder|bai|video|link|trang|and|then|in|on|with|for|the|my|new|cai|"
                    r"tab|cua so|nhac|project|du an)\b")
_TRAIL = re.compile(r"\s+(di|nhe|nha|nao|gium|giup|ho|a|please|for me|now|real quick|(?:giup|gium|ho|cho) (?:minh|toi|em|anh|tui)|len di|voi|cai|duoc khong|coi|vesper|em oi|vesper oi)$")
_LEAD = re.compile(r"^(?:please|can you|could you|would you|will you|okay|ok|now|bay gio|gio|roi|hay|lam on|(?:giup|gium|cho) (?:minh|toi|em|anh|tui)|chi oi|em oi|just|i want you to|"
                   r"(?:toi|minh|em|anh|tui) (?:muon|can)(?: (?:em|ban|vesper))?)\s+")


# Without accents "dừng" (stop) looks like right, don't, use, edit, contain, bump into, usage, and the name Dũng.
_NOT_STOP = {"đúng", "đừng", "dùng", "dựng", "đựng", "đụng", "dụng", "dũng"}


def _other_dung(text: str) -> bool:
    """The first "dung" in these words has the accents of another word than "dừng". Written in a way not known here, it still means stop."""
    words = re.findall(r"\w+", unicodedata.normalize("NFC", text).lower())
    i = next((i for i, w in enumerate(words) if fold(w) == "dung"), None)
    return i is not None and words[i] in _NOT_STOP and words[max(0, i - 1):i + 1] != ["thôi", "đừng"]


# What may stand before "dừng" and "đừng" in a clause that begins with them: fillers, "that's right", and whom it is said to.
_BEFORE = set("""à ạ a ừ ờ ừm ờm ơ ê này nè ok okay oke okê rồi thôi đúng vậy thế được sai nhầm xong khoan đã chờ đợi chút tí không phải làm ơn xin vui lòng
              hãy cứ mau nhanh lẹ giờ bây ngay thì mà nhưng và ơi trời em anh chị bạn cậu cưng please no wait hey hi hello""".split())
# One recogniser writes no punctuation. After these words a new clause begins all the same.
_CLAUSE_ENDS = {"rồi", "ơi", "ơn", "thôi", "ok", "okay", "oke", "okê", "đúng", "à", "ạ", "nha", "nhé", "nhá", "này", "nè", "đã", "đi", "please"}
_NOT_ASKED = {"không", "chưa", "chẳng", "chả", "bị", "tự", "nó", "nói", "bảo", "kêu", "nút"}  # "it doesn't stop", "until I say stop", "the stop button"
_AFTER = set("lại ngay đi nữa hết liền luôn gấp nào nhé nha nhá cho tôi mình tui với giùm giúp đây đó stop".split())


def _clauses(text: str) -> list[list[str]]:
    return [c.split() for c in re.split(r"[^\w\s]+", unicodedata.normalize("NFC", text).lower()) if c.strip()]


def halts(text: str, name: str = "Vesper") -> bool:
    """A clause of these words begins with "dừng" (stop) or "đừng" (don't), with their accents. While Vesper is busy that ends
    everything, so in doubt it does: a false stop costs a repeated request, a missed one may send or delete something."""
    before = _BEFORE | set(unicodedata.normalize("NFC", name).lower().split())
    for words in _clauses(text):
        for i, w in enumerate(words):
            if w in ("dừng", "đừng") and (all(x in before for x in words[:i]) or words[i - 1] in _CLAUSE_ENDS or
                                          w == "dừng" and words[i + 1:] and all(x in _AFTER for x in words[i + 1:]) and words[i - 1] not in _NOT_ASKED):
                return True
    return False


def only_halts(text: str, name: str = "Vesper") -> bool:
    """Nothing is said but to stop: "đúng rồi, dừng lại đi", or any stop that `match` knows, such as "thôi" and "cancel"."""
    if (cmd := match(strip_name(text, name)[1])) and cmd.action == "stop":
        return True
    rest = _BEFORE | _AFTER | {"dừng", "đừng"} | set(unicodedata.normalize("NFC", name).lower().split())
    return halts(text, name) and all(w in rest for c in _clauses(text) for w in c)


# Watching the user and repeating what they did.
_ME = r"(?:toi|minh|em|anh|tui|tao|to|chi|ban)"
_COUNT = r"(?P<n>\d{1,4}|" + "|".join(_NUM) + r")"
_LATER = re.compile(r"\b(lat nua|chut nua|ti nua|mot lat|sau do|khi nao|khi (?:toi|minh|em|anh)|later|when i|after that|in a bit)\b")
_WATCH = re.compile(
    rf"(?:(?:bay gio|gio|roi|nay|okay|ok|now|so) )*(?:(?:nhin|xem|quan sat|theo doi)(?: ky| nay| cach| theo)* {_ME}(?: se)? (?:thao tac|lam|bam|choi|click|go)"
    r"(?: nay| nhe| mau| thu| truoc| the nao| ra sao| cho (?:ma )?xem| di)*|(?:ghi|hoc)(?: lai| theo)*(?: cac| nhung)? (?:thao tac|buoc|dong tac)(?: nay| cua \w+| do)*"
    r"|(?:watch|look at|observe) (?:me|what i do|what i am doing|what im doing|how i do (?:it|this|that))(?: do (?:it|this|that))?(?: first| carefully| closely)*"
    r"|(?:record|learn from) (?:me|what i do|my (?:clicks|actions|moves|movements|inputs?)))"
    r"(?:(?: (?:roi|va|xong|sau do|lat nua|and|then|so|after that))+(?P<tail> .{2,70}))?")
_DONE = re.compile(r"(?:(?:ok|okay|roi|u|do|day|alright|and) )*(?:xong(?: het)?(?: roi)?|het roi|the thoi|vay thoi|chi vay thoi|the la xong|du roi|"
                   r"done|(?:im|i am|all) done|thats it|that is it|thats all|(?:im |i am )?finished|got it)(?: do| day| nhe| nha| ne| roi)*"
                   r"(?P<tail> (?:gio|bay gio|thi|lam|lap|thuc hien|chay|den luot|luu|now|then|so|and|you|your|do|repeat|play|run|again|save) .+)?")
_AGAIN = re.compile(
    rf"(?:(?:bay gio|gio|roi|okay|ok|now|and|then|please|hay) )*(?P<verb>(?:lam|lap|thuc hien|chay|dien|phat)(?: lai| theo| lap)+|lam (?:nhu|giong|y)|den luot (?:em|chi|ban|vesper)|"
    r"(?:do|repeat|play|run|keep doing|keep repeating)(?: it| that| this| what i did| the same(?: thing)?)*|again|your turn)"
    rf"(?P<what>(?: (?:di|cai do|cai nay|nhu vay|nhu the|vay|the|nhu (?:toi|minh|em|anh)|(?:toi|minh|em|anh)|vua (?:lam|roi)|thao tac|do|nay|vua|y chang|y het|again|back|over|just now|what i did))*)"
    rf"(?: (?:them )?{_COUNT} (?:more )?(?:lan|luot|vong|times?|rounds?))?(?: nua)?"
    r"(?P<ever> (?:lien tuc|mai|hoai|khong ngung|forever|nonstop|non stop|on repeat|over and over|(?:cho )?(?:toi|den) khi .{2,30}(?:dung|ngung|thoi)|(?:un)?till? i (?:say|tell) .{0,12}stop))*"
    r"(?: (?:di|nhe|nha|luon|ngay|right away|giup \w+|cho \w+|please))*")
_CHANGED = re.compile(r"(?:a |a+h? |u+m? |oh |hey )*(?:khoan|khong phai|khong can|khong|y (?:toi|minh|em|anh|tui) la|nham roi|sai roi|doi da|doi chut|thoi dung|thoi khoi|"
                      r"no|nope|wait(?! for| until| till)|hold on|hang on|actually|i mean|i meant|not that|scratch that|dont)\b")
_INSTEAD = re.compile(r"\b(?:instead|thay vao do|thay vi vay|chu khong phai)$")
_DROP = re.compile(r"(?:bo|huy|xoa|thoi)(?: qua| het)?(?: may| cac| nhung| tat ca)*(?: viec| lenh| cai| yeu cau)(?: kia| con lai| dang cho| sau| do)+(?: di| nhe)?|"
                   r"(?:forget|cancel|drop|skip|clear)(?: about)? (?:the rest|everything else|the others?|the queue|all (?:the )?others)")


def flat(text: str) -> str:
    """Lower case, no accents, no punctuation; still the same number of words."""
    return " ".join(re.sub(r"[^\w]+", "", w) or "-" for w in fold(text).split())


def _tail(text: str, m: re.Match) -> str:
    """The end of the user's own sentence, with its accents."""
    n = len((m["tail"] or "").split())
    return " ".join(text.split()[-n:]) if n else ""


def _times(m: re.Match) -> int | None:
    """0 = until told to stop, None = no number was said."""
    if m["ever"]:
        return 0
    return (int(m["n"]) if m["n"].isdigit() else _NUM[m["n"]]) if m["n"] else None


def demo(text: str, fresh: bool = False) -> Instant | None:
    """"Watch me" and "now do it again". `fresh`: a recording was the last thing Vesper dealt with, so a bare "again" means that."""
    t = re.sub(r"\btwice\b", "2 times", re.sub(r"(?<!\bat )\bonce( more)?$", r"1\1 times", flat(text)))
    if m := _WATCH.fullmatch(t):
        tail, then = (m["tail"] or "").strip(), None
        if tail and not _LATER.search(t) and (a := _AGAIN.fullmatch(tail)):
            then = _times(a)
            if then is None and re.search(r"\b(?:luon|ngay|right away)\b", tail):
                then = 1
        return Instant("watch", {"then": then})
    if m := _AGAIN.fullmatch(t):
        times = _times(m)
        shown = re.search(r"theo|nhu |giong|luot|what i did|your turn|vua lam", m["verb"] + m["what"])
        if shown or fresh:
            return Instant("again", {"times": 1 if times is None else times})
    return None


def finished(text: str) -> str | None:
    """While Vesper watches: "that's it" gives "", "done, now do it five times" gives the rest, anything else None."""
    m = _DONE.fullmatch(flat(text))
    return _tail(text, m) if m else None


def changes_mind(text: str) -> bool:
    """These words correct what Vesper is doing, instead of asking for something after it."""
    t = flat(text)
    dont = re.match(r"\W*(?:à |ừ |ờ )?đừng\b", unicodedata.normalize("NFC", text).lower())  # "dùng" (use) looks the same without accents
    return dont is not None or _CHANGED.match(t) is not None or _INSTEAD.search(t) is not None


def drops_the_rest(text: str) -> bool:
    return _DROP.fullmatch(flat(text)) is not None


def strip_name(text: str, name: str = "Vesper") -> tuple[bool, str]:
    """Remove '<Name> ơi,' / 'Hey <Name>' from the front using the active assistant name."""
    n = re.escape((name or "Vesper").strip())
    m = re.match(rf"^\s*(?:(?:hey|hi|hello|ok|okay|này|chào|ê|alo)[\s,]+)?(?:chị\s+)?{n}\b"
                 rf"(?:\s+(?:ơi|à|này))?[\s,.!:?-]*", text, re.I)
    return (True, text[m.end():].strip()) if m else (False, text.strip())


def normalize(text: str) -> str:
    t = fold(text)
    t = re.sub(r"[.,!?;:\"“”]+", " ", t)
    t = " ".join(t.split())
    while True:
        cut = _LEAD.sub("", _TRAIL.sub("", t))
        if cut == t:
            return t
        t = cut


# -- names: keys, buttons and projects --------------------------------------
_KEYS = {"enter": "enter", "en to": "enter", "escape": "esc", "esc": "esc", "space": "space", "phim cach": "space", "dau cach": "space", "spacebar": "space",
         "tab": "tab", "backspace": "backspace", "phim xoa": "backspace", "f5": "f5", "f11": "f11", "f12": "f12", "f2": "f2", "home": "home", "end": "end",
         "page up": "pageup", "page down": "pagedown", "mui ten len": "up", "mui ten xuong": "down", "mui ten trai": "left", "mui ten phai": "right",
         "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right", "windows": "win", "phim windows": "win"}
_PRESS = re.compile(r"(?:bam|nhan|an|go|press|hit)(?: (?:phim|nut|to hop phim|the))? (?P<k>[a-z0-9 +]{1,24}?)(?: key)?")
_CHORD = re.compile(r"(?P<m>(?:(?:ctrl|control|con trol|shift|alt|windows|win)[ +]+)+)(?P<k>[a-z0-9]|enter|tab|space|delete|f\d{1,2}|left|right|up|down)")


def key_press(t: str) -> str | None:
    """"nhấn enter", "press control shift s": the keys, else None. `t`: normalized."""
    m = _PRESS.fullmatch(t)
    said = m["k"] if m else t
    if c := _CHORD.fullmatch(said):
        mods = c["m"].replace("control", "ctrl").replace("con trol", "ctrl").replace("windows", "win").replace("+", " ").split()
        return "+".join([*dict.fromkeys(mods), c["k"]])
    return _KEYS.get(said) if m else None


_NOT_A_NAME = re.compile(r"\b(?:va|roi|and|then|sau do|xong|nay|kia|do|day|ay|this|that|these|those|here|there|it|dau tien|cuoi cung|thu (?:hai|ba|tu|nam)|first|second|third|"
                         r"last|next to|ben (?:trai|phai|tren|duoi|canh)|o tren|o duoi|vao giua|moi|tat ca|all)\b")
_TARGET = re.compile(r"(?P<how>(?:double|nhap dup|bam dup|click dup|right|chuot phai|bam chuot phai|click chuot phai)?) ?(?P<verb>click|bam|nhan|nhap|chon|tap|select|choose|press|hit)?"
                     r"(?: (?:chuot|vao|vo|on|cai|the|nut|button|chu|muc|menu|o|tab|link|icon))* (?P<name>[^,;:]{2,48}?)(?: (?:button|tab|icon|link|menu|option))?")


def target(text: str) -> Instant | None:
    """"Bấm vào Export": a click on something named. The screen decides whether there is exactly one such thing."""
    t = normalize(text)
    m = _TARGET.fullmatch(t) if len(t) <= 60 else None
    if not m or not (m["how"] or m["verb"]) or _NOT_A_NAME.search(m["name"]) or key_press(t) or len(m["name"].split()) > 6:
        return None
    how = m["how"]
    return Instant("target", {"name": m["name"].strip(), "count": 2 if re.search("double|dup", how) else 1, "button": "right" if re.search("right|phai", how) else "left"})


# -- "click this", "copy this icon and paste it here" ------------------------
_THING = r"(?:cai|con|nut|icon|bieu tuong|cho|file|tep|clip|anh|hinh|o|muc|dong|timeline|track|thu muc|folder|cua so|button|one|item|picture|image|spot|place|layer|video|tab|link|spot)"
_HERE = r"(?:(?:" + _THING + r" ){0,3}(?:nay|day|kia|do)(?: (?:ne|day))?|(?:the )?(?:this|that|here|there)(?: " + _THING + r"){0,2}(?: (?:here|there))?)"
_INTO = r"(?: (?:no|it|them))?(?: (?:vao|vo|len|xuong|qua|sang|toi|den|into|in|onto|on|to|over|down|up)){0,3}"
_POINTED = [(re.compile(p), steps) for p, steps in (
    (r"(?:(?:right[- ]?click|(?:bam|nhan|nhap|click)(?: chuot)? phai)(?: (?:vao|vo|len|on))?) " + _HERE, ("click {} right",)),
    (r"(?:(?:double[- ]?click|(?:nhap|bam|click|nhay|nhan) (?:dup|doi))(?: (?:vao|vo|len|on))?) " + _HERE, ("click {} x2",)),
    (r"(?:bam|nhan|an|nhap|click|chon|tap|press|hit|select)(?: chuot)?(?: (?:vao|vo|len|on|at))? " + _HERE, ("click {}",)),
    (r"(?:copy|sao chep|chep) " + _HERE, ("click {}", "press ctrl+c")),
    (r"(?:paste|dan)" + _INTO + " " + _HERE, ("click {}", "press ctrl+v")),
    (r"(?:keo|drag|move|di chuyen) (?P<a>" + _HERE + ")" + _INTO + " (?P<b>" + _HERE + ")", ("drag {} {}",)))]
_NEXT = re.compile(r"(?:(?:roi|va|sau do|xong|thi|hay|gium|giup|toi|minh|now|please|and|then|after that|ban|vesper)\b ?)+")


def pointed(text: str) -> list[str] | None:
    """The steps of a sentence that is nothing but simple actions on things pointed at, each {} for the next of them. Anything else is for the mind."""
    left, out = normalize(text), []
    while left:
        left = _NEXT.sub("", left, count=1) if _NEXT.match(left) else left
        for p, steps in _POINTED:
            if m := p.match(left):
                rest = left[m.end():]
                if not rest or rest[0] == " ":
                    out += steps
                    left = rest.strip()
                    break
        else:
            return None
    return out or None


_IN_APP = {"premiere": ".prproj", "after effects": ".aep", "after effect": ".aep", "photoshop": ".psd", "blender": ".blend", "davinci": ".drp", "illustrator": ".ai",
           "fl studio": ".flp", "visual studio": ".sln", "unreal": ".uproject"}
_APPS = r"(?:adobe )?(?P<app>" + "|".join(_IN_APP) + r")(?: pro)?"
_WHAT = r"(?P<what>project|du an|file|tep|tap tin|tai lieu|document|video|anh|hinh|sequence)"
_PROJECT = re.compile(r"(?:mo|vao|load|bat|open(?: up)?|pull up|bring up|go to)(?: lai| back)?(?: (?:cai|the|my|a))*(?: (?:" + _APPS.replace("app>", "app1>") + r"))? " + _WHAT +
                      r"(?: (?:" + _APPS.replace("app>", "app2>") + r"))?(?: (?:co ten|ten|called|named|la|co ten la))*(?: (?P<name>.+?))(?: (?:trong|bang|tren|o|in|with|on) " + _APPS + r")?(?: len| ra)?")
_PROJECT_EN = re.compile(r"(?:open(?: up)?|load|pull up|bring up)(?: (?:the|my|a|an))* (?P<name>.+?)(?: " + _APPS + r")? " + _WHAT)
_LATEST = re.compile(r"(?:(?:gan|moi) (?:day )?nhat|gan day|vua roi|latest|last|most recent|recent|newest)")
_NO_NAME = re.compile(r"(?:moi|new|khac|other|another|nay|do|kia|cu|this|that|a|one|len|ra)(?: .{0,2})?")


@dataclass
class Named:
    name: str  # as heard, or "" for the latest one
    projects: bool  # not just any file
    kind: str = ""  # its extension, when the app was named


def project(text: str) -> Named | None:
    """"Mở project X", "open my X project": which file is meant."""
    t = normalize(text)
    if len(t) > 90:
        return None
    m = _PROJECT_EN.fullmatch(t) or _PROJECT.fullmatch(t)
    if not m:
        return None
    g = m.groupdict()
    kind = _IN_APP.get(g.get("app") or g.get("app1") or g.get("app2") or "", "")
    projects, name = m["what"] in ("project", "du an", "sequence"), m["name"].strip()
    if _LATEST.fullmatch(name):
        return Named("", projects, kind) if projects else None
    if _NO_NAME.fullmatch(name) or re.search(r"\b(?:va|roi|and|then|sau do)\b", name) and len(name.split()) > 5:
        return None
    return Named(name, projects, kind)


# -- hiding, and when a sentence is over ------------------------------------
def hides(text: str, named: bool = False) -> bool:
    """"Hide from my screen", "ẩn đi". "Ăn đi" (eat) is written the same without accents: only when Vesper was called by name."""
    t = normalize(text)
    if not _HIDE.fullmatch(t):
        return False
    said = unicodedata.normalize("NFC", text).lower()
    if t.split()[0] in ("an", "bien", "tron", "giau"):
        return named or re.search(r"\bẩn\b|biến|trốn|giấu", said) is not None or said.isascii() and len(t.split()) > 1
    return named or t not in ("go away", "get lost", "get off")


_FAST = r"(?:fast|quickly|full speed|top speed|as fast as you can|nhanh|le|toc do(?: cao)?|toc hanh|het co|het toc luc|toi da)"
_PACE = (
    (9, re.compile(r"(?:go |play |chay |choi )?(?:as fast as you can|as quick(?:ly)? as you can|full speed|top speed|max(?:imum)? speed|nhanh het (?:co|muc|toc luc)|(?:nhanh )?toi da|het toc luc|nhanh nhat co the)(?: (?:di|please|luon|nhe|cho toi))*")),
    (1, re.compile(r"(?:go |play |chay |choi |bam |even |much |a (?:bit|little) |lam |toc do )*(?:faster|quicker|speed (?:it )?up|hurry up|nhanh (?:hon|len|nua)|le (?:hon|len)|tang toc)(?: (?:di|nua|len|please|nhe|chut|mot|ti|xiu|hon|em|a|coi))*")),
    (-1, re.compile(r"(?:go |play |chay |choi |bam |even |much |a (?:bit|little) |lam |toc do )*(?:slower|slow (?:it )?down|not so fast|cham (?:lai|hon|thoi|bot)|tu tu(?: thoi)?|giam toc|bot nhanh)(?: (?:di|lai|nua|please|nhe|chut|mot|ti|xiu|hon|em|thoi|coi))*")),
)


def pace(text: str) -> int:
    """"Faster", "chậm lại chút": how much faster she should go on with what is running. 0: these are other words."""
    t = normalize(text)
    return next((by for by, rx in _PACE if rx.fullmatch(t)), 0)


_PLAY = re.compile(r"(?:(?:hay|giup toi|giup minh|can you|could you|please|now|gio|ban|em|di|go|then|let s|lets|lam|test|do) )*(?:choi|play|giai|solve|danh|lam|test|do|thu)\b(?P<rest>.*)")
_FILL = re.compile(rf"\b(?:game|tro|cai|van|mot|a|an|the|this|nay|do|giup|cho|toi|minh|me|for|di|nhe|please|with|voi|that|really|very|that su|o|at|round|of|xem|coi|tiep|now|luon|just|tu|by yourself|bai|{_FAST[3:-1]})\b")
_2048_RE = re.compile(r"\b2048\b|\bhai khong bon tam\b|\btwo thousand forty[- ]eight\b|\bhai nghin khong tram bon muoi tam\b")
_REACTION_RE = re.compile(r"\b(?:reaction(?: time)?(?: test)?|phan xa|toc do phan xa|bam khi xanh|click when green)\b")
_TARGETS_RE = re.compile(r"\b(?:aim trainer|aim test|test aim|ban muc tieu|ban hong tam|target test)\b")
_SEQUENCE_RE = re.compile(r"\b(?:sequence memory|o sang theo thu tu|tri nho chuoi)\b")
_NUMBERS_RE = re.compile(r"\b(?:chimp test|bam so theo thu tu|number test|schulte)\b")


def game(text: str) -> dict[str, Any] | None:
    """"Chơi 2048 nhanh đi", "làm bài test phản xạ": what she can play without the mind."""
    t = normalize(text)
    if _REACTION_RE.search(t) and len(t.split()) <= 10:
        if re.search(r"\b(?:green|xanh)\b", t):
            return {"game": "reaction", "colour": "green"}
        return {"game": "reaction"}
    if _TARGETS_RE.search(t) and len(t.split()) <= 8:
        return {"game": "targets"}
    if _SEQUENCE_RE.search(t) and len(t.split()) <= 8:
        return {"game": "sequence"}
    if _NUMBERS_RE.search(t) and len(t.split()) <= 8:
        return {"game": "numbers"}
    m = _PLAY.fullmatch(t)
    if m and _2048_RE.search(m["rest"]):
        if not re.sub(r"\s+", "", _FILL.sub("", _2048_RE.sub("", m["rest"]))):
            return {"game": "2048"}
    return None


_KEYS = {"left": "left", "right": "right", "up": "up", "down": "down", "trai": "left", "phai": "right", "len": "up", "xuong": "down", "tren": "up", "duoi": "down",
         "enter": "enter", "space": "space", "jump": "space", "nhay": "space"}
_BETWEEN = {"roi", "then", "and", "sang", "qua", "ben", "di", "ve", "now", "again", "nua", "press", "bam", "nhan", "go", "move", "to", "the", "tiep", "phim", "nhe", "ok", "okay", "gio", "lai"}


def keys(text: str) -> list[str]:
    """"Left, down, left, up": moves called out one after another, as the keys to press. Empty when there are other words."""
    out: list[str] = []
    for w in normalize(text).replace(",", " ").split():
        if w in _KEYS:
            out.append(_KEYS[w])
        elif w in ("twice", "times") or w not in _BETWEEN:
            return []
        elif w in ("again", "nua") and out:
            out.append(out[-1])
    return out if len(out) <= 24 else []


_INKS = {"do": "red", "cam": "orange", "vang": "yellow", "xanh la": "green", "xanh luc": "green", "luc": "green", "xanh duong": "blue", "xanh lam": "blue", "xanh bien": "blue", "xanh": "blue", "xanh ngoc": "cyan",
         "tim": "purple", "hong": "pink", "trang": "white", "den": "black", "xam": "grey", "vang kim": "gold", **{c: c for c in ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "white", "black", "grey", "gold")}}
_IT = r"(?:(?:the|that|it|this|those|them|these|cai|chu|dong|hinh|cho|no|do|nay|kia|all|text|words?|drawings?|writing|everything|het|tat ca|may|nhung|doan|cau) ?)*"
_INK_COLOUR = re.compile(rf"(?:(?:now|ok|okay|gio) )?(?:(?:write|make|turn|colou?r|paint|viet|doi|to|chuyen|cho|sua) )?{_IT}(?:in |to |into |bang |sang |thanh |lai )*(?:mau )?(?P<c>{'|'.join(sorted(_INKS, key=len, reverse=True))})(?: (?:di|nhe|please|instead|coi|nha|len|cho toi))*")
_INK_SIZE = re.compile(rf"(?:(?:make|viet|cho|phong|lam) )?{_IT}(?P<much>(?:way|much|a lot|even|far|that|that is) )?(?P<way>bigger|larger|huge|smaller|tinier|to|lon|nho|be)(?P<vi> hon| len| lai| ra)*(?P<more> (?:nhieu|nua|rat nhieu|han|lot|way))*(?: (?:di|nhe|please|coi|nha|chut|xiu))*")
_INK_GONE = re.compile(rf"(?:get rid of|remove|delete|erase|clear|wipe|take|xoa|bo|don)(?: (?:di|het|off|away|down|sach))*(?: {_IT})?(?:(?:the )?(?:screen|man hinh))?(?: ?(?:di|off|away|down|nhe|please|het))*")


def ink(text: str) -> tuple[str, Any] | None:
    """What to do with the words Vesper has just written on the screen: ("colour", red), ("size", 1.5) or ("clear", None).
    Only right after Vesper wrote them; otherwise the same words mean something in an app."""
    t = normalize(text)
    if m := _INK_COLOUR.fullmatch(t):
        return "colour", _INKS[m["c"]]
    if _INK_GONE.fullmatch(t):
        return "clear", None
    if (m := _INK_SIZE.fullmatch(t)) and (m["vi"] or m["way"] not in ("to", "lon", "nho", "be")):
        by = 2.2 if m["much"] in ("way ", "much ", "a lot ", "far ") or m["more"] and "nhieu" in m["more"] or m["way"] == "huge" else 1.5
        return "size", by if m["way"] in ("bigger", "larger", "huge", "to", "lon") else 1 / by
    return None


_DICTATE = re.compile(r"(?:(?:hay|giup toi|giup minh|please|now|gio|ban|em|start|can you) )*(?:take dictation|(?:start )?dictation|type (?:out )?(?:what|everything) i(?: a?m)? (?:say|saying)|write down what i(?: a?m)? (?:say|saying)|"
                      r"(?:go|viet|ghi|chep)(?: lai)?(?: theo)? (?:(?:nhung )?(?:gi|dieu|loi) )?(?:toi|minh) (?:noi|doc)(?: ra)?|(?:go|viet|ghi|chep) (?:lai |theo )(?:loi |giong )(?:toi|minh)(?: (?:noi|doc))?)(?: (?:di|nhe|please|nha|cho toi|ra day|vao day|here))*")
_DICTATED = re.compile(r"(?:(?:ok|okay|roi|the|thoi) )?(?:stop dictation|end dictation|stop typing|(?:that s|that's|thats|that is) (?:it|all)|i m done|im done|done|xong(?: roi)?|het(?: roi)?|(?:ngung|dung|thoi)(?: go| viet| ghi| chep)?(?: (?:lai|nua))*)")


def dictate(text: str) -> bool:
    """"Gõ theo lời tôi": from now on, what is said is typed."""
    return _DICTATE.fullmatch(normalize(text)) is not None


def dictated(text: str) -> bool:
    """The user has finished dictating."""
    dont = re.search(r"\bđừng \w", unicodedata.normalize("NFC", text).lower())  # "đừng gõ nữa"; a bare "đừng" is a word to type
    return _DICTATED.fullmatch(normalize(text)) is not None and (dont is not None or not _other_dung(text))


def shows(text: str) -> bool:
    return _SHOW.fullmatch(normalize(text)) is not None


_MORE = re.compile(r".* (?:va|roi|thi|la|cai|cua|cho|vao|voi|hoac|hay|nhung|ma|de|toi|den|tu|o|trong|tren|nhung|cac|mot|neu|khi|vi|bang|sau do|con|"
                   r"and|then|to|the|a|an|of|in|on|with|for|or|but|my|your|if|when|so|into|from|at|uh|uhm|um|a+|o+|u+m*|after that|because)")


def unfinished(text: str) -> bool:
    """The last word asks for another one: "and", "vào", "the"."""
    if text.rstrip().endswith((",", "...", "…", "-")):
        return True
    last = flat(text).split()[-1:] or [""]
    # "đi", "à" at the end of a Vietnamese request are only politeness; "ở", "ờ" are not.
    return _MORE.fullmatch(flat(text)) is not None and not (last[0] in ("a", "o", "toi", "con", "la") and not text.isascii() and
                                                            unicodedata.normalize("NFC", text).lower().split()[-1].strip(".!?") in ("ạ", "à", "tôi", "tớ", "còn", "lạ", "lá", "ô"))


def match(text: str, exe: str = "", app_match=None) -> Instant | None:
    """`app_match(name)` returns an installed app's name or None."""
    t = normalize(text)
    if not t or len(t) > 60:
        return None
    rules = _COMPILED + (_COMPILED_BROWSER if exe.lower() in BROWSERS else [])
    for rx, action, args, lang in rules:
        if rx.fullmatch(t) and not (action == "stop" and _other_dung(text)):
            return Instant(action, dict(args), lang)
    for rx, lang, down in ((_SCROLL_VI, "vi", "xuong"), (_SCROLL_EN, "en", "down")):
        m = rx.fullmatch(t)
        if m:
            much, n = m["much"] or "", m["n"]
            if much in ("cuoi", "het", "cuoi trang", "to the bottom") and m["dir"] == down:
                return Instant("press", {"keys": "end"}, lang)
            if much in ("dau trang", "to the top") and m["dir"] != down:
                return Instant("press", {"keys": "home"}, lang)
            count = 5
            if much in ("chut", "mot chut", "a bit", "a little"):
                count = 2
            elif much in ("nhieu", "a lot"):
                count = 12
            elif n:
                count = 4 * (int(n) if n.isdigit() else _NUM[n])
            return Instant("scroll", {"notches": min(count, 40) * (1 if m["dir"] == down else -1)}, lang)
    if k := key_press(t):
        return Instant("press", {"keys": k})
    m = _OPEN.fullmatch(t)
    if m and m["app"].endswith(" len"):  # "mở Premiere lên"
        m = _OPEN.fullmatch(t[:-4])
    if m and app_match and not _TASKY.search(m["app"]):
        app = app_match(m["app"])
        if app:
            vi = t.split()[0] in ("mo", "bat", "vao", "chuyen")
            return Instant("open", {"name": app}, "vi" if vi else "en")
    return None


_EARLY_STOP = re.compile(r"^(?:dung|dung lai|dung ngay|stop|stop it|abort|cancel)\b")
_EARLY_OPEN = re.compile(
    r"^(?:mo|bat|vao|khoi dong|chay|chuyen (?:sang|qua)|open(?: up)?|launch|start(?: up)?|switch to|go to)"
    r"(?: (?:cai|my|the|app|ung dung|phan mem|chuong trinh|program))* (?P<rest>.+)$"
)
_OPEN_BOUNDARY = {"len", "di", "de", "roi", "va", "xong", "sau", "cho", "vao", "and", "then", "to", "for", "in", "on", "so"}


_EARLY_SCROLL = re.compile(r"^(?:cuon|keo|luot)(?: trang)? (?P<dir>xuong|len)\b.*?\b(?:roi|va|de|xong|sau|and|then)\b")
_EARLY_SCROLL_EN = re.compile(r"^scroll (?P<dir>down|up)\b.*?\b(?:and|then|to)\b")


def early_prefix(text: str, app_match=None, name: str = "Vesper") -> Instant | None:
    """Extract a safe, non-destructive leading action while the user is still mid-sentence."""
    _, stripped = strip_name(text, name)
    t = fold(stripped)
    t = re.sub(r"[.,!?;:\"“”]+", " ", t)
    t = " ".join(t.split())
    while True:
        cut = _LEAD.sub("", t)
        if cut == t:
            break
        t = cut
    if not t:
        return None
    if (m := _EARLY_STOP.match(t)) and not (m[0].startswith("dung") and _other_dung(stripped)):
        return Instant("stop", {}, "en")
    if app_match and (m := _EARLY_OPEN.match(t)):
        words = m["rest"].split()
        # Try longest app-name prefix up to 4 words, requiring a boundary word or >= 1 extra word after it
        for k in range(min(4, len(words)), 0, -1):
            cand = " ".join(words[:k])
            if _TASKY.search(cand) or cand in _OPEN_BOUNDARY:
                continue
            app = app_match(cand)
            if app and (len(words) > k and (words[k] in _OPEN_BOUNDARY or len(words) >= k + 2) or len(words) == k and len(words) >= 2):
                vi = t.split()[0] in ("mo", "bat", "vao", "chuyen")
                return Instant("open", {"name": app}, "vi" if vi else "en")
    if m := _EARLY_SCROLL.match(t):
        return Instant("scroll", {"notches": 5 if m["dir"] == "xuong" else -5}, "vi")
    if m := _EARLY_SCROLL_EN.match(t):
        return Instant("scroll", {"notches": 5 if m["dir"] == "down" else -5}, "en")
    if g := game(t):
        return Instant("game", g, "vi")
    return None
