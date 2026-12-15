"""Notices Ctrl+C / Ctrl+Alt+C pressed while the game window is in front, and the user's own key for opening the
panel (Settings > Keys).

Only listens: every key goes on to the game unchanged, nothing is ever sent to the game and nothing is read
from it. Runs in its own thread with its own message loop (a low-level hook needs one); the callbacks are called
from that thread, so they must not touch Tk and must return fast (Windows drops slow hooks).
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
user32.GetKeyNameTextW.argtypes = [wintypes.LONG, wintypes.LPWSTR, ctypes.c_int]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_QUIT = 0x0012
VK_C, VK_ESCAPE = 0x43, 0x1B
VK_SHIFT, VK_CONTROL, VK_MENU, VK_RMENU = 0x10, 0x11, 0x12, 0xA5
# Shift, Ctrl, Alt and Windows keys on both sides: never a key on their own
MODIFIER_KEYS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}
LLKHF_EXTENDED, LLKHF_INJECTED = 0x01, 0x10
GAME_CLASS = "POEWindowClass"
REPEAT_GAP_MS = 1500  # longer than the longest Windows key repeat delay (1 s)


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


def _held(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def key_name(vk, scan, extended):
    """The key's name as Windows writes it on the user's keyboard layout ("F2", "Num 5", "Page Down")."""
    buf = ctypes.create_unicode_buffer(32)
    if user32.GetKeyNameTextW((scan << 16) | ((1 << 24) if extended else 0), buf, 32) and buf.value:
        return buf.value
    return f"Key {vk}"


def combo_text(key):
    """{"vk", "ctrl", "alt", "shift", "name"} -> "Ctrl+Shift+F2"; None -> ""."""
    if not key:
        return ""
    parts = [m for m, on in (("Ctrl", key.get("ctrl")), ("Alt", key.get("alt")), ("Shift", key.get("shift"))) if on]
    return "+".join(parts + [key.get("name") or f"Key {key.get('vk')}"])


class CopyKeyWatcher:
    """on_copy(game_hwnd, clipboard_sequence_number, alt, right_alt) once per press of C with Ctrl held, game in front;
    on_open(front_hwnd) once per press of the panel key (open_key) anywhere;
    capture(callback): the next key pressed with its modifiers goes to callback(key dict or None for Esc)."""

    def __init__(self, on_copy, on_open=None):
        self.on_copy, self.on_open = on_copy, on_open
        self.open_key = None  # {"vk", "ctrl", "alt", "shift"} set from Settings, None = no own key
        self.capturing = None
        self.hook = None
        self.thread_id = None
        self.down = {}  # keys held -> time (ms) of their last key-down, so key repeat is ignored
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True, name="keys").start()
        ready.wait(5)

    @property
    def listening(self):
        return bool(self.hook)

    def capture(self, callback):
        self.capturing = callback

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
                vk = kb.vkCode
                if wparam in (WM_KEYUP, WM_SYSKEYUP):
                    self.down.pop(vk, None)
                elif wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    last = self.down.get(vk)
                    self.down[vk] = kb.time
                    # held keys repeat many times a second; a longer gap means a new press (a key-up that
                    # never came, e.g. while a secure screen had the keyboard, must not silence the key for good)
                    new_press = last is None or (kb.time - last) & 0xFFFFFFFF > REPEAT_GAP_MS
                    if new_press and not kb.flags & LLKHF_INJECTED:
                        self._pressed(kb, vk)
        except Exception:
            pass  # never let an error block the keyboard
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _pressed(self, kb, vk):
        if vk in MODIFIER_KEYS:
            return
        if self.capturing is not None:
            callback, self.capturing = self.capturing, None
            if vk == VK_ESCAPE:
                callback(None)
            else:
                callback({"vk": vk, "ctrl": _held(VK_CONTROL), "alt": _held(VK_MENU), "shift": _held(VK_SHIFT),
                          "name": key_name(vk, kb.scanCode, kb.flags & LLKHF_EXTENDED)})
            return
        ctrl = _held(VK_CONTROL)
        if vk == VK_C and ctrl:
            hwnd = user32.GetForegroundWindow()
            if is_game(hwnd):
                self.on_copy(hwnd, user32.GetClipboardSequenceNumber(), _held(VK_MENU), _held(VK_RMENU))
            return
        key = self.open_key
        if (key and self.on_open and vk == key.get("vk") and ctrl == bool(key.get("ctrl"))
                and _held(VK_MENU) == bool(key.get("alt")) and _held(VK_SHIFT) == bool(key.get("shift"))):
            self.on_open(user32.GetForegroundWindow())

    def stop(self):
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
