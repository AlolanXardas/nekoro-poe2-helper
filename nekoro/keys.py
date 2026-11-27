"""Notices Ctrl+C / Ctrl+Alt+C pressed while the game window is in front.

Only listens: the key goes on to the game unchanged, nothing is ever sent to the game and nothing is
read from it. Runs in its own thread with its own message loop (a low-level hook needs one); the callback
is called from that thread, so it must not touch Tk and must return fast (Windows drops slow hooks).
"""
import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_QUIT = 0x0012
VK_C, VK_CONTROL = 0x43, 0x11
LLKHF_INJECTED = 0x10
GAME_CLASS = "POEWindowClass"


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


def is_game(hwnd):
    if not hwnd:
        return False
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    if buf.value == GAME_CLASS:
        return True
    user32.GetWindowTextW(hwnd, buf, 64)
    return buf.value.startswith("Path of Exile")


class CopyKeyWatcher:
    """on_copy(game_hwnd, clipboard_sequence_number) is called once per press of C with Ctrl held."""

    def __init__(self, on_copy):
        self.on_copy = on_copy
        self.hook = None
        self.thread_id = None
        self.c_down = False  # ignores key repeat while C is held
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True, name="keys").start()
        ready.wait(5)

    @property
    def listening(self):
        return bool(self.hook)

    def _run(self, ready):
        try:
            self.thread_id = kernel32.GetCurrentThreadId()
            self._proc = HOOKPROC(self._hook)  # keep a reference, Windows calls it later
            self.hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        finally:
            ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _hook(self, code, wparam, lparam):
        try:
            if code == 0:
                kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if kb.vkCode == VK_C:
                    if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if (not self.c_down and not kb.flags & LLKHF_INJECTED
                                and user32.GetAsyncKeyState(VK_CONTROL) & 0x8000):
                            hwnd = user32.GetForegroundWindow()
                            if is_game(hwnd):
                                self.on_copy(hwnd, user32.GetClipboardSequenceNumber())
                        self.c_down = True
                    elif wparam in (WM_KEYUP, WM_SYSKEYUP):
                        self.c_down = False
        except Exception:
            pass  # never let an error block the keyboard
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def stop(self):
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
