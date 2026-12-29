from .i18n import T
from .deps import np, pygame
import os
import subprocess
import threading
import time
from .core import SETTINGS, _NOWIN, log, log_exc, log_warn
from .media import FF_AUDIO_EXTS, VIDEO_EXTS, find_ffmpeg


def decode_audio(path, sr=44100):
    """File -> int16 stereo array (n, 2) at the mixer rate.
    Video files (and audio formats pygame can't read) go through FFmpeg with -vn: only the audio track is extracted,
    the picture is never decoded or shown, so a video costs no GPU while it plays as sound."""
    ext = os.path.splitext(path)[1].lower()
    via_ff = ext in VIDEO_EXTS or ext in FF_AUDIO_EXTS
    if not via_ff:
        try:
            arr = pygame.sndarray.array(pygame.mixer.Sound(path))
            return np.stack([arr, arr], axis=1) if arr.ndim == 1 else arr
        except Exception:
            if not find_ffmpeg():
                raise
            log_warn("pygame could not decode %s, falling back to FFmpeg" % path)
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError(T("Cần FFmpeg để đọc file này (không tìm thấy FFmpeg)."))
    t0 = time.perf_counter()
    r = subprocess.run([ff, "-v", "error", "-nostdin", "-i", path, "-vn", "-sn", "-dn", "-ac", "2", "-ar", str(sr), "-f", "s16le", "pipe:1"],
                       capture_output=True, creationflags=_NOWIN)
    data = r.stdout
    if r.returncode != 0 or len(data) < 4:
        err = r.stderr.decode("utf-8", "ignore").strip().splitlines()
        raise RuntimeError(T("FFmpeg không tách được âm thanh (video có thể không có tiếng hoặc file hỏng): %s") % (err[-1][:200] if err else T("không có dữ liệu")))
    arr = np.frombuffer(data[: len(data) // 4 * 4], dtype="<i2").reshape(-1, 2).copy()
    log("FFmpeg (%s) extracted audio from %s: %.1fs in %.2fs (video stream not decoded)" % (ff, path, len(arr) / float(sr), time.perf_counter() - t0))
    return arr


# ----------------------------------------------------------------------------- EQUALIZER (10 bands)
EQ_FREQS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


EQ_LABELS = ("31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")


EQ_RANGE = 12.0  # dB


EQ_PRESETS = {
    "Phẳng": [0] * 10,
    "Bass mạnh": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Treble mạnh": [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    "Giọng hát": [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    "Rock": [4, 3, 2, 0, -1, -1, 1, 3, 4, 4],
    "Pop": [-1, 1, 3, 4, 3, 0, -1, -1, 1, 2],
    "Electronic": [5, 4, 1, 0, -2, 1, 0, 1, 4, 5],
    "Hip-hop": [5, 5, 3, 3, -1, -1, 1, -1, 2, 3],
    "Loudness": [5, 3, 0, 0, -1, 0, -1, 0, 3, 2],
    "Cắt bass (loa nhỏ)": [-9, -7, -4, -1, 0, 0, 0, 0, 0, 0],
}


_EQ_L, _EQ_F = 4097, 32768  # FIR length (linear phase, no phase distortion) / FFT block size


_EQ_CACHE = {}


def _eq_spectrum(gains, sr):
    key = (tuple(round(float(g), 2) for g in gains), sr)
    if _EQ_CACHE.get("key") == key:
        return _EQ_CACHE["H"]
    nfft = 16384
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    db = np.interp(np.log10(np.maximum(f, 1.0)), np.log10(EQ_FREQS), [float(g) for g in gains])  # linear in log-frequency
    db -= 0.5 * max(0.0, max(float(g) for g in gains))  # headroom so boosts clip less
    h = np.fft.irfft(10.0 ** (db / 20.0), nfft)  # zero-phase impulse response
    half = _EQ_L // 2
    h = np.concatenate((h[-half:], h[:half + 1])) * np.hanning(_EQ_L)
    H = np.fft.rfft(h, _EQ_F)
    _EQ_CACHE["key"], _EQ_CACHE["H"] = key, H
    return H


def eq_apply(arr, gains, sr):
    """10-band EQ on int16 stereo (n,2) -> int16 (n,2), same length/alignment. FFT overlap-add FIR, vectorised in blocks."""
    H = _eq_spectrum(gains, sr)
    L, F = _EQ_L, _EQ_F
    B = F - (L - 1)
    n = arr.shape[0]
    nb = max(1, -(-n // B))
    out = np.empty((n, 2), dtype=np.int16)
    for ch in range(2):
        x = np.zeros(nb * B, np.float32)
        x[:n] = arr[:, ch]
        blocks = x.reshape(nb, B)
        acc = np.zeros((nb + 1) * B, np.float32)
        accv = acc.reshape(nb + 1, B)
        for c0 in range(0, nb, 48):
            y = np.fft.irfft(np.fft.rfft(blocks[c0:c0 + 48], F, axis=1) * H, F, axis=1)
            m = y.shape[0]
            accv[c0:c0 + m] += y[:, :B]
            accv[c0 + 1:c0 + m + 1, :L - 1] += y[:, B:]
        d = L // 2
        out[:, ch] = np.clip(np.rint(acc[d:d + n]), -32768, 32767).astype(np.int16)
    return out


def eq_preset_name(gains):
    for k, v in EQ_PRESETS.items():
        if all(abs(float(a) - float(b)) < 0.05 for a, b in zip(gains, v)):
            return k
    return "Custom"


def _mono(arr):
    return (arr[:, 0].astype(np.float32) + arr[:, 1].astype(np.float32)) * (0.5 / 32768.0)


class Player:
    def __init__(s):
        s.no_audio = False
        s.on_add = None  # hook(paths): ghi "mở gần đây"
        s.before_play = None  # hook(track, length): chuẩn bị trước khi phát
        try:
            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
        except Exception:
            log_exc("Audio mixer init failed (no audio output device?)")
            try:  # visualizer, EQ and video export need no speaker: keep the app usable with SDL's silent "dummy" driver
                pygame.mixer.quit()
                os.environ["SDL_AUDIODRIVER"] = "dummy"
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
                s.no_audio = True
                log_warn("Audio mixer: no output device, using the silent 'dummy' driver (nothing is heard; visualizer and video export still work)")
            except Exception:
                log_exc("Audio mixer init failed even with the dummy driver")
                raise
        log("Audio mixer initialised: freq=%s format=%s channels=%s" % pygame.mixer.get_init())
        s.sr = pygame.mixer.get_init()[0]
        s.tracks, s.cur = [], -1
        s.pcm = s.mono = s.snd = s.chan = None
        s.length, s.base, s.t0 = 0.0, 0.0, 0.0
        s.playing, s.repeat, s.vol, s.err = False, 0, SETTINGS["default_volume"] / 100.0, ""
        s.raw = None  # decoded audio before EQ
        s.loading, s.want_play = False, False
        s._load_lock, s._req, s._job, s._loader_on, s._loaded = threading.Lock(), 0, None, False, None
        s._snd0, s._snd0_pcm = None, None  # Sound của cả bài (phát từ 0:00) được giữ lại để lặp/phát lại không phải copy lại PCM
        s.eq_on, s.eq_gains, s.eq_ver = True, [0.0] * 10, 0
        s._eq_lock, s._eq_busy, s._eq_ready = threading.Lock(), False, None

    def eq_state(s):
        """Gains (tuple of 10 dB values) when the EQ is on and not flat, else None."""
        if s.eq_on and any(abs(g) > 0.05 for g in s.eq_gains):
            return tuple(s.eq_gains)
        return None

    def eq_busy(s):
        return s._eq_busy or s._eq_ready is not None

    def set_eq(s, on, gains):
        """Change the EQ; the current track is re-filtered in a worker thread and swapped in by tick()."""
        g = [min(max(float(x), -EQ_RANGE), EQ_RANGE) for x in gains][:10]
        g += [0.0] * (10 - len(g))
        with s._eq_lock:
            s.eq_on, s.eq_gains = bool(on), g
            s.eq_ver += 1
            start = s.raw is not None and not s._eq_busy
            if start:
                s._eq_busy = True
        log("EQ changed: on=%s gains=%s" % (s.eq_on, ",".join("%g" % x for x in g)))
        if start:
            threading.Thread(target=s._eq_run, name="eq-worker", daemon=True).start()

    def _eq_run(s):
        t0 = time.perf_counter()
        while True:
            with s._eq_lock:
                ver, raw, gains = s.eq_ver, s.raw, s.eq_state()
            try:
                if raw is None:
                    raise RuntimeError("no track")
                pcm = eq_apply(raw, gains, s.sr) if gains else raw
                mono = _mono(pcm)
            except Exception:
                with s._eq_lock:
                    s._eq_busy = False
                log_exc("EQ processing failed")
                return
            with s._eq_lock:
                if raw is not s.raw:  # track changed meanwhile: load() already applied the current EQ
                    s._eq_busy = False
                    return
                if ver == s.eq_ver:
                    s._eq_ready = (raw, pcm, mono)
                    s._eq_busy = False
                    log("EQ processed %.1fs of audio in %.2fs (%s)" % (len(raw) / float(s.sr), time.perf_counter() - t0, "filtered" if gains else "bypass"))
                    return

    def _eq_swap(s):
        rd = s._eq_ready
        if rd is None:
            return
        s._eq_ready = None
        raw, pcm, mono = rd
        if raw is not s.raw:
            return
        t, was = s.position(), s.playing
        s.pcm, s.mono = pcm, mono
        if was:
            s._play_from(t)  # continue from the same position with the new sound
        else:
            s._stop_chan()
            s.base = t

    def position(s):
        p = s.base + (time.perf_counter() - s.t0) if s.playing else s.base
        return min(max(p, 0.0), s.length)

    def _stop_chan(s):
        if s.chan:
            s.chan.stop()
        s.chan = s.snd = None

    def _play_from(s, t):
        s._stop_chan()
        t = min(max(t, 0.0), max(s.length - 0.05, 0.0))
        if t <= 0.001 and s._snd0 is not None and s._snd0_pcm is s.pcm:
            s.snd = s._snd0  # lặp bài: phát lại Sound đã có, không tạo mới
        else:
            s.snd = pygame.sndarray.make_sound(np.ascontiguousarray(s.pcm[int(t * s.sr):]))
            if t <= 0.001:
                s._snd0, s._snd0_pcm = s.snd, s.pcm
        s.chan = s.snd.play()
        if s.chan:
            s.chan.set_volume(s.vol)
        s.base, s.t0, s.playing = t, time.perf_counter(), True

    def load(s, i, play=True, wait=False):
        """Chọn bài ngay, giải mã ở luồng phụ; bấm liên tục thì chỉ bài cuối được nạp."""
        if not (0 <= i < len(s.tracks)):
            return False
        s._stop_chan()
        s._snd0 = s._snd0_pcm = None
        s.raw, s.pcm, s.mono, s._eq_ready = None, None, None, None
        s.length, s.base, s.err = 0.0, 0.0, ""
        s.playing, s.cur = False, i
        s.loading, s.want_play = True, play
        with s._load_lock:
            s._req += 1
            s._job = (s._req, s.tracks[i])
            start = not wait and not s._loader_on
            if start:
                s._loader_on = True
        if wait:
            job, s._job = s._job, None
            s._apply(s._decode(*job))
        elif start:
            threading.Thread(target=s._load_run, name="loader", daemon=True).start()
        return True

    def _load_run(s):
        while True:
            with s._load_lock:
                job, s._job = s._job, None
                if job is None:
                    s._loader_on = False
                    return
            s._loaded = s._decode(*job)

    def _decode(s, req, path):
        """Chạy được ở luồng phụ (không đụng tới Tk)."""
        t = time.perf_counter()
        try:
            arr = decode_audio(path, s.sr)
            ver, gains = s.eq_ver, s.eq_state()
            pcm = eq_apply(arr, gains, s.sr) if gains else arr
            data = (arr, pcm, _mono(pcm), ver)
            if s.before_play and req == s._req:
                try:
                    s.before_play(path, len(arr) / s.sr)
                except Exception:
                    log_exc("Could not prepare: %s" % path)
            log("Loaded: %s | %.1fs in %.2fs" % (path, len(arr) / s.sr, time.perf_counter() - t))
        except Exception:  # unreadable file / unsupported format
            data = None
            log_exc("Track load failed: %s" % path)
        return req, path, data

    def _apply(s, result):
        req, path, data = result
        if req != s._req:  # đã chuyển sang bài khác trong lúc nạp
            return
        s.loading = False
        if data is None:
            s.err = T("Lỗi file: %s") % os.path.basename(path)
            if os.path.splitext(path)[1].lower() in VIDEO_EXTS:
                s.err += T(" (không tách được âm thanh)")
            return
        s.raw, s.pcm, s.mono, ver = data
        s.length = len(s.raw) / s.sr
        if ver != s.eq_ver:  # EQ đổi trong lúc nạp
            s.set_eq(s.eq_on, s.eq_gains)
        if s.want_play:
            s._play_from(0.0)

    def add(s, paths, play=True):
        first = len(s.tracks)
        paths = [p for p in paths if p]
        s.tracks += paths
        if s.on_add:
            s.on_add(paths[:12])
        log("Queue: added %d track(s), %d total" % (len(s.tracks) - first, len(s.tracks)))
        if play and SETTINGS["autoplay_on_add"] and len(s.tracks) > first:
            s.load(first)

    def move(s, i, j):
        """Chuyển bài ở vị trí i sang vị trí j, giữ nguyên bài đang phát."""
        n = len(s.tracks)
        if i == j or not (0 <= i < n and 0 <= j < n):
            return False
        s.tracks.insert(j, s.tracks.pop(i))
        if s.cur == i:
            s.cur = j
        elif i < s.cur <= j:
            s.cur -= 1
        elif j <= s.cur < i:
            s.cur += 1
        return True

    def remove(s, i):
        """Xóa 1 bài; nếu là bài đang phát thì chuyển sang bài kế."""
        if not (0 <= i < len(s.tracks)):
            return False
        if len(s.tracks) == 1:
            s.clear()
            return True
        was_cur, was_playing = i == s.cur, s.playing or (s.loading and s.want_play)
        del s.tracks[i]
        if i < s.cur:
            s.cur -= 1
        elif was_cur:
            s.load(min(i, len(s.tracks) - 1), play=was_playing)
        return True

    def clear(s):
        s._stop_chan()
        s._snd0 = s._snd0_pcm = None
        s._req += 1
        s.loading = False
        log("Queue cleared (%d track(s) removed)" % len(s.tracks))
        s.tracks, s.cur, s.pcm, s.mono, s.length, s.base, s.playing = [], -1, None, None, 0.0, 0.0, False
        s.raw, s._eq_ready = None, None

    def toggle(s):
        if s.loading:  # bấm phát/dừng khi đang nạp: đổi ý định
            s.want_play = not s.want_play
            return
        if s.pcm is None:
            if s.tracks:  # nothing loaded yet (e.g. auto-play on add is off): load and play the first/selected track
                s.load(max(s.cur, 0))
            return
        if s.playing:
            s.base = s.position()
            s.playing = False
            if s.chan:
                s.chan.pause()
        elif s.chan is None:
            s._play_from(s.base)
        else:
            s.chan.unpause()
            s.t0, s.playing = time.perf_counter(), True

    def seek(s, t):
        if s.pcm is None:
            return
        t = min(max(t, 0.0), max(s.length - 0.05, 0.0))
        if s.playing:
            s._play_from(t)
        else:
            s._stop_chan()
            s.base = t

    def next(s):
        if s.tracks:
            s.load((s.cur + 1) % len(s.tracks))

    def prev(s):
        if s.tracks:
            if s.position() > 3.0:
                s.seek(0.0)
            else:
                s.load((s.cur - 1) % len(s.tracks))

    def set_volume(s, v):
        s.vol = v
        if s.chan:
            s.chan.set_volume(v)

    def tick(s):
        result, s._loaded = s._loaded, None
        if result:
            s._apply(result)
        s._eq_swap()
        if s.playing and s.pcm is not None and s.position() >= s.length - 0.02:
            if s.repeat == 2 or (s.repeat == 1 and len(s.tracks) == 1):
                s._play_from(0.0)
            elif s.cur + 1 < len(s.tracks):
                s.load(s.cur + 1)
            elif s.repeat == 1:  # hết danh sách -> quay lại bài đầu
                s.load(0)
            else:
                s._stop_chan()
                s.playing, s.base = False, 0.0


# ----------------------------------------------------------------------------- app
# ----------------------------------------------------------------------------- DỰNG VIDEO
def decode_track(path, eq=None):
    """Giải mã 1 bài -> (pcm int16 (n,2), mono float32). Cùng cách với Player.load nên phổ âm thanh y hệt khi nghe."""
    arr = decode_audio(path, pygame.mixer.get_init()[0])
    if eq:  # same EQ as playback, so the exported video sounds like what you hear
        arr = eq_apply(arr, eq, pygame.mixer.get_init()[0])
    mono = _mono(arr)
    return np.ascontiguousarray(arr.astype("<i2")), mono
