from .version import APP_VERSION, APP_CODENAME as _CODENAME  # sửa số phiên bản ở version.py
from .i18n import T
from .deps import np, glfw, pygame, OpenGL, tk
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time


# ----------------------------------------------------------------------------- LOGGING


APP_CODENAME = T(_CODENAME)


PRIORITY_LABEL = T("Tự nâng ứng dụng lên mức ưu tiên cao") + (" (Windows)" if sys.platform == "win32" else T(" (Linux/macOS: cần quyền nice -5)"))


_LOGLOCK = threading.RLock()


_LOGFILE = [None]


_FAULT_FH = [None]


LOG_MAX_BYTES, LOG_BACKUPS = 1 << 20, 3


# App-wide settings (Edit > Cài đặt). Stored in settings.json in the data folder, independent of layout/color presets (.ncvp).
DEFAULT_SETTINGS = {"ffmpeg_mode": "auto", "ffmpeg_path": "", "default_volume": 80, "autoplay_on_add": True, "log_max_mb": 1,
                    "remember_session": False, "precise_time": True, "high_priority": True, "low_battery_saver": False, "battery_low_pct": 20,
                    "vid_engine": "native", "vid_vcodec": "H.264", "vid_acodec": "MP3", "vid_container": "MP4",
                    "anim_hwaccel": True, "lang": "vi", "first_run_done": True}


SETTINGS = dict(DEFAULT_SETTINGS)


def vid_snapshot():
    """The 4 default-encoder settings; compared to know whether the video dialog still has to adopt them."""
    return tuple(SETTINGS[k] for k in ("vid_engine", "vid_vcodec", "vid_acodec", "vid_container"))


def app_data_dir():
    """Per-user data folder (%APPDATA%/NCV on Windows) for logs, recent presets and cached assets."""
    if sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "NCV")
    try:
        os.makedirs(d, exist_ok=True)
        return d
    except OSError:
        return tempfile.gettempdir()


def _rotate_log(path):
    """ncv.log -> ncv.log.1 -> ncv.log.2 ... when the file grows past LOG_MAX_BYTES."""
    try:
        if os.path.exists(path) and os.path.getsize(path) > int(SETTINGS.get("log_max_mb", 1)) * LOG_MAX_BYTES:
            for i in range(LOG_BACKUPS, 0, -1):
                src = path if i == 1 else "%s.%d" % (path, i - 1)
                if os.path.exists(src):
                    os.replace(src, "%s.%d" % (path, i))
    except OSError:
        pass


def log_path():
    if _LOGFILE[0] is None:
        env = os.environ.get("NCV_LOG")  # override: NCV_LOG=C:/path/to/file.log
        cands = ([env] if env else []) + [os.path.join(app_data_dir(), "logs", "ncv.log"), os.path.join(tempfile.gettempdir(), "ncv.log")]
        for path in cands:
            try:
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
                _rotate_log(path)
                open(path, "a", encoding="utf-8").close()
                _LOGFILE[0] = path
                break
            except Exception:
                continue
    return _LOGFILE[0]


def log(msg, level="INFO"):
    """Append one line: 'YYYY-MM-DD HH:MM:SS.mmm [LEVEL] [thread] message'."""
    try:
        t = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)
        with _LOGLOCK:
            p = log_path()
            if p:
                with open(p, "a", encoding="utf-8") as f:
                    f.write("%s [%s] [%s] %s\n" % (stamp, level, threading.current_thread().name, msg))
    except Exception:
        pass


def log_warn(msg):
    log(msg, "WARN")


def log_error(msg):
    log(msg, "ERROR")


def log_exc(msg):
    """ERROR line followed by the traceback of the exception currently being handled."""
    import traceback
    log("%s\n%s" % (msg, traceback.format_exc().rstrip()), "ERROR")


def open_path(path):
    """Open a folder or file with the OS handler (Explorer / Finder / xdg-open). False if that was not possible."""
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            log_warn("xdg-open is not installed: cannot open %s" % path)
            return False
        return True
    except Exception:
        log_exc("Could not open %s" % path)
        return False


def _txt(x):
    return x.decode("utf-8", "ignore") if isinstance(x, bytes) else str(x)


