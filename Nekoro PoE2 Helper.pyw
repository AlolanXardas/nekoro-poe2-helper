"""Nekoro PoE2 Helper: price checks, market search, currency rates, stash regex and a Discord status for Path of
Exile 2."""
import ctypes
import logging
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from logging.handlers import RotatingFileHandler

from nekoro.userdata import data_folder, only_copy, take_over

DATA = data_folder(ROOT)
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

installed = os.environ.pop("NEKORO_INSTALL", "") == "1"  # started by Install.cmd: an older copy makes way
old_folders = os.environ.pop("NEKORO_OLD", "").split("|")  # where the shortcuts pointed before
mutex = only_copy(replace=installed)
if not mutex:
    if installed:
        ctypes.windll.user32.MessageBoxW(None, "An older copy is still running. Quit it (right click its tray icon, "
                                         "Quit), then run Install.cmd again.", "Nekoro PoE2 Helper", 0x40)
    sys.exit(0)
taken = take_over(DATA, [ROOT, *old_folders])
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from nekoro.ui import App  # noqa: E402

logging.getLogger("nekoro").info("Started")
if taken:
    logging.getLogger("nekoro").info("Settings taken over from %s", taken)
App(ROOT, DATA).run()
