"""Tests never touch the user's own settings, notes or recordings."""

import atexit
import os
import shutil
import tempfile

os.environ["VESPER_DATA"] = tempfile.mkdtemp(prefix="vesper-tests-")  # before anything of Vesper is imported
atexit.register(shutil.rmtree, os.environ["VESPER_DATA"], ignore_errors=True)