def load_settings():
    p = os.path.join(app_data_dir(), "settings.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        log("No settings file yet, using defaults (%s)" % p)
        return
    except Exception:
        log_exc("Could not read settings file, using defaults: %s" % p)
        return
    if not isinstance(d, dict):
        log_warn("Settings file is not a JSON object, using defaults")
        return
    for k, ref in DEFAULT_SETTINGS.items():
        if k in d:
            try:
                SETTINGS[k] = bool(d[k]) if isinstance(ref, bool) else int(d[k]) if isinstance(ref, int) else str(d[k])
            except (TypeError, ValueError):
                log_warn("Ignored invalid setting %s=%r" % (k, d[k]))
    if SETTINGS["ffmpeg_mode"] == "custom":  # bản cũ: "chọn file thủ công" nay là Extend FFmpeg + nút ...
        SETTINGS["ffmpeg_mode"] = "path"
    if SETTINGS["ffmpeg_mode"] not in ("auto", "bundled", "path"):
        SETTINGS["ffmpeg_mode"] = "auto"
    if SETTINGS["lang"] not in ("vi", "en", "ja", "auto"):
        SETTINGS["lang"] = DEFAULT_SETTINGS["lang"]
    SETTINGS["default_volume"] = min(max(SETTINGS["default_volume"], 0), 100)
    SETTINGS["log_max_mb"] = min(max(SETTINGS["log_max_mb"], 1), 50)
    SETTINGS["battery_low_pct"] = min(max(SETTINGS["battery_low_pct"], 5), 50)
    for k, ok in (("vid_engine", ("native", "extend", "mjpeg")), ("vid_vcodec", ("H.264", "AV1")), ("vid_acodec", ("MP3", "OGG", "WAV")),
                  ("vid_container", ("MP4", "MKV"))):
        if SETTINGS[k] not in ok:
            SETTINGS[k] = DEFAULT_SETTINGS[k]
    log("Settings loaded: %s" % SETTINGS)


def save_settings():
    p = os.path.join(app_data_dir(), "settings.json")
    try:
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(SETTINGS, f, ensure_ascii=False, indent=1)
        os.replace(p + ".tmp", p)  # atomic: a crash while saving never leaves a broken file
        return True
    except OSError:
        log_exc("Could not save settings: %s" % p)
        return False


def log_environment():
    import platform
    from .media import find_ffmpeg
    try:
        info = [("App", APP_VERSION), ("Python", sys.version.replace("\n", " ")), ("OS", platform.platform()),
                ("Machine", platform.machine()), ("CPU cores", os.cpu_count()), ("Frozen", bool(getattr(sys, "frozen", False))),
                ("Executable", sys.executable), ("Script", os.path.abspath(__file__)),
                ("Args", sys.argv[1:]), ("Working dir", os.getcwd()), ("Data dir", app_data_dir()), ("Log file", log_path()),
                ("numpy", np.__version__), ("pygame", getattr(pygame, "ver", "?")), ("glfw", getattr(glfw, "__version__", "?")),
                ("PyOpenGL", getattr(OpenGL, "__version__", "?")), ("Tk", tk.TkVersion), ("FFmpeg", find_ffmpeg())]
        log("Environment: " + " | ".join("%s=%s" % kv for kv in info))
    except Exception:
        log_exc("Could not collect environment info")


def install_hooks():
    """Log every uncaught exception (main thread, worker threads, hard crashes) to the log file."""
    import traceback
    import faulthandler

    def exc(t, v, tb):
        log_error("Unhandled exception:\n" + "".join(traceback.format_exception(t, v, tb)).rstrip())
        sys.__excepthook__(t, v, tb)
    sys.excepthook = exc
    threading.excepthook = lambda a: log_error("Unhandled exception in thread %s:\n%s" % (
        a.thread.name if a.thread else "?", "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)).rstrip()))
    sys.unraisablehook = lambda u: log_warn("Unraisable exception: %s: %s" % (getattr(u.exc_type, "__name__", "?"), u.exc_value))
    try:
        pth = log_path()
        if pth:
            _FAULT_FH[0] = open(pth, "a")  # keep the handle alive: hard crashes (segfaults) also leave a trace
            faulthandler.enable(_FAULT_FH[0])
    except Exception:
        pass
    log("=== SESSION START ===")
    load_settings()
    log_environment()


POLL_GLFW = sys.platform != "win32" or bool(os.environ.get("NCV_GLFW_POLL"))  # NCV_GLFW_POLL=1: ép dùng glfwPollEvents


_NOWIN = 0x08000000 if os.name == "nt" else 0


def schedule_factory_reset():
    """Wipe settings + saved session and start NCV again when this process exits, so the first-run wizard shows up again.
    Done at exit (not now) so that nothing written during shutdown brings the old settings back."""
    import atexit
    import subprocess

    def _do():
        for name in ("settings.json", "session.json"):
            try:
                os.remove(os.path.join(app_data_dir(), name))
            except OSError:
                pass
        cmd = list(getattr(sys, "orig_argv", None) or [sys.executable] + sys.argv)
        try:
            kw = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        except OSError:
            pass
    atexit.register(_do)
