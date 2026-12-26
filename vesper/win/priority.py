"""Let Vesper's short bursts of work go ahead of long jobs (renders, builds) on a busy PC.

Vesper is idle almost all the time, so other programs lose very little.
"""

from __future__ import annotations

import ctypes
import logging

import psutil

log = logging.getLogger("vesper.priority")
_GPU_NORMAL, _GPU_HIGH = 2, 4  # D3DKMT_SCHEDULINGPRIORITYCLASS


def boost(on: bool = True) -> None:
    """This process only: above-normal on the processor, high on the graphics card."""
    try:
        psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS if on else psutil.NORMAL_PRIORITY_CLASS)
    except psutil.Error as e:
        log.info("processor priority not changed: %s", e)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    set_class = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
    status = set_class(ctypes.c_void_p(kernel32.GetCurrentProcess()), _GPU_HIGH if on else _GPU_NORMAL)
    if status:
        log.info("graphics priority not changed: 0x%08X", status & 0xFFFFFFFF)


def boost_children() -> None:
    """Child helper processes spawned by Vesper (voice engine, Codex app-server)."""
    for p in psutil.Process().children(recursive=True):
        try:
            if p.name().lower() in ("audiocpp_server.exe", "codex.exe"):
                p.nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
        except psutil.Error:
            pass
