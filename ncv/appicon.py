"""App icon: built from the embedded logo (no extra files needed), applied to the control panel and the visualizer window."""
import base64
import os
import struct
import sys
import zlib

from .deps import np, pygame, tk, glfw
from .assets import _app_logo
from .core import log, log_exc

APP_ID = "NCV.NoCopyrightVisualizer"  # Windows AppUserModelID: groups the taskbar button and shows our icon instead of python.exe's
ICON_SIZES = (16, 32, 48, 64, 128, 256)


def png_bytes(rgba):
    """(h, w, 4) uint8 -> PNG file bytes (stdlib only)."""
    h, w = rgba.shape[:2]
    raw = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


_BASE = {}


def _base():
    """Square, high-resolution icon artwork: the logo cropped to its content, white on black, with a small margin."""
    if "m" not in _BASE:
        m = _app_logo()
        ys, xs = np.nonzero(m > 40)
        cy, cx = (ys.min() + ys.max()) // 2, (xs.min() + xs.max()) // 2
        half = int(max(ys.max() - ys.min(), xs.max() - xs.min()) * 0.5 / 0.84)  # content fills ~84% of the icon
        pad = np.pad(m, half)
        _BASE["m"] = pad[cy:cy + 2 * half, cx:cx + 2 * half]
    return _BASE["m"]


def icon_rgba(size):
    m = _base()
    surf = pygame.surfarray.make_surface(np.ascontiguousarray(np.stack([m] * 3, -1).transpose(1, 0, 2)))
    surf = pygame.transform.smoothscale(surf, (size, size))
    rgb = pygame.surfarray.array3d(surf).transpose(1, 0, 2)
    out = np.empty((size, size, 4), np.uint8)
    out[..., :3] = rgb
    out[..., 3] = 255
    return out


def ico_bytes(sizes=ICON_SIZES):
    """Multi-size .ico (PNG-compressed entries, Windows Vista+) for packaging with PyInstaller (--icon)."""
    pngs = [png_bytes(icon_rgba(s)) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off, ents = 6 + 16 * len(sizes), b""
    for s, p in zip(sizes, pngs):
        ents += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    return head + ents + b"".join(pngs)


def set_app_id():
    """Call before any window exists (Windows only)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            log_exc("Could not set the AppUserModelID")


def apply_icons(root, win):
    """Control panel (Tk) + visualizer window (GLFW). Failures are logged and ignored: the icon is cosmetic."""
    try:
        photos = [tk.PhotoImage(data=base64.b64encode(png_bytes(icon_rgba(s))).decode("ascii")) for s in (32, 48, 64, 128)]
        root._ncv_icons = photos  # keep references alive
        root.iconphoto(True, *photos)  # True: also the default for every dialog opened later
    except Exception:
        log_exc("Could not set the panel icon")
    try:
        glfw.set_window_icon(win, 5, [(s, s, icon_rgba(s)) for s in (16, 32, 48, 64, 128)])  # ignored by Wayland/macOS (GLFW limitation)
    except Exception:
        log("Visualizer window icon not applied (not supported on this platform/GLFW build)", "WARN")


def _launch_cmd():
    """(program, [args]) that starts this install: the frozen exe, or Python + ncs_visualizer.py."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    from . import envsetup
    py = envsetup._VPY if os.path.isfile(envsetup._VPY) else sys.executable  # thư viện nằm trong venv tự tạo -> lối tắt dùng venv
    return py, [os.path.join(root, "ncs_visualizer.py")]


def ensure_desktop_entry(create=False):
    """Linux: menu entry + icon using the real paths of this install. With create=False it only refreshes an entry that already
    exists (e.g. after the folder was moved); create=True (first-run wizard) installs it. Failures are ignored."""
    if not sys.platform.startswith("linux"):
        return
    try:
        prog, args = _launch_cmd()
        q = lambda p: '"%s"' % p.replace("\\", "\\\\").replace('"', '\\"')
        data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        icon = os.path.join(data, "icons", "hicolor", "256x256", "apps", "ncv.png")
        desk = os.path.join(data, "applications", "ncv.desktop")
        if not create and not os.path.isfile(desk):
            return
        content = ("[Desktop Entry]\nType=Application\nName=NCV\nComment=NoCopyrightVisualizer\n"
                   "Exec=%s %%F\nIcon=ncv\nTerminal=false\nCategories=AudioVideo;Audio;\n"
                   "StartupWMClass=NCV\nStartupNotify=false\n" % " ".join(q(x) for x in [prog] + args))
        for path, data_b in ((icon, png_bytes(icon_rgba(256))), (desk, content.encode("utf-8"))):
            try:
                with open(path, "rb") as f:
                    if f.read() == data_b:
                        continue
            except OSError:
                pass
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data_b)
            log("Desktop integration updated: %s" % path)
    except Exception:
        log_exc("Could not register the desktop entry")


def create_start_menu_shortcut():
    """Windows: Start menu shortcut (NCV.lnk) created through PowerShell/WScript.Shell, no extra libraries needed."""
    if sys.platform != "win32":
        return
    try:
        import subprocess
        from .core import app_data_dir
        prog, args = _launch_cmd()
        if not getattr(sys, "frozen", False):  # script mode: pythonw.exe avoids a console window
            pw = os.path.join(os.path.dirname(prog), "pythonw.exe")
            prog = pw if os.path.isfile(pw) else prog
        ico = os.path.join(app_data_dir(), "ncv.ico")
        with open(ico, "wb") as f:
            f.write(ico_bytes())
        lnk = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "NCV.lnk")
        esc = lambda x: x.replace("'", "''")
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';$s.Arguments='%s';"
              "$s.WorkingDirectory='%s';$s.IconLocation='%s';$s.Description='NCV';$s.Save()"
              % (esc(lnk), esc(prog), esc(" ".join('"%s"' % a for a in args)), esc(os.path.dirname(args[0] if args else prog)), esc(ico)))
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), capture_output=True)
        log("Start menu shortcut created: %s" % lnk)
    except Exception:
        log_exc("Could not create the Start menu shortcut")


def create_shortcut():
    if sys.platform == "win32":
        create_start_menu_shortcut()
    else:
        ensure_desktop_entry(create=True)


def supports_shortcut():
    return sys.platform == "win32" or sys.platform.startswith("linux")


def _shortcut_files():
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "NCV.lnk")]
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return [os.path.join(data, "applications", "ncv.desktop"), os.path.join(data, "icons", "hicolor", "256x256", "apps", "ncv.png")]


def has_shortcut():
    return supports_shortcut() and os.path.isfile(_shortcut_files()[0])


def remove_shortcut():
    """Removes the application-menu entry (and its icon). Refreshing never recreates it: only the Settings button / wizard do."""
    for p in _shortcut_files():
        try:
            os.remove(p)
            log("Shortcut removed: %s" % p)
        except FileNotFoundError:
            pass
        except OSError:
            log_exc("Could not remove %s" % p)
