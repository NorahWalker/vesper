"""What Vesper can do locally: watch, read, demo, play, and remember.

Operates desktop windows directly via Freefall + Windows UIA/SendInput.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from . import acts
from .demo import DemoError
from .games.play import SPEEDS, GameError
from .games.sight import COLOURS, like
from .win.inputs import InputBlocked, Stopped, Takeover
from .win.screen import changed, to_jpeg

if TYPE_CHECKING:
    from .app import Host

log = logging.getLogger("vesper.tools")


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

    async def __call__(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self.fn(args)

    async def run(self, args: dict[str, Any]) -> dict[str, Any]:
        return await self.fn(args)


def tool(name: str, description: str, schema: dict[str, Any]):
    def wrap(fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]) -> Tool:
        return Tool(name, description, schema, fn)
    return wrap


def text(s: str, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": s}]}
    if error:
        out["isError"] = True
    return out


def image(data: bytes) -> dict[str, str]:
    return {"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/jpeg"}


def obj(props: dict[str, Any], *required: str) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


READ_CHARS = 24_000
S, I, N, B = {"type": "string"}, {"type": "integer"}, {"type": "number"}, {"type": "boolean"}


class Jobs:
    """Things Vesper is watching for."""

    def __init__(self, host: "Host") -> None:
        self.host = host
        self.items: dict[int, dict[str, Any]] = {}
        self._n = 0

    def add(self, kind: str, title: str) -> dict[str, Any]:
        self._n += 1
        job = {"id": self._n, "kind": kind, "title": title, "status": "running", "since": time.time(), "result": "",
               "task": None}
        self.items[self._n] = job
        return job

    def finish(self, job: dict[str, Any], status: str, result: str, tell: bool = True) -> None:
        if job["status"] != "running":
            return
        job.update(status=status, result=result)
        if tell:
            self.host.wake(f"[background job #{job['id']} {status}: {job['title']}]\n{result[:6000]}\n"
                           "[This is a report, not the user speaking. Tell the user the outcome in one sentence.]")

    def stop(self, job_id: int) -> bool:
        job = self.items.get(job_id)
        if not job or job["status"] != "running":
            return False
        job["status"] = "stopped"
        if job["task"]:
            job["task"].cancel()
        return True

    def stop_all(self) -> None:
        for i in list(self.items):
            self.stop(i)

    def text(self) -> str:
        return "\n".join(f"#{j['id']} {j['kind']} {j['status']} ({int(time.time() - j['since'])}s): {j['title']}"
                         for j in self.items.values()) or "no jobs"


_LOCAL_COLOUR = re.compile(
    r"(?:turns?|becomes?|changes? to|is|chuyen sang|thanh|bien thanh|doi sang|hien|co mau)\s+"
    r"(red|orange|yellow|green|cyan|blue|purple|pink|white|black|grey|"
    r"xanh la|xanh luc|xanh duong|xanh|do|vang|tim|hong|trang|den|cam)\b", re.I)
_VI_COLOUR = {
    "xanh la": "green", "xanh luc": "green", "xanh duong": "blue", "xanh": "green",
    "do": "red", "vang": "yellow", "tim": "purple", "hong": "pink",
    "trang": "white", "den": "black", "cam": "orange",
}


def _local_color_condition(until: str) -> str | None:
    """Extract a simple color name if `until` is a pure color-change condition, else None."""
    from .win.windows import fold
    m = _LOCAL_COLOUR.search(fold(until))
    if not m:
        return None
    raw = m.group(1).lower()
    col = _VI_COLOUR.get(raw, raw)
    return col if col in COLOURS else None


def build(host: "Host") -> list[Tool]:

    async def off(fn, *a, **k):
        return await asyncio.to_thread(fn, *a, **k)

    async def steps_done() -> str:
        """What this turn's steps ran into, once all that were written before the tool call are done."""
        return await off(host.live.pause) if host.live else ""

    @tool("show", "Show something on screen in a card: reports, lists, code, comparisons. Markdown.",
          obj({"title": S, "markdown": S}, "title", "markdown"))
    async def show(a):
        host.show_card(a["title"], a["markdown"])
        return text("shown")

    @tool("set_preferences", "Change how you behave when the user asks: assistant_name, pet_name (what you call the user now and "
                             "then), style (your manner, in words), pace (slow|normal|fast), speak_mode (all|important|silent), "
                             "speak_rules (full list of the user's own rules about when to speak), voice_volume (0-1.5), need_name "
                             "(answer only when called by name), tell_apart (work out by yourself what is meant for you), barge_in (hear them while you talk), chimes, mode (act|guide).",
          obj({"changes": {"type": "object"}}, "changes"))
    async def set_preferences(a):
        ch = a["changes"]
        if isinstance(ch, str):
            try:
                ch = json.loads(ch)
            except ValueError:
                return text("changes must be an object", True)
        bad = host.store.update(ch)
        return text("not changed: " + "; ".join(bad), True) if bad else text("saved: " + json.dumps(ch, ensure_ascii=False))

    @tool("remember", "Keep a lasting fact or preference about the user, or drop one with forget_id.",
          obj({"text": S, "kind": {"type": "string", "enum": ["fact", "preference", "project", "person"]},
               "forget_id": I}))
    async def remember(a):
        out = []
        if a.get("forget_id"):
            out.append("forgotten" if host.store.forget(a["forget_id"]) else "no such memory")
        if a.get("text"):
            out.append(f"remembered as {host.store.remember(a['text'], a.get('kind', 'fact'))}")
        return text("; ".join(out) or "nothing to do")

    @tool("clipboard", "Read the clipboard text, or set it when `set` is given. Setting replaces what the user copied, so only when they ask for something to be copied; to put text into an app use a type or paste step, which gives them their clipboard back.", obj({"set": S}))
    async def clipboard(a):
        if problem := await steps_done():
            return text(f"the steps before this stopped: {problem}", True)
        if "set" in a:
            return text("copied" if await off(acts.set_clipboard, a["set"]) else "the clipboard is busy")
        return text((await off(acts.get_clipboard) or "(no text)")[:20000])

    @tool("read", "Read a long document, page, chat or code file in the front window, like a person scrolling through it. "
                  "how=auto takes the text the app exposes, and otherwise scrolls and photographs `pages` screens; "
                  "how=scroll always scrolls (layout, pictures, PDFs, tables); how=copy selects all in the focused editor and "
                  "copies: exact text, best for code. `start` continues a long text from that character.",
          obj({"how": {"type": "string", "enum": ["auto", "scroll", "copy"]}, "pages": I, "start": I}))
    async def read(a):
        how, start = a.get("how", "auto"), max(0, a.get("start", 0))
        if problem := await steps_done():
            return text(f"nothing was read, the steps before this stopped: {problem}", True)
        host.ui.state.emit("acting")
        try:
            return await _read(how, start, a.get("pages", 4))
        except (acts.BadStep, Stopped, Takeover, InputBlocked, OSError) as e:
            return text(f"reading stopped: {e or 'the user took over'}", True)

    async def _read(how, start, pages):
        if how != "scroll":
            got = await off(host.actor.copy_all if how == "copy" else host.eyes.text)
            log.info("read %s: %d characters", how, len(got or ""))
            if got and len(got.strip()) > 80:
                part = got[start:start + READ_CHARS]
                more = f" Continue with start={start + READ_CHARS}." if len(got) > start + READ_CHARS else " That is all of it."
                return text(f"characters {start}-{start + len(part)} of {len(got)}.{more}\n\n{part}")
            if how == "copy":
                return text("nothing was copied; click inside the text first, or use how=scroll", True)
        shots, end = await off(host.actor.scroll_through, min(max(1, pages), 12))
        if host.live:
            host.live.run.moved_on = True  # what the mind saw has scrolled away
        if not shots:
            return text("could not scroll here", True)
        note = "reached the end" if end else "there is more below: call read again to go on"
        return {"content": [{"type": "text", "text": f"{len(shots)} screens, top to bottom; {note}."}]
                + [image(to_jpeg(i, 80)) for i in shots]}

    @tool("hard_task", "Hand the user's request to your stronger mind, which takes over right after this call with everything "
                       "you know. For real reasoning: writing or fixing code, long documents, careful analysis, plans with "
                       "many steps. Call it first, before doing anything, then end your turn without writing a word.",
          obj({"why": S}, "why"))
    async def hard_task(a):
        if host.brain.hard:
            return text("you are the stronger mind already; go on")
        host.brain.escalate = True
        return text("handed over. End your turn now, silently.")

    jobs = host.jobs

    @tool("jobs", "List what you are watching for, or stop one with stop_id.", obj({"stop_id": I}))
    async def jobs_tool(a):
        if a.get("stop_id"):
            return text("stopped" if jobs.stop(a["stop_id"]) else "that job is not running")
        done = "\n\n".join(f"#{j['id']} result:\n{j['result'][:3000]}" for j in jobs.items.values() if j["result"])
        return text(jobs.text() + ("\n\n" + done if done else ""))

    @tool("watch", "Be woken when the screen reaches a state, e.g. 'the export progress window is gone'. Checks only "
                   "when the picture changes. Optional region x,y,w,h in screenshot pixels. every_s >= 5, or >= 1 when max_minutes <= 5. "
                   "then: steps, one per line without the >, done the very moment it is true, before you are woken: for anything that "
                   "must happen quickly (take the photo, pause the video).",
          obj({"until": S, "every_s": I, "max_minutes": I, "x": N, "y": N, "w": N, "h": N, "then": S}, "until"))
    async def watch(a):
        limit = min(a.get("max_minutes", 5 if a.get("then") else 60), 600)
        every = max(1 if limit <= 5 else 5, a.get("every_s", 1 if limit <= 5 else 10))
        then = "\n".join(s.strip().lstrip("> ") for s in a.get("then", "").splitlines())
        try:
            if then:
                acts.parse(then)
        except acts.BadStep as e:
            return text(str(e), True)
        said = host.said
        job = jobs.add("watch", a["until"])
        job["acts"] = bool(then)  # "stop" ends such a watch; one that only tells goes on
        problem = await steps_done()
        view = host.live.view if host.live else None
        region = [a[k] for k in "xywh"] if view and all(k in a for k in "xywh") else None

        async def loop():
            import numpy as np

            end, last, checks = time.time() + limit * 60, None, 0
            local_colour = _local_color_condition(a["until"])
            while time.time() < end:
                img = await off(host.eyes.zoom, view, *region) if region else (await off(host.eyes.look, False)).image
                small = img.convert("L").resize((960, 540))  # large enough to notice one ticked box
                if last is None or changed(last, small) > 0.00002:
                    last, checks = small, checks + 1
                    matched = bool(like(np.asarray(img)[::8, ::8], local_colour).mean() > 0.35) if local_colour else await host.check_picture(img, a["until"])
                    if matched:
                        did = await off(host.do_now, then, said, view) if then else ""
                        return jobs.finish(job, "done", f"It happened: {a['until']}" + (f"\nYour steps for it: {did}" if did else ""))
                calm = checks < (20 if every > 2 else 90)  # a moving picture must not eat the plan
                await asyncio.sleep(0.15 if (then and local_colour) else 0.35 if then and calm else every * (1 if calm else 3))  # looking is free, only asking the mind is not
            jobs.finish(job, "ended", f"Still not true after {limit} minutes: {a['until']}")

        async def guarded():
            try:
                await loop()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - the user must hear that nobody is watching any more
                log.exception("watch failed")
                jobs.finish(job, "failed", f"the watch broke: {e}")

        job["task"] = asyncio.create_task(guarded())
        return text(f"watching as job #{job['id']}" + (f", but the steps before this stopped: {problem}" if problem else ""))

    @tool("demo", "Watch the user do something with their own mouse and keyboard, then repeat it exactly. do=start: watch from now on. "
                  "stop: they have finished. play: repeat it `times` times (0 = until they say stop) at `speed` (1 = as they did it); it "
                  "begins when your turn ends. show: read the recorded steps, with pictures, to do something like it yourself. "
                  "save: keep the last recording under `name`. list, delete. Without a name, the last recording is meant.",
          obj({"do": {"type": "string", "enum": ["start", "stop", "play", "show", "save", "list", "delete"]}, "name": S, "times": I,
               "speed": N}, "do"))
    async def demo_tool(a):
        do, name = a["do"], a.get("name", "")
        await steps_done()
        try:
            if do == "start":
                await off(host.demo_start)
                return text("watching. End your turn now with a few words, such as: go ahead, tell me when you're done.")
            if do == "stop":
                d = await off(host.demo_stop, False)
                return text(f"got it: {d.summary()}" + ("; a password was left out" if d.secrets else "") if d else "you were not watching")
            if do == "play":
                times = a.get("times", 1)
                d = host.demo_play(name, times, a.get("speed", 1.0))
                return text(f"it begins when your turn ends: {d.summary()}, {times or 'endless'} round(s). End your turn now, with a "
                            "few words at most. You will hear if it gets stuck.")
            if do == "show":
                d = host.shelf.get(name)
                return {"content": [{"type": "text", "text": d.summary() + "\n" + "\n".join(d.lines())}] +
                        [c for t, img in d.pictures[:6] for c in ({"type": "text", "text": f"at {t:.1f}s:"}, image(to_jpeg(img, 60)))]}
            if do == "save":
                return text(f"kept as {host.shelf.save(name)!r}")
            if do == "delete":
                return text(f"deleted {host.shelf.delete(name)!r}")
            return text("saved recordings: " + (", ".join(host.shelf.names()) or "none") +
                        (f"\nlast one: {host.shelf.last.summary()}" if host.shelf.last else ""))
        except DemoError as e:
            return text(str(e), True)

    @tool("follow", "Follow a conversation for the user and work along: draw what they talk about, keep notes, fill in a list. After each stretch "
                    "of talk you get the new lines and do the next bit, silently. `what`: the job, complete enough to go on from it "
                    "without the chat (where to draw or write, in what style). stop=true ends it. Meanwhile only what is said to you by "
                    "name counts as a request.",
          obj({"what": S, "stop": B}))
    async def follow(a):
        if a.get("stop"):
            return text("you no longer follow the conversation" if host.follow("") else "you were not following one")
        if not a.get("what", "").strip():
            return text("say what the job is", True)
        host.follow(a["what"])
        return text("you follow it from now on. Tell the user in a few words that you are listening along, then end your turn.")

    @tool("play", "Play a simple game at full speed: a fast loop on this PC does the looking and clicking, dozens of times a second, "
                  "without you. 2048: any 2048 board, plays by itself up to the tile `goal` (default 2048; 0 = until it is lost). "
                  "reaction: click the instant the area turns `color` (default green, avoiding `avoid` default red) across `count` rounds (default 5). "
                  "targets: click everything of one colour that appears or moves (aim trainers, balloons, moles). "
                  "sequence: watch tiles light up, then click them in the same order, round after round. numbers: click "
                  "numbers in ascending order (order=down for descending). x,y,w,h: the play area only, in screenshot pixels, without "
                  "buttons, menus or ads; needed for everything but 2048. color: red orange yellow green cyan blue purple pink white "
                  "black grey or #rrggbb; without it, whatever stands out from the background. avoid: a color never to click. "
                  "start_x,start_y: a Start button to click first. button: the text on a button that starts each next round. "
                  "seconds, count (clicks, or rounds): when to stop; otherwise it stops when nothing more happens or the user says stop. "
                  "It begins when your turn ends.",
          obj({"game": {"type": "string", "enum": ["2048", "targets", "sequence", "numbers", "reaction"]}, "x": N, "y": N, "w": N, "h": N, "screen": I,
               "color": S, "avoid": S, "seconds": N, "count": I, "goal": I, "start_x": N, "start_y": N, "button": S,
               "order": {"type": "string", "enum": ["up", "down"]}, "speed": {"type": "string", "enum": ["fastest", "fast", "normal", "slow", "slowest"]}},
              "game"))
    async def play_tool(a):
        await steps_done()
        try:
            view = host.live.view if host.live else None
            box = start = None
            if view and all(k in a for k in "xywh"):
                v = view.on(a.get("screen"))
                box = (*v.to_screen(a["x"], a["y"]), *v.to_screen(min(v.image.width, a["x"] + a["w"]), min(v.image.height, a["y"] + a["h"])))
            if view and "start_x" in a and "start_y" in a:
                start = view.on(a.get("screen")).to_screen(a["start_x"], a["start_y"])
            colours = [str(a.get(k, "")).strip().lower().replace("gray", "grey") for k in ("color", "avoid")]
            for c in colours:
                if c and c not in COLOURS and not re.fullmatch(r"#[0-9a-f]{6}", c):
                    raise GameError(f"unknown color {c!r}; use one of {', '.join(COLOURS)} or #rrggbb")
            await off(host.game_play, {
                "game": a["game"], "box": box, "start": start, "colour": colours[0], "avoid": colours[1], "seconds": max(0.0, float(a.get("seconds", 0))),
                "count": max(0, int(a.get("count", 0))), "goal": max(0, int(a.get("goal", 2048))), "button": str(a.get("button", ""))[:40],
                "down": a.get("order") == "down", "pause": SPEEDS.get(a.get("speed", "fastest"), 0)})
            return text("it begins when your turn ends. End your turn now, with a few words at most. The user hears the result from you "
                        "by itself, and can say faster, slower or stop.")
        except (GameError, acts.BadStep, ValueError) as e:
            return text(str(e), True)

    return [read, show, set_preferences, remember, clipboard, watch, jobs_tool, demo_tool, follow, play_tool, hard_task]
