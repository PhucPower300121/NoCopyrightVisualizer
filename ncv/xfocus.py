"""X11/XWayland: biết cửa sổ đang hoạt động có phải của app hay không (để đóng menu)."""
import ctypes
import ctypes.util
import os
import sys
import threading
import time

_x = None


def _lib():
    global _x
    if _x is None:
        _x = False
        path = ctypes.util.find_library("X11") if sys.platform.startswith("linux") else None
        if path:
            x, P, W = ctypes.CDLL(path), ctypes.POINTER, ctypes.c_ulong
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = x.XInternAtom.restype = W
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XGetWindowProperty.argtypes = [ctypes.c_void_p, W, W, ctypes.c_long, ctypes.c_long, ctypes.c_int, W,
                                             P(W), P(ctypes.c_int), P(W), P(W), P(P(W))]
            x.XGetInputFocus.argtypes = [ctypes.c_void_p, P(W), P(ctypes.c_int)]
            x.XFree.argtypes = [ctypes.c_void_p]
            d = x.XOpenDisplay(None)
            if d:
                root = x.XDefaultRootWindow(d)
                _x = (x, d, root, x.XInternAtom(d, b"_NET_ACTIVE_WINDOW", 0))
    return _x


def active_window():
    """Id cửa sổ đang hoạt động; 0 = không có (vd. đang ở app Wayland); None = không xác định được."""
    if not _lib():
        return None
    x, d, root, atom = _x
    typ, fmt, n, rest, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.POINTER(ctypes.c_ulong)()
    if x.XGetWindowProperty(d, root, atom, 0, 1, 0, 0, typ, fmt, n, rest, data) != 0 or not data:
        return None
    win = data[0] if n.value else 0
    x.XFree(data)
    return win


def input_focus():
    """Id cửa sổ đang nhận bàn phím theo X server; None nếu không dùng X11."""
    if not _lib():
        return None
    x, d = _x[:2]
    win, revert = ctypes.c_ulong(), ctypes.c_int()
    x.XGetInputFocus(d, win, revert)
    return win.value


def watch_windows_menus():
    """Windows: luồng phụ đóng menu khi app khác lên trước (vòng lặp menu chặn luồng chính)."""
    if sys.platform != "win32":
        return
    from ctypes import wintypes as wt
    u = ctypes.WinDLL("user32")

    class GUI(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD)] + [(n, wt.HWND) for n in (
            "hwndActive", "hwndFocus", "hwndCapture", "hwndMenuOwner", "hwndMoveSize", "hwndCaret")] + [("rc", wt.RECT)]
    u.GetForegroundWindow.restype = wt.HWND
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    tid, me = threading.get_native_id(), os.getpid()

    def loop():
        while True:
            time.sleep(0.15)
            pid, info = wt.DWORD(), GUI(cbSize=ctypes.sizeof(GUI))
            u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
            if pid.value != me and u.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.flags & 0x14:  # đang mở menu
                u.PostMessageW(info.hwndMenuOwner, 0x001F, 0, 0)  # WM_CANCELMODE
    threading.Thread(target=loop, daemon=True).start()
