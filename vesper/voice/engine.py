"""audio.cpp, the program that runs Vesper's natural voice and better ears on the graphics card.

Each model gets a program of its own, so either can leave when a game needs the memory. It listens on 127.0.0.1
only, and Windows ends it together with Vesper.
"""

from __future__ import annotations

import ctypes
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from typing import Any

from ..config import DATA, ROOT

log = logging.getLogger("vesper.engine")
EXE = ROOT / "voice_engine" / "audiocpp_server.exe"


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_nvml = None


_nvml_lock = threading.Lock()


def free_mb() -> int | None:
    """Free graphics memory, or None without an NVIDIA card."""
    global _nvml
    try:
        with _nvml_lock:  # the voice and the ears ask at the same moment at startup
            if _nvml is None:
                lib = ctypes.WinDLL("nvml.dll")
                lib.nvmlInit_v2()
                _nvml = lib
        card, m = ctypes.c_void_p(), _Memory()
        if _nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(card)) or _nvml.nvmlDeviceGetMemoryInfo(card, ctypes.byref(m)):
            return None
        return m.free >> 20
    except OSError:
        return None


class Engine:
    """One model in one program."""

    name = "engine"

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.ready = False
        self.lock = threading.Lock()  # one request at a time
        self._job = None

    def model(self) -> dict[str, Any]:
        """What to load, in the program's own words."""
        raise NotImplementedError

    def first_use(self) -> None:
        """The first request compiles things for the card, which takes seconds: do it before the user needs it."""

    def start(self) -> None:
        """Blocks until it can be used. Raises when it cannot."""
        self.stop()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        folder = DATA / "voice"
        folder.mkdir(parents=True, exist_ok=True)
        config, note = folder / f"{self.name}.json", folder / f"{self.name}.log"
        config.write_text(json.dumps({"host": "127.0.0.1", "port": self.port, "backend": "cuda", "threads": 4, "lazy_load": False,
                                      "ui": False, "models": [{"id": "vesper", **self.model()}]}), encoding="utf-8")
        libs = os.path.join(sys.prefix, "Lib", "site-packages", "nvidia")
        extra = [os.path.join(libs, d, "bin") for d in (os.listdir(libs) if os.path.isdir(libs) else [])]
        env = {**os.environ, "PATH": os.pathsep.join([*extra, os.environ["PATH"]])}
        with open(note, "wb") as out:
            self.proc = subprocess.Popen([str(EXE), "--config", str(config), "--no-ui"], cwd=EXE.parent, env=env, stdin=subprocess.DEVNULL,
                                         stdout=out, stderr=out, creationflags=0x08000000)
        self._tie(self.proc)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if self.proc is None or self.proc.poll() is not None:
                raise RuntimeError(f"the {self.name} program ended by itself; see {note}")
            try:
                c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
                c.request("GET", "/health")
                if c.getresponse().status == 200:
                    break
            except OSError:
                time.sleep(0.15)
        else:
            self.stop()
            raise RuntimeError(f"the {self.name} program did not answer in time")
        self.first_use()
        self.ready = True

    def _tie(self, proc: subprocess.Popen) -> None:
        """When Vesper ends, however that happens, Windows ends this program too and its graphics memory is free."""
        import win32api
        import win32con
        import win32job

        try:
            if self._job is None:
                self._job = win32job.CreateJobObject(None, "")
                info = win32job.QueryInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation)
                info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation, info)
            h = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, proc.pid)
            win32job.AssignProcessToJobObject(self._job, h)
        except Exception as e:  # noqa: BLE001 - pywintypes.error; stop() still ends it on a normal exit
            log.warning("could not tie the voice program to Vesper: %s", e)

    def stop(self) -> None:
        self.ready = False
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait(5)

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None
