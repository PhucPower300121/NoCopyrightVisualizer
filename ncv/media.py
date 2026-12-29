import os
import subprocess
from .core import SETTINGS, _NOWIN, log_warn


# ----------------------------------------------------------------------------- MEDIA INPUT (audio + video)
AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".flac")  # decoded directly by pygame


FF_AUDIO_EXTS = (".m4a", ".aac", ".wma", ".opus", ".ac3")  # audio formats pygame lacks: via FFmpeg


VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".flv", ".wmv", ".ts", ".mpg", ".mpeg", ".3gp")


MEDIA_EXTS = AUDIO_EXTS + FF_AUDIO_EXTS + VIDEO_EXTS


def _glob(exts):
    return " ".join("*" + e + " *" + e.upper() for e in exts)  # Linux file dialogs match case-sensitively


_FF_WARNED = set()


def find_ffmpeg(mode=None, path=None, strict=False):
    """Pick the FFmpeg to use according to Edit > Cài đặt. strict=True: no fallback when the chosen source is missing."""
    import shutil
    mode = mode or SETTINGS["ffmpeg_mode"]
    path = SETTINGS["ffmpeg_path"] if path is None else path
    system = lambda: (path if path and os.path.isfile(path) else None) or shutil.which("ffmpeg")  # Extend: file đã chọn (...) trước, không có thì PATH
    order = {"bundled": [native_ffmpeg], "path": [system]}.get(mode, [native_ffmpeg, system])
    for f in order:
        r = f()
        if r:
            return r
    if strict:
        return None
    if mode in ("bundled", "path"):  # chosen source is gone: keep the app working with the automatic choice
        if (mode, path) not in _FF_WARNED:
            _FF_WARNED.add((mode, path))
            log_warn("Configured FFmpeg source '%s' (%s) is unavailable, falling back to automatic" % (mode, path or "-"))
        for f in (native_ffmpeg, system):
            r = f()
            if r:
                return r
    return None


ANIM_EXTS = (".gif",) + VIDEO_EXTS


def ffmpeg_version(ff):
    """First line of `ffmpeg -version`, '' if it can't run."""
    try:
        r = subprocess.run([ff, "-version"], capture_output=True, timeout=20, creationflags=_NOWIN)
        return r.stdout.decode("utf-8", "ignore").splitlines()[0].strip() if r.returncode == 0 and r.stdout else ""
    except Exception:
        return ""


def native_ffmpeg():
    """FFmpeg đi kèm thư viện imageio-ffmpeg (app đóng gói sẵn nên luôn có). None nếu thiếu thư viện."""
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        return p if p and os.path.isfile(p) else None
    except Exception:
        return None
