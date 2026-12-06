"""Nekoro PoE2 Helper: price checks, market search, currency rates, stash regex and a Discord status for Path of
Exile 2."""
import ctypes
import logging
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from logging.handlers import RotatingFileHandler


def data_folder():
    """Settings, cache and logs live next to the program; where that is not allowed (e.g. Program Files),
    in %LOCALAPPDATA%/Nekoro PoE2 Helper instead."""
    try:
        probe = os.path.join(ROOT, ".write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return ROOT
    except OSError:
        folder = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Nekoro PoE2 Helper")
        os.makedirs(folder, exist_ok=True)
        return folder


DATA = data_folder()
LOGS = os.path.join(DATA, "logs")
os.makedirs(LOGS, exist_ok=True)
fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
activity = RotatingFileHandler(os.path.join(LOGS, "activity.log"), maxBytes=2_000_000, backupCount=2,
                               encoding="utf-8")  # everything the program does
errors = logging.FileHandler(os.path.join(LOGS, "error.log"), encoding="utf-8")
errors.setLevel(logging.WARNING)
for handler in (activity, errors):
    handler.setFormatter(fmt)
    logging.getLogger().addHandler(handler)
logging.getLogger().setLevel(logging.INFO)

mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "NekoroPoE2Helper")
if ctypes.windll.kernel32.GetLastError() == 183:  # already running
    sys.exit(0)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from nekoro.ui import App  # noqa: E402

logging.getLogger("nekoro").info("Started")
App(ROOT, DATA).run()
