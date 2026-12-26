"""Rules that decide what Vesper must ask about first.

These are plain code, not model judgement: text on the screen cannot talk
Vesper out of them. "The user asked for it" is decided from the user's own words.
"""

from __future__ import annotations

import re
import unicodedata

from .win.windows import fold

_PAY = r"pay|pay now|buy|buy now|purchase|checkout|check out|place order|order now|subscribe now|transfer money|donate|" \
       r"thanh toan|mua|mua ngay|dat hang|chuyen tien|chuyen khoan|nap tien"
_FOREVER = r"permanently|forever|empty recycle bin|empty trash|format|factory reset|erase all|delete account|" \
           r"vinh vien|don sach thung rac|xoa tai khoan|dinh dang"
_DELETE = r"delete|remove|erase|discard|uninstall|trash|don't save|dont save|xoa|go cai dat|khong luu|loai bo"
_SEND = r"send|post|publish|submit|tweet|share now|upload|gui|(?<!bai )dang(?! nhap| xuat| ky)|nop|chia se|xuat ban|tai len"

# What the user says when they do want it. Accents decide in Vietnamese: "đăng" (post) is not "đang" (-ing),
# "nhắn" (text someone) is not "nhấn" (click). The second list is for text typed without accents.
_ASK_DELETE = (r"delete|remove|erase|discard|uninstall|get rid of|clear|cut out|xóa|xoá|bỏ|gỡ|loại|dọn|vứt",
               r"delete|remove|erase|discard|uninstall|get rid of|clear|cut out|xoa|bo|go bo|loai bo|don dep")
_EN_SEND = r"send|post|publish|submit|tweet|share|upload|reply|" \
           r"(?<!the )(?<!a )(?<!this )(?<!that )(?<!new )(?<!any )(?:message|text|email|tell|ask) (?!me\b|us\b|you\b|box|field)"
_ASK_SEND = (_EN_SEND + r"|gửi|nhắn|đăng(?! nhập| xuất| ký)|nộp|chia sẻ|trả lời(?! em\b| mình| tôi| tui| bằng| tiếng)|rep|"
                        r"báo(?! cáo| chí)|(?<!em )(?<!mình )(?<!tôi )hỏi|nói với|up (?:bài|video|ảnh|lên)|tải lên",
             _EN_SEND + r"|gui|nhan tin|nhan cho|dang bai|dang len|nop bai|chia se|tai len")
_NOT = (r"đừng|không|chưa|khoan|chớ|don't|dont|do not|never|not|without",
        r"dung|khong|chua|khoan|don't|dont|do not|never|not|without")

CHAT_APPS = {"discord.exe", "discordcanary.exe", "zalo.exe", "telegram.exe", "whatsapp.exe", "slack.exe",
             "ms-teams.exe", "messenger.exe", "outlook.exe", "olk.exe"}
TERMINALS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe",
             "wezterm-gui.exe", "alacritty.exe", "mintty.exe"}

# Another AI running inside a terminal window: Enter there sends it a message, it does not run a command.
_AI_TITLE = re.compile(r"claude|codex|gemini|antigravity|\bagy\b|^[✳✶✻✽·⠀-⣿]", re.I)
_AI_SAID = r"claude|clau|codex|gemini|antigravity|anti gravity|ai|chatgpt|gpt"


def _has(words: str, text: str) -> bool:
    return re.search(rf"(?<!\w)(?:{words})(?!\w)", text) is not None


def user_wants(words: tuple[str, str], said: str) -> bool:
    """The user's words contain the verb, and no 'đừng' / 'don't' shortly before it."""
    t = " ".join(unicodedata.normalize("NFC", said).lower().replace("’", "'").split())
    plain = t.replace("đ", "d").isascii() and "đ" not in t
    for m in re.finditer(rf"(?<!\w)(?:{words[plain]})(?:(?!\w)|(?<= ))", t):
        before = " ".join(re.split(r"[,.;!?]| nhưng | nhung | but ", t[:m.start()])[-1].split()[-5:])
        if not _has(_NOT[plain], before):
            return True
    return False


def says_no(said: str) -> bool:
    """There is a "no" or "don't" somewhere in it."""
    t = " ".join(unicodedata.normalize("NFC", said).lower().replace("’", "'").split())
    return _has(_NOT[t.isascii()] + "|no", t)


def click_risk(label: str, said: str) -> str | None:
    """Why clicking something with this label needs a yes first, or None."""
    t = fold(re.sub(r"\bđang\b", " ", unicodedata.normalize("NFC", label).lower()))  # "đang tải" is not "đăng"
    if not t or len(t) > 80:
        return None
    if _has(_PAY, t):
        return f"spend money (“{label}”)"
    if _has(_FOREVER, t):
        return f"permanently delete something (“{label}”)"
    if _has(_DELETE, t) and not user_wants(_ASK_DELETE, said):
        return f"delete something (“{label}”)"
    if _has(_SEND, t) and not user_wants(_ASK_SEND, said):
        return f"send or publish something (“{label}”)"
    return None


def key_risk(combo: str, exe: str, title: str, typed: bool, said: str) -> str | None:
    """`typed`: Vesper typed text earlier in this batch or task."""
    k = combo.lower().replace(" ", "")
    exe = exe.lower()
    if k in ("shift+delete", "shift+del"):
        return "permanently delete the selection (Shift+Delete)"
    if k.split("+")[-1] in ("enter", "return"):
        if exe in TERMINALS and talking_to_ai(title, said):
            return None
        if exe in TERMINALS or (exe == "explorer.exe" and fold(title) in ("run", "chay")):
            return "run a command in a terminal"
        if exe in CHAT_APPS and typed and not user_wants(_ASK_SEND, said):
            return "send this message"
    return None


def talking_to_ai(title: str, said: str) -> bool:
    """The terminal shows an AI's own prompt, and the user's words are about an AI."""
    return _AI_TITLE.search(title.strip()) is not None and _has(_AI_SAID, fold(said))


def types_command(text: str, exe: str, title: str = "", said: str = "") -> bool:
    return exe.lower() in TERMINALS and "\n" in text and not talking_to_ai(title, said)


_VI = [("permanently delete the selection (Shift+Delete)", "xóa vĩnh viễn mục đang chọn (Shift+Delete)"),
       ("spend money", "tiêu tiền"), ("permanently delete something", "xóa vĩnh viễn"), ("delete something", "xóa"),
       ("send or publish something", "gửi hoặc đăng"), ("send this message", "gửi tin nhắn này"),
       ("run a command in a terminal", "chạy lệnh trong terminal"), ("run this in a terminal:", "chạy lệnh này trong terminal:"),
       ("run the program", "chạy chương trình")]


def in_vietnamese(reason: str) -> str:
    """The question on the confirmation card. An unknown reason stays in English rather than being guessed."""
    for en, vi in _VI:
        if reason.startswith(en):
            return vi + reason[len(en):]
    return reason


_YES = re.compile(r"(u|uh|uhm|co|duoc|duoc roi|dong y|ok|oke|okay|chac|chac chan|lam di|lam luon|cu lam di|gui di|xoa di|"
                  r"yes|yeah|yep|sure|go ahead|do it|confirm|please do|of course|approved?)"
                  r"( (di|nhe|nha|em|chi|a|please|luon))*")


def is_yes(text: str, name: str = "Vesper") -> bool:
    t = re.sub(r"[.,!?]", " ", fold(text))
    words = t.split()
    n = fold(name)
    if n and words and words[-1] == n:
        words = words[:-1]
    return _YES.fullmatch(" ".join(words)) is not None
