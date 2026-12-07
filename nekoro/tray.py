"""Notification area (tray) icon and clipboard listener through the Win32 API.

Runs in its own thread; callbacks are called from that thread, so they must not touch Tk.
"""
import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.LPVOID]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
user32.RemoveClipboardFormatListener.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WM_APP_TRAY = 0x8001
WM_CLIPBOARDUPDATE = 0x031D
WM_QUIT = 0x0012
WM_CLOSE = 0x0010
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_GRAYED, MF_SEPARATOR = 0x0, 0x1, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON),
    ]


class TrayIcon:
    """menu: list of (label, callback); callback None = greyed text, label None = separator."""

    def __init__(self, icon_path, tooltip, menu, on_click, on_clipboard, on_quit=None):
        self.menu = menu
        self.on_click = on_click
        self.on_clipboard = on_clipboard
        self.on_quit = on_quit
        self.icon_path, self.tooltip = icon_path, tooltip
        self.hwnd = None
        self.listening = False
        self.thread_id = None
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self.data = NOTIFYICONDATAW()
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True, name="tray").start()
        ready.wait(5)

    def _run(self, ready):
        """Own thread with its own message loop: Windows calls _wndproc here, never inside Tk's loop
        (a ctypes callback from inside Tk's mainloop crashes Python 3.14)."""
        try:
            self._create()
        finally:
            ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _create(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        self._proc = WNDPROC(self._wndproc)  # keep a reference, Windows calls it later
        hinst = kernel32.GetModuleHandleW(None)
        cls = WNDCLASSW()
        cls.lpfnWndProc = self._proc
        cls.hInstance = hinst
        cls.lpszClassName = "NekoroPoE2HelperTray"
        user32.RegisterClassW(ctypes.byref(cls))
        self.hwnd = user32.CreateWindowExW(0, cls.lpszClassName, "Nekoro PoE2 Helper", 0, 0, 0, 0, 0,
                                           None, None, hinst, None)
        self.hicon = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        self.data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        self.data.hWnd = self.hwnd
        self.data.uID = 1
        self.data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self.data.uCallbackMessage = WM_APP_TRAY
        self.data.hIcon = self.hicon
        self.data.szTip = self.tooltip[:127]
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.data))
        # Windows tells this window about every copy, so nothing has to poll the clipboard
        self.listening = bool(user32.AddClipboardFormatListener(self.hwnd))

    def set_tooltip(self, text):
        self.data.szTip = text[:127]
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.data))

    def remove(self):
        if self.hwnd:
            user32.RemoveClipboardFormatListener(self.hwnd)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.data))
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)

    def _show_menu(self):
        hmenu = user32.CreatePopupMenu()
        for i, (label, callback) in enumerate(self.menu, start=1):
            if label is None:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(hmenu, MF_STRING | (MF_GRAYED if callback is None else 0), i, label)
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(self.hwnd)
        chosen = user32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, point.x, point.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, 0, 0, 0)
        user32.DestroyMenu(hmenu)
        if chosen and self.menu[chosen - 1][1]:
            self.menu[chosen - 1][1]()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_APP_TRAY:
            if lparam == WM_RBUTTONUP:
                self._show_menu()
            elif lparam == WM_LBUTTONUP:
                self.on_click()
            return 0
        if msg == WM_CLIPBOARDUPDATE:
            self.on_clipboard()
            return 0
        if msg == WM_CLOSE:  # tools/restart.py asks the running program to quit (same as Quit in the menu)
            if self.on_quit:
                self.on_quit()
            return 0
        if msg == self.taskbar_created:  # Explorer restarted
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.data))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
