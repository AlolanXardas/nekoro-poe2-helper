"""Restarts Nekoro PoE2 Helper run from source: asks the running copy to quit (like Quit in its tray menu, so the
Discord status and the tray icon are cleared), waits until it is gone, then starts it again with pythonw.
Run: python tools/restart.py"""
import ctypes
import os
import subprocess
import sys
import time

user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
WM_CLOSE, SYNCHRONIZE = 0x0010, 0x00100000
PROGRAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def running():
    handle = kernel32.OpenMutexW(SYNCHRONIZE, False, "NekoroPoE2Helper")
    if handle:
        kernel32.CloseHandle(handle)
    return bool(handle)


def main():
    hwnd = user32.FindWindowW("NekoroPoE2HelperTray", None)
    if hwnd:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    deadline = time.time() + 15
    while running() and time.time() < deadline:
        time.sleep(0.3)
    if running():
        print("The program did not quit; close it from its tray menu and run this again.")
        return 1
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    subprocess.Popen([pythonw, os.path.join(PROGRAM, "Nekoro PoE2 Helper.pyw")], cwd=PROGRAM,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    for _ in range(30):
        time.sleep(0.5)
        if running():
            print("Restarted.")
            return 0
    print("Started, but it is not running: see logs/error.log.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
