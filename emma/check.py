"""python -m emma --check: try every part on this PC and say plainly what works."""

from __future__ import annotations

import asyncio
import concurrent.futures
import time
from types import SimpleNamespace

from .config import Store


def run(store: Store) -> int:
    results: list[tuple[str, bool, str]] = []

    def test(name, fn):
        t = time.perf_counter()
        try:
            ok, note = True, fn()
        except Exception as e:  # noqa: BLE001 - this is the report
            ok, note = False, f"{type(e).__name__}: {e}"
        results.append((name, ok, note))
        print(f"{'OK  ' if ok else 'LỖI '} {name:<22} {time.perf_counter() - t:5.1f}s  {note}", flush=True)

    def screen():
        from .win.screen import Eyes

        eyes = Eyes()
        eyes.look()
        t = time.perf_counter()
        v = eyes.look()
        ms = 1000 * (time.perf_counter() - t)
        for o in v.others:
            o.add_words(2)
        texts = sum(e.kind == "text" for s in (v, *v.others) for e in s.elements)
        if eyes.reader.off:
            raise RuntimeError("Windows không mở được bộ đọc chữ trên màn hình")
        return f"{1 + len(v.others)} màn hình, chụp + đọc {ms:.0f} ms, {sum(e.kind != 'text' for e in v.elements)} nút và {texts} dòng chữ"

    def apps():
        from .win.windows import AppIndex

        a = AppIndex()
        a.start()
        end = time.time() + 20
        while not a.apps and time.time() < end:
            time.sleep(0.1)
        if not a.apps:
            raise RuntimeError("không đọc được danh sách ứng dụng")
        return f"{len(a.apps)} ứng dụng; “premiere” → {a.match('premiere')}"

    def mic():
        import numpy as np
        import sounddevice as sd

        from .voice.ears import RATE

        x = sd.rec(RATE // 2, samplerate=RATE, channels=1, dtype="float32")
        sd.wait()
        name = sd.query_devices(kind="input")["name"]
        if not np.any(x):
            raise RuntimeError(f"{name}: chỉ toàn im lặng tuyệt đối (micro bị tắt?)")
        return name

    def speech():
        """Emma's own voice, read back by her own ears."""
        import numpy as np
        import soxr

        from .voice import tts
        from .voice.hearing import Hearing

        ears, voice = Hearing(lambda: store.settings), tts.Voice(lambda: store.settings)
        try:
            ears.load()
            voice.warm_up()
            if voice.last_error:
                raise RuntimeError(voice.last_error)
            return round_trip(ears, voice)
        finally:
            ears.close()
            voice.close()

    def round_trip(ears, voice) -> str:
        import numpy as np
        import soxr

        from .voice import tts

        names = [n for n, on in (("Qwen3-ASR", ears.wide), ("Whisper", ears.whisper), ("Gipformer", ears.viet)) if on]
        out = ["tai: " + " + ".join(names)]
        for text in ("There, I opened the project for you.",):
            t = time.perf_counter()
            parts, first = [], 0.0
            for samples in voice.synth(text):
                first = first or time.perf_counter() - t
                parts.append(samples)
            audio = soxr.resample(np.concatenate(parts), tts.RATE, 16000).astype(np.float32)
            t = time.perf_counter()
            back = ears.transcribe(audio).text
            out.append(f"{'giọng tự nhiên' if voice.natural else 'giọng nhẹ'}: tiếng đầu {first:.2f}s, nghe lại {time.perf_counter() - t:.2f}s “{back}”")
        return " | ".join(out)

    def brain():
        from . import tools
        from .brain import Brain

        async def go():
            host = SimpleNamespace(store=store, stopping=False)
            host.jobs = tools.Jobs(host)
            b = host.brain = Brain(host)
            b.recent.clear()
            t = time.perf_counter()
            await b.start()
            t1 = time.perf_counter()
            await b.warm_up()
            t2 = time.perf_counter()
            await b.warm_up()
            t3 = time.perf_counter()
            n = len(b.server.tools)
            ok = b.server.listed.is_set()
            await b.close()
            if not ok:
                raise RuntimeError("Antigravity chưa nhận được công cụ của Emma")
            return f"{store.settings.model}: kết nối {t1 - t:.1f}s, lượt đầu {t2 - t1:.1f}s, lượt sau {t3 - t2:.1f}s; {n} công cụ"

        return asyncio.run(go())

    print("Emma tự kiểm tra (chưa điều khiển chuột/phím, micro chỉ mở nửa giây, không lưu âm thanh)\n")
    with concurrent.futures.ThreadPoolExecutor() as pool:
        for f in [pool.submit(test, "Màn hình", screen), pool.submit(test, "Danh sách ứng dụng", apps),
                  pool.submit(test, "Micro", mic), pool.submit(test, "Bộ não + công cụ", brain)]:
            f.result()
    test("Tai + giọng nói", speech)
    bad = [n for n, ok, _ in results if not ok]
    print("\nTất cả đều chạy." if not bad else f"\nChưa chạy được: {', '.join(bad)}")
    return 1 if bad else 0
