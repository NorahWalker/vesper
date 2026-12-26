"""Reads the words in a picture with the text recognition built into Windows. Nothing leaves this computer.

Apps such as Premiere draw their own windows and tell Windows nothing about their buttons; this is how Vesper still
knows what is written where. Windows has no Vietnamese model, so accents come out wrong: compare without them.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading

import numpy as np
from PIL import Image

log = logging.getLogger("vesper.reading")
Text = tuple[str, tuple[int, int, int, int]]


class Reader:
    def __init__(self) -> None:
        self.pool = concurrent.futures.ThreadPoolExecutor(1, "reading")  # Windows reads one picture at a time
        self.lock = threading.Lock()
        self.engine = None
        self.off = False

    def _open(self):
        with self.lock:
            if self.engine is None and not self.off:
                try:
                    from winrt.windows.globalization import Language
                    from winrt.windows.media.ocr import OcrEngine

                    self.engine = OcrEngine.try_create_from_language(Language("en-US")) or OcrEngine.try_create_from_user_profile_languages()
                except Exception as e:  # noqa: BLE001 - not on this Windows
                    log.warning("text recognition: %s", e)
                self.off = self.engine is None
        return self.engine

    def start(self, img: Image.Image) -> concurrent.futures.Future:
        return self.pool.submit(self.read, img)

    def read(self, img: Image.Image) -> list[Text]:
        """Words that stand together, with the place of each group in the picture."""
        engine = self._open()
        if engine is None:
            return []
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter

        a = np.asarray(img.convert("RGB"))
        writer = DataWriter()
        writer.write_bytes(np.dstack([a[:, :, ::-1], np.full(a.shape[:2], 255, np.uint8)]).tobytes())
        bmp = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, img.width, img.height)

        async def go():
            return await engine.recognize_async(bmp)

        out: list[Text] = []
        for line in asyncio.run(go()).lines:
            out += groups([(w.text, w.bounding_rect) for w in line.words])
        return out


def groups(words) -> list[Text]:
    """Windows joins everything at the same height into one line; a wide gap means another column or button."""
    out: list[Text] = []
    end = 0.0
    for text, r in words:
        x0, y0, x1, y1 = r.x, r.y, r.x + r.width, r.y + r.height
        if out and x0 - end < 1.1 * max(r.height, out[-1][1][3] - out[-1][1][1]):
            t, b = out[-1]
            out[-1] = (f"{t} {text}", (b[0], min(b[1], int(y0)), int(x1), max(b[3], int(y1))))
        else:
            out.append((text, (int(x0), int(y0), int(x1), int(y1))))
        end = x1
    return [(t, b) for t, b in out if any(c.isalnum() for c in t)]
