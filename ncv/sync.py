"""Đồng bộ lời theo giọng hát (thuật toán lấy từ Kotodama)."""
import re
import subprocess
from .core import _NOWIN
from .deps import np
from .media import find_ffmpeg

# ---------- thuật toán đồng bộ ----------
VSR, HOP, NFFT = 16000, 320, 1024
FPS = VSR / HOP


def smooth(v, k):
    return np.convolve(v, np.ones(k) / k, "same")


def norm(v):
    a, b = np.percentile(v, [5, 95])
    return np.clip((v - a) / (b - a + 1e-9), 0, 1)


def median(x, k, axis):
    pad = [(k // 2, k // 2) if i == axis else (0, 0) for i in range(2)]
    view = np.lib.stride_tricks.sliding_window_view(np.pad(x, pad, "reflect"), k, axis=axis)
    return np.concatenate([np.median(view[i:i + 1000], axis=-1) for i in range(0, len(view), 1000)])


MAX_SEC = 900


def features(path):
    """(độ có giọng, điểm bật âm) mỗi 20 ms: kênh giữa trừ hai bên, giữ phần hài âm."""
    raw = subprocess.run([find_ffmpeg() or "ffmpeg", "-v", "error", "-t", str(MAX_SEC + 1), "-i", path, "-vn", "-f", "s16le", "-ac", "2", "-ar", str(VSR), "-"],
                         capture_output=True, check=True, creationflags=_NOWIN).stdout
    d = np.frombuffer(raw, np.int16).reshape(-1, 2).astype(np.float32) / 32768

    if len(d) > VSR * MAX_SEC:  # file rất dài (mix hàng giờ): phân tích sẽ ngốn vài GB RAM
        return None, None

    def spec(x):
        frames = np.lib.stride_tricks.sliding_window_view(x, NFFT)[::HOP]
        win = np.hanning(NFFT).astype(np.float32)
        lo, hi = int(250 * NFFT / VSR), int(3500 * NFFT / VSR)
        parts = [np.fft.rfft(frames[i:i + 2000] * win)[:, lo:hi].astype(np.complex64) for i in range(0, len(frames), 2000)]
        return np.concatenate(parts), np.concatenate(
            [np.abs(np.fft.rfft(frames[i:i + 2000] * win)).sum(1) for i in range(0, len(frames), 2000)])

    (left, sl), (right, sr) = spec(d[:, 0]), spec(d[:, 1])
    c = np.maximum(np.abs(left + right) / 2 - np.abs(left - right) / 2, 0)
    h, p = median(c, 9, 0), median(c, 17, 1)
    voice = c * h ** 2 / (h ** 2 + p ** 2 + 1e-9)
    level = voice.sum(1)
    lg = np.log1p(voice * 5)
    step = np.diff(lg, axis=0, prepend=lg[:1])
    v = (norm(smooth(level, 15)) * .45 + norm(smooth(level / ((sl + sr) / 2 + 1e-9), 25)) * .3
         + norm(smooth(np.abs(step).sum(1), 50)) * .25)
    return norm(v), norm(smooth(np.maximum(step, 0).sum(1), 3))


def syllables(t):
    if re.search("[\u3040-\u30ff\u3400-\u9fff]", t):
        return max(1, sum(1 if "\u3040" <= c <= "\u30ff" else 1.8 if "\u3400" <= c <= "\u9fff" else .4
                          for c in t if c.isalnum()))
    return max(1, len(re.findall(r"[aeiouyàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]+", t.lower())))


def fit_lines(v, on, texts, breaks):
    """Quy hoạch động: xếp các câu theo đúng thứ tự vào những đoạn có giọng."""
    step = 5
    G = FPS / step
    n, T = len(texts), len(v) // step
    if not n or T < n * 4:
        return [k * T / G / max(n, 1) for k in range(n)]
    vv = v[:T * step].reshape(-1, step).mean(1)
    o = on[:T * step].reshape(-1, step).max(1)
    g = vv - np.percentile(vv, 50)
    C = np.concatenate(([0], np.cumsum(g)))
    rise = np.array([vv[t:t + 8].mean() - vv[max(0, t - 8):t].mean() if t else 0 for t in range(T)])
    start = o * .6 + np.maximum(rise, 0) * 4
    syl = np.array([syllables(x) for x in texts], float)
    rate = np.clip((vv > .45).sum() / G / syl.sum(), .18, .6)
    D, B = np.full((n + 1, T + 1), -1e18), np.zeros((n + 1, T + 1), np.int64)
    loud = np.maximum(g, 0)
    idle, even = (.6, 6) if breaks - {0} else (.04, 4)  # có chia đoạn thì ép khít trong đoạn
    D[0] = -np.concatenate(([0], np.cumsum(loud))) * .35
    for i in range(n):
        exp = syl[i] * rate * G
        lo, hi = max(4, int(exp * .55)), int(exp * 1.9) + int(G)
        pen = np.concatenate(([0], np.cumsum(loud * (.15 if i in breaks else .35) + (0 if i in breaks else idle))))
        val = D[i] + pen
        running = np.maximum.accumulate(val)
        arg = np.maximum.accumulate(np.where(val >= running, np.arange(T + 1), 0))
        best = running - pen
        for d in range(lo, min(hi, T) + 1):
            st = np.arange(0, T - d + 1)
            sc = best[st] + C[st + d] - C[st] + start[st] * 2.5 - np.log(d / exp) ** 2 * even
            e = st + d
            up = sc > D[i + 1, e]
            D[i + 1, e[up]] = sc[up]
            B[i + 1, e[up]] = st[up] * 1000000 + arg[st[up]]
    tail = np.concatenate((np.cumsum(loud[::-1])[::-1], [0])) * .35
    t, out = int(np.argmax(D[n] - tail)), []
    for i in range(n, 0, -1):
        st, t = divmod(int(B[i, t]), 1000000)
        out.append(st / G)
    return out[::-1]


NOTE, MIN_GAP = "\u266a", 6.0  # nốt nhạc: chỉ chèn khi đoạn không lời dài hơn MIN_GAP giây


def voice_end(v, a, b):
    """Mốc đầu tiên trong [a, b] mà giọng hát tắt ít nhất 1.5s; None nếu không thấy."""
    i, j, k = int(max(a, 0) * FPS), int(b * FPS), int(1.5 * FPS)
    seg = v[i:j]
    if len(seg) < k:
        return None
    low = np.flatnonzero(smooth(seg, 25)[:len(seg)] < .3)
    for run in np.split(low, np.flatnonzero(np.diff(low) > 1) + 1):
        if len(run) >= k:
            return (i + run[0]) / FPS
    return None


def with_notes(lines, v, length):
    """Chèn nốt nhạc vào đoạn dạo đầu/giữa/cuối; dòng trống ngắn thì bỏ qua."""
    out = []
    if lines and lines[0][0] >= MIN_GAP:
        out.append((0.0, lines[0][0], NOTE))
    for i, (a, e, t) in enumerate(lines):
        last = i + 1 == len(lines)
        nxt = max(length, a) if last else lines[i + 1][0]
        explicit = e < nxt - .05  # có dòng trống (lrc) hoặc mốc kết thúc (srt/vtt)
        est = 1.2 + syllables(t) * .55
        heard = voice_end(v, a + est * .7, nxt) if v is not None else None
        if explicit:
            stop = max(e, heard or e)
        else:
            stop = heard if heard is not None else a + est * 1.8
        if nxt - stop >= MIN_GAP:
            out += [(a, stop, t), (stop, nxt, NOTE)]
        else:
            out.append((a, e if explicit else nxt, t))
    return tuple(out)
