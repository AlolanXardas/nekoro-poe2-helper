"""Where the settings, saved presets, cache and logs live, and taking them over from an older copy of the program.

The download keeps them in %LOCALAPPDATA%/Nekoro PoE2 Helper, so a new version finds them wherever it is unpacked.
Up to 1.3.2 they were next to the program; run from source they still are."""
import ctypes
import logging
import os
import shutil
import time

log = logging.getLogger("nekoro")
WM_CLOSE = 0x0010
ALREADY_EXISTS = 183


def data_folder(root):
    if not os.path.exists(os.path.join(root, "runtime", "pythonw.exe")):  # run from source
        try:
            probe = os.path.join(root, ".write_test")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            return root
        except OSError:
            pass
    folder = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Nekoro PoE2 Helper")
    os.makedirs(folder, exist_ok=True)
    return folder


def take_over(data, folders):
    """Copies the settings of an older version from the first of the folders that has them, unless `data` has its own.
    The old files stay where they are. Returns the folder used, or None."""
    if os.path.exists(os.path.join(data, "config.json")):
        return None
    for old in folders:
        if not old or not os.path.exists(os.path.join(old, "config.json")):
            continue
        if os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(data)):
            continue
        try:
            if os.path.isdir(os.path.join(old, "cache")):  # also holds the trade site's waiting time and seen listings
                shutil.copytree(os.path.join(old, "cache"), os.path.join(data, "cache"), dirs_exist_ok=True)
        except OSError:
            log.exception("Could not copy the old cache")
        try:
            for name in ("presets.json", "config.json"):  # config.json last: it marks the copy as done
                if os.path.exists(os.path.join(old, name)):
                    part = os.path.join(data, name + ".part")
                    shutil.copyfile(os.path.join(old, name), part)
                    os.replace(part, os.path.join(data, name))
        except OSError:
            log.exception("Could not copy the old settings")
            continue
        return old
    return None


def only_copy(replace=False, seconds=15):
    """A handle that marks this copy of the program as the running one, or None when another one runs.
    replace: ask the other one to quit first (like Quit in its tray menu)."""
    kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
    deadline, asked = time.time() + seconds, False
    while True:
        handle = kernel32.CreateMutexW(None, False, "NekoroPoE2Helper")
        if kernel32.GetLastError() != ALREADY_EXISTS:
            return handle
        kernel32.CloseHandle(handle)
        if not replace or time.time() > deadline:
            return None
        if not asked:
            hwnd = user32.FindWindowW("NekoroPoE2HelperTray", None)
            if hwnd:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                asked = True
        time.sleep(0.2)
