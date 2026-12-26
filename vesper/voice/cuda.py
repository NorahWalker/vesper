"""Makes the CUDA libraries that pip installed visible to Windows."""

from __future__ import annotations

import glob
import os
import sys

_done = False


def enable() -> None:
    global _done
    if _done:
        return
    _done = True
    for folder in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
        os.add_dll_directory(folder)
        os.environ["PATH"] = folder + os.pathsep + os.environ["PATH"]
