"""Luôn ở trên cùng. X11/Windows: GLFW FLOATING. Wayland: GLFW không làm được; riêng KDE Plasma có KWin scripting qua D-Bus
-> bật/tắt 'keep above' cho cửa sổ visualizer. Compositor khác (GNOME, Sway...) thì khóa ô tick."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

from .core import log, log_warn


def is_wayland(glfw):
    try:
        return glfw.get_platform() == glfw.PLATFORM_WAYLAND
    except Exception:
        return sys.platform.startswith("linux") and bool(os.environ.get("WAYLAND_DISPLAY")) and not os.environ.get("DISPLAY")


def is_kde():
    return "kde" in (os.environ.get("XDG_CURRENT_DESKTOP", "") + os.environ.get("KDE_FULL_SESSION", "")).lower()


def _dbus(*args):
    """Gọi D-Bus session bằng gdbus hoặc dbus-send. Trả về stdout hoặc None nếu lỗi."""
    for tool in ("gdbus", "dbus-send"):
        if not shutil.which(tool):
            continue
        obj, method, params = args[0], args[1], args[2:]
        if tool == "gdbus":
            cmd = ["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", obj, "--method", method] + [str(p) for p in params]
        else:
            cmd = ["dbus-send", "--session", "--print-reply", "--dest=org.kde.KWin", obj, method] + ["string:%s" % p for p in params]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        except Exception:
            continue
        if r.returncode == 0:
            return r.stdout
    return None


def kwin_available():
    """Wayland + KDE + KWin trả lời D-Bus (ô tick được mở khóa)."""
    return is_kde() and _dbus("/Scripting", "org.freedesktop.DBus.Peer.Ping") is not None


_JS = ("var P=%d,V=%s;var L=(workspace.windowList?workspace.windowList():workspace.clientList());"
       "for(var i=0;i<L.length;i++){var c=L[i];if(c.pid===P&&String(c.resourceClass)==='ncv')c.keepAbove=V;}")


def kwin_keep_above(on):
    """Đặt keep-above cho cửa sổ visualizer (app_id 'ncv', cùng PID) bằng script KWin tạm. True nếu chạy được."""
    path, name = None, "ncv_ontop_%d" % os.getpid()
    try:
        fd, path = tempfile.mkstemp(suffix=".js", prefix="ncv_ontop_")
        with os.fdopen(fd, "w") as f:
            f.write(_JS % (os.getpid(), "true" if on else "false"))
        _dbus("/Scripting", "org.kde.kwin.Scripting.unloadScript", name)  # dọn bản cũ nếu còn
        out = _dbus("/Scripting", "org.kde.kwin.Scripting.loadScript", path, name)
        m = re.search(r"-?\d+", out or "")
        if not m or int(m.group()) < 0:
            return False
        sid = m.group()
        ok = False
        for obj in ("/Scripting/Script" + sid, "/" + sid):  # Plasma 5.x cũ dùng /<id>
            if _dbus(obj, "org.kde.kwin.Script.run") is not None:
                ok = True
                break
        _dbus("/Scripting", "org.kde.kwin.Scripting.unloadScript", name)
        log("KWin keep-above %s (%s)" % ("on" if on else "off", "ok" if ok else "failed"))
        return ok
    except Exception:
        log_warn("KWin keep-above failed")
        return False
    finally:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass


def set_on_top(glfw, win, on):
    """Trả về True nếu đã áp dụng được."""
    if is_wayland(glfw):
        return is_kde() and kwin_keep_above(on)
    glfw.set_window_attrib(win, glfw.FLOATING, glfw.TRUE if on else glfw.FALSE)
    return True


def can_set(glfw):
    """(được_phép, lý_do) -- lý_do: '' | 'wayland' (không compositor nào hỗ trợ)."""
    if not is_wayland(glfw):
        return True, ""
    return (True, "kde") if kwin_available() else (False, "wayland")
