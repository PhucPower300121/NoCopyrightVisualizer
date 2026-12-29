"""Hộp thoại mở/lưu: mỗi loại file nhớ một thư mục riêng, giữ qua các phiên."""
import json
import os
import subprocess
import sys
from tkinter import filedialog
from .core import app_data_dir


def _user_dir(xdg, name):
    """Thư mục Music / Pictures / Videos của người dùng."""
    if sys.platform.startswith("linux"):
        try:
            p = subprocess.run(["xdg-user-dir", xdg], capture_output=True, text=True, timeout=3).stdout.strip()
            if os.path.isdir(p) and p != os.path.expanduser("~"):
                return p
        except (OSError, subprocess.SubprocessError):
            pass
    p = os.path.join(os.path.expanduser("~"), name)
    return p if os.path.isdir(p) else os.path.expanduser("~")


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


DEFAULTS = {"music": ("MUSIC", "Music"), "playlist": ("MUSIC", "Music"), "lyrics": ("MUSIC", "Music"),
            "background": ("PICTURES", "Pictures"), "logo": ("PICTURES", "Pictures"), "video": ("VIDEOS", "Videos")}


def _file():
    return os.path.join(app_data_dir(), "dirs.json")


def _load():
    try:
        with open(_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


_busy = False


def _ask(func, kind, kw):
    global _busy
    if _busy:  # đang có hộp thoại: bỏ qua (vd. bấm phím tắt ở cửa sổ visualizer)
        return ""
    start = _load().get(kind)
    if not (isinstance(start, str) and os.path.isdir(start)):
        start = _user_dir(*DEFAULTS[kind]) if kind in DEFAULTS else _app_dir()
    kw["initialdir"] = start
    _busy = True
    try:
        res = func(**kw)
    finally:
        _busy = False
    if res:
        first = res if isinstance(res, str) else kw["parent"].tk.splitlist(res)[0]
        d = _load()
        d[kind] = os.path.dirname(os.path.abspath(first))
        try:
            with open(_file(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
        except OSError:
            pass
    return res


def open_file(kind, **kw):
    return _ask(filedialog.askopenfilename, kind, kw)


def open_files(kind, **kw):
    return _ask(filedialog.askopenfilenames, kind, kw)


def save_file(kind, **kw):
    return _ask(filedialog.asksaveasfilename, kind, kw)
