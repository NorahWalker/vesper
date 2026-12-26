"""Shared by the scripts here: finds the project, and keeps what they write out of it (settings, logs, pictures go to %TEMP%/vesper_dev)."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = tempfile.gettempdir().replace("\\", "/") + "/vesper_dev"
os.makedirs(OUT, exist_ok=True)
sys.path[:0] = [ROOT, ROOT + "/tests"]
os.environ["PYTHONPATH"] = os.pathsep.join((ROOT, ROOT + "/tests"))  # for windows opened by a script
for stream in (sys.stdout, sys.stderr):
    if stream:
        stream.reconfigure(encoding="utf-8")
