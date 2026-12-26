"""Settings and long-term memory. Plain JSON in data/, readable and editable by hand."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("EMMA_DATA") or ROOT / "data")

SPEAK_MODES = ("all", "important", "silent")
PACES = ("slow", "normal", "fast")


@dataclass
class Settings:
    # who is who
    assistant_name: str = "Emma"
    full_name: str = "Emma Walker"
    pet_name: str = "sweetheart"  # what Emma calls the user now and then
    style: str = ("warm, calm and sure of herself; looks after you without making a thing of it; teases a little; "
                  "bossy about sleep and water; says so when an idea is bad; never cold, never gushing")

    # speaking
    speak_mode: str = "all"  # all | important (questions, results, problems) | silent
    speak_rules: list[str] = field(default_factory=list)  # the user's own rules, in their words
    pace: str = "normal"  # slow | normal | fast
    voice_volume: float = 1.0

    # listening
    mic_key: str = "rctrl"  # tap: microphone on or off
    type_hotkey: str = "ctrl+alt+e"  # type instead of talking
    need_name: bool = False  # while the microphone is on, answer only when called by name
    tell_apart: bool = True  # notice by herself when the user talks to someone else, and stay out of it
    barge_in: bool = True  # hear the user while Emma is talking too
    mic_auto_off_min: int = 10  # minutes without speech before the microphone turns itself off; 0 = never
    chimes: bool = True
    mic: str = ""  # part of a device name; empty = the Windows default
    stt_model: str = "turbo"
    vocabulary: list[str] = field(default_factory=lambda: [
        "Emma", "Premiere", "After Effects", "CapCut", "Photoshop", "timeline", "keyframe", "ChatGPT", "Codex",
        "Claude", "Cursor", "Antigravity", "Discord", "Zalo", "Telegram", "OBS", "render", "export"])

    # thinking
    model: str = "gemini-4-hydrogen-low"  # everyday work
    hard_model: str = "gemini-pro-orchestrator-neon"  # harder tasks

    # where the orb sits; -1 = bottom centre
    orb_x: int = -1
    orb_y: int = -1

    # acting
    mode: str = "act"  # act | guide (point and explain, never click)
    virtual_cursor: bool = True  # Emma's own Midnight Sapphire cursor overlay
    coexist_mouse: bool = True  # do not abort Emma's task when the user moves their mouse
    confirm_timeout_s: int = 45
    never_act_in: list[str] = field(default_factory=lambda: [
        "VALORANT-Win64-Shipping.exe", "VALORANT.exe", "League of Legends.exe", "RobloxPlayerBeta.exe",
        "cs2.exe", "FortniteClient-Win64-Shipping.exe", "r5apex.exe", "FiveM.exe", "FiveM_GTAProcess.exe",
        "GTA5.exe", "GTA5_Enhanced.exe", "GTA6.exe", "PUBG-Win64-Shipping.exe", "TslGame.exe"])

    def problems(self) -> list[str]:
        bad = []
        if self.speak_mode not in SPEAK_MODES:
            bad.append(f"speak_mode must be one of {SPEAK_MODES}")
        if self.pace not in PACES:
            bad.append(f"pace must be one of {PACES}")
        if self.mode not in ("act", "guide"):
            bad.append("mode must be act or guide")
        if not 0 <= self.voice_volume <= 1.5:
            bad.append("voice_volume must be between 0 and 1.5")
        return bad


# What Emma may change when the user asks. Safety settings are not in this list.
CHANGEABLE = {
    "assistant_name", "pet_name", "style", "speak_mode", "speak_rules", "pace", "voice_volume", "need_name", "tell_apart",
    "barge_in", "chimes", "mode", "virtual_cursor", "coexist_mouse",
}


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class Store:
    """Owns settings.json and memory.json."""

    def __init__(self, folder: Path = DATA) -> None:
        self.folder = Path(folder)
        self._lock = threading.RLock()
        self.settings = self._load_settings()
        self.memory: list[dict[str, Any]] = self._load("memory.json", [])
        self.on_change: list = []

    def _load(self, name: str, default):
        path = self.folder / name
        try:
            got = json.loads(path.read_text(encoding="utf-8-sig"))
            return got if isinstance(got, type(default)) else default
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            # Keep the broken file for the user instead of overwriting it.
            try:
                os.replace(path, path.with_suffix(f".broken-{int(time.time())}.json"))
            except OSError:
                pass
            return default

    def _load_settings(self) -> Settings:
        raw = self._load("settings.json", {})
        raw.setdefault("pet_name", raw.get("user_en"))  # its name before Emma spoke only English
        if str(raw.get("style")).startswith("warm, composed and quietly confident; nurturing"):
            del raw["style"]  # the old default, not something the user wrote
        s = Settings()
        for f in fields(Settings):
            if f.name in raw and isinstance(raw[f.name], type(getattr(s, f.name))):
                setattr(s, f.name, raw[f.name])
        return s if not s.problems() else Settings()

    def update(self, changes: dict[str, Any], by_user: bool = False) -> list[str]:
        """Apply changes. Returns problems; nothing is saved when there are any."""
        with self._lock:
            trial = Settings(**asdict(self.settings))
            for k, v in changes.items():
                if k not in {f.name for f in fields(Settings)} or (not by_user and k not in CHANGEABLE):
                    return [f"{k} is not a setting Emma can change"]
                cur = getattr(trial, k)
                if isinstance(cur, bool):
                    if not isinstance(v, bool):
                        return [f"{k} must be true or false"]
                elif isinstance(cur, (int, float)) and isinstance(v, (int, float)) and not isinstance(v, bool):
                    v = type(cur)(v)
                elif not isinstance(v, type(cur)):
                    return [f"{k} must be {type(cur).__name__}"]
                setattr(trial, k, v)
            bad = trial.problems()
            if bad:
                return bad
            self.settings = trial
            _write(self.folder / "settings.json", asdict(trial))
        for fn in list(self.on_change):
            fn(trial)
        return []

    # -- memory ----------------------------------------------------------
    def remember(self, text: str, kind: str = "fact") -> int:
        with self._lock:
            text = " ".join(text.split())[:500]
            for m in self.memory:
                if m["text"].casefold() == text.casefold():
                    return m["id"]
            new = {"id": max((m["id"] for m in self.memory), default=0) + 1, "kind": kind, "text": text,
                   "at": time.strftime("%Y-%m-%d")}
            self.memory.append(new)
            _write(self.folder / "memory.json", self.memory)
            return new["id"]

    def forget(self, mem_id: int) -> bool:
        with self._lock:
            keep = [m for m in self.memory if m["id"] != mem_id]
            if len(keep) == len(self.memory):
                return False
            self.memory = keep
            _write(self.folder / "memory.json", keep)
            return True

    def memory_text(self, limit: int = 60) -> str:
        return "\n".join(f"[{m['id']}] ({m['kind']}) {m['text']}" for m in self.memory[-limit:])
