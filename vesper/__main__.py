"""python -m vesper [--check]"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(prog="vesper")
    ap.add_argument("--check", action="store_true", help="test every part, print what works, then exit")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    # Speech recognition is on this PC already: do not ask Hugging Face about it at every start.
    if (Path.home() / ".cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo").exists():
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    from .win.windows import dpi_aware

    dpi_aware()
    from .config import Store

    store = Store()
    store.folder.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(store.folder / "vesper.log", maxBytes=2_000_000,
                                                                            backupCount=2, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("vesper").setLevel(logging.DEBUG if args.debug else logging.INFO)
    for noisy in ("httpx", "httpx2", "faster_whisper", "phonemizer", "huggingface_hub", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if args.check:
        from .check import run

        return run(store)

    import win32api
    import win32event
    import winerror

    mutex = win32event.CreateMutex(None, False, "VesperDesktopAssistant")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        logging.warning("Vesper is already running")
        return 0
    from PySide6.QtWidgets import QApplication

    from .app import Host
    from .ui import Bridge, Ui
    from .win.priority import boost

    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Vesper")
    bridge = Bridge()
    host = Host(store, bridge)
    ui = Ui(host, bridge)  # noqa: F841 - keeps the windows alive
    host.start()
    boost()
    code = app.exec()
    del mutex
    os._exit(code)  # audio and GPU threads may still be running


if __name__ == "__main__":
    sys.exit(main())
