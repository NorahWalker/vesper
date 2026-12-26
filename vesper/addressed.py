"""Is this sentence for Vesper? The clear cases are settled here at once; the mind decides the rest and may answer "not for me"."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .instant import changes_mind
from .win.windows import fold

VESPER, OTHER, UNSURE = "vesper", "other", "unsure"


@dataclass
class Heard:
    """What is known around a sentence."""

    quiet_s: float = 9999.0  # since the two last had something to do with each other
    asked: bool = False  # Vesper's last words were a question
    command: bool = False  # it is one of the commands Vesper knows by heart
    busy: bool = False  # Vesper is working on something right now
    pointed: bool = False  # the mouse rested on something at "this" or "here"
    screen: tuple[str, ...] = ()  # texts on the screen


def _low(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


# Someone else is spoken to: a pronoun nobody uses for Vesper, or a call to a person or a crowd.
_TO_OTHERS = re.compile(
    r"\b(?:mày|bây|tụi bây|bọn mày|chúng mày|tụi mày|chúng bay|đm|vcl|bro|bruh|dude|guys|y'all|everybody|everyone|mọi người|các bạn|anh em|quý vị|mấy đứa|mấy má|mấy ông|ông ơi|bà ơi|"
    r"mẹ ơi|má ơi|ba ơi|bố ơi|con ơi|anh ơi|chị ơi|cô ơi|chú ơi|bác ơi|cậu ơi|vợ ơi|chồng ơi|em ơi em|mom|dad|babe|sir|bắn nó đi|cứu tao|vô phòng chưa|đặt đồ ăn chưa|cho xin ly nước)\b")
_CALL = re.compile(r"^(?:a ?lô|alo|a lô|vâng ạ|dạ (?:vâng|con|em|cháu)|hello (?:mom|dad|anh|chị|mẹ|ba)|yes sir|hey (?:man|guys|bro|babe|dude))\b|\b(?:tí|lát|chút)(?: nữa)? (?:tao|mình|anh|em|con|tôi) (?:gọi lại|qua|về|xuống)|"
                   r"\bcall you back\b|\b(?:cúp máy|bắt máy|nghe máy|welcome back|subscribe|thử mic|mic check|một hai ba bốn|kể tiếp đi|rồi sao nữa)\b")
# Talking *about* the AI in the third person rather than to it.
_ABOUT_AI = re.compile(
    r"\b(?:cái ai này|this ai|she's so|it's so|nó tự làm|nó nghe được|nó bị chậm|nó bị khựng|con ai này)\b")
# Pure muttering / exclamations when idle for a while.
_SELF_TALK = re.compile(
    r"\b(?:trời ơi|đau lưng quá|buồn ngủ quá|để tôi nghĩ đã|nhạc này nghe chill ghê|thằng này chơi ngu|no way|let me think)\b")
# Assistant as the subject of talk, not the one spoken to.
_ABOUT = r"(?:con|cái|bé|nhỏ|em|thằng|the|this|that|my|about|called|named|của|với|là|tên|cho|for|with|of|and|using|use|like|dùng|xài|hỏi|bảo|nhờ|kêu)"
# A request for the PC: such a verb, at the beginning, with something after it.
_WORK = re.compile(
    r"^(?:(?:please|can you|could you|would you|will you|you|mày|em|bạn|now|okay|ok|giờ|bây giờ|rồi|hãy|thử|giúp (?:tôi|mình)|giùm (?:tôi|mình)|làm ơn|xong|then|and|và|sau đó)[ ,]+)*"
    r"(?:mở|bật|tắt|đóng|lưu|xuất|cắt|dán|copy|sao chép|kéo|thả|bấm|nhấn|click|chọn|cuộn|lướt|gõ|viết|soạn|tìm|kiểm tra|đọc|dịch|tóm tắt|đổi|sửa|xóa|xoá|thêm|chèn|tăng|giảm|phóng to|thu nhỏ|zoom|tua|dừng|phát|chạy|render|export|"
    r"vẽ|ghi|nhắc|đặt|chuyển|di chuyển|tải|gửi|trả lời|làm|test|thử|chơi|bắn|đo|giải|tính|"
    r"open|close|save|export|cut|paste|drag|drop|press|scroll|type|write|draft|find|search|check|read|translate|summari[sz]e|change|fix|delete|remove|add|insert|raise|lower|turn|zoom|play|pause|stop|run|draw|make|put|move|"
    r"set|send|reply|show|undo|redo|go to|minimi[sz]e|maximi[sz]e|rename|select|do|test|shoot|measure|solve|calculate)\b")
_PC = re.compile(
    r"\b(?:file|folder|thư mục|project|dự án|tab|cửa sổ|window|timeline|clip|video|track|layer|icon|nút|button|màn hình|screen|trang|page|web|chrome|edge|premiere|after effects|photoshop|capcut|illustrator|blender|excel|word|"
    r"gmail|mail|email|discord|zalo|youtube|spotify|google|claude|chatgpt|cursor|antigravity|code|terminal|obs|nhạc|music|âm lượng|volume|link|ảnh|hình|image|photo|text|chữ|font|màu|color|colour|sequence|render|export|preset|"
    r"keyframe|playhead|effect|hiệu ứng|chuột|mouse|cursor|con trỏ|desktop|taskbar|download|ứng dụng|app|phần mềm|document|tài liệu|dòng|line|cell|ô|cột|sheet|slide|caption|sub|phụ đề|"
    r"phản xạ|reaction|aim|target|mục tiêu|hồng tâm|trí nhớ|chimp|schulte|2048|bài test|green|red)\b")
_DIRECT_TASK = re.compile(
    r"\b(?:giúp tôi|giùm tôi|giúp mình|giùm mình|help me|for me|mấy giờ|thứ mấy|what time|tính giùm|what does this error|keyboard shortcut|bao nhiêu mb)\b")
_FOLLOW_UP = re.compile(
    r"\b(?:cảm ơn|thanks|thank you|đẹp đó|giữ vậy đi|good job|sai rồi|nhầm rồi|chưa xong|bấm tiếp|làm tiếp|thử lại|try again|you missed)\b")


def _name_pattern(name: str = "Vesper") -> str:
    clean = re.escape((name or "Vesper").strip().lower())
    return clean


def _about_name(text: str, name: str = "Vesper") -> bool:
    t = _low(text)
    if _ABOUT_AI.search(t):
        return True
    n = _name_pattern(name)
    return bool(re.search(rf"\b(?:con {n} này|{n} (?:nó|bị|làm|nghe|hay|thông|chạy))\b", t))


def calls(text: str, name: str = "Vesper") -> bool:
    """True when the assistant is called by its active name (adapts dynamically when renamed)."""
    t, n = _low(text), _name_pattern(name)
    if re.match(rf"(?:(?:hey|hi|hello|ok|okay|này|chào|ê|alo|yo)[ ,]+)?{n}\b(?! (?:này|kia|đó|của|is|was|nó|bị|làm|nghe|hay|thông|chạy|does|can't|doesn't|keeps|just)\b)", t):
        return True
    for m in re.finditer(rf"\b{n}\b(?: ơi| à| nè| nhé)?", t):
        before, after = t[:m.start()].rstrip(), t[m.end():]
        if re.search(rf"\b{_ABOUT}$", before):
            continue
        if m[0].endswith((" ơi", " à")) or before.endswith(",") or not after.strip(" .!?,") or after[0] in ",.!?":
            return True
    return False


def about(text: str, name: str = "Vesper") -> bool:
    return re.search(rf"\b{_name_pattern(name)}\b", _low(text)) is not None and not calls(text, name)


def is_other_partial(text: str, name: str = "Vesper") -> bool:
    """True when a partial mid-sentence utterance clearly addresses someone else or talks about the AI."""
    t = _low(text)
    return bool(_TO_OTHERS.search(t) or _CALL.search(t) or _about_name(t, name))


def read_aloud(text: str, screen: tuple[str, ...] | list[str]) -> bool:
    """The words are, in order, ones that stand on the screen: the user reads to themselves."""
    said = fold(text).split()
    said = [w for w in (re.sub(r"\W", "", w) for w in said) if w]
    if len(said) < 6:
        return False
    page = [w for s in screen for w in (re.sub(r"\W", "", x) for x in fold(s).split()) if w]
    where: dict[tuple[str, str], bool] = {p: True for p in zip(page, page[1:])}
    pairs = list(zip(said, said[1:]))
    return sum(p in where for p in pairs) >= 0.7 * len(pairs)


def judge(text: str, named: bool, h: Heard, name: str = "Vesper") -> tuple[str, str]:
    """(who it is for, why). `named`: called by name."""
    t = _low(text)
    if named:
        return VESPER, "called by name"
    others = _TO_OTHERS.search(t) or _CALL.search(t)
    if h.asked and h.quiet_s < 12 and not others:
        return VESPER, "an answer to its question"
    if h.command and not others:
        return VESPER, "a command it knows"
    if (h.busy or h.quiet_s < 6) and changes_mind(text) and not others:
        return VESPER, "about what it is doing"
    if _about_name(t, name):
        return OTHER, "talking about the assistant"
    if h.quiet_s < 15 and _FOLLOW_UP.search(t) and not others:
        return VESPER, "follow-up to assistant"
    if others and not (_WORK.search(t) and _PC.search(t)):
        return OTHER, "said to someone else"
    if read_aloud(text, h.screen):
        return OTHER, "read from the screen"
    if others:
        return UNSURE, "a request, but with words for someone else"
    if h.quiet_s > 30 and _SELF_TALK.search(t) and not (_WORK.search(t) and _PC.search(t)):
        return OTHER, "thinking aloud"
    if h.pointed and _WORK.search(t) or _WORK.search(t) and _PC.search(t) or _DIRECT_TASK.search(t):
        return VESPER, "a request for the PC"
    return UNSURE, ""
