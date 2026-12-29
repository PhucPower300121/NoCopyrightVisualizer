"""Lời nhạc: nguồn theo từng bài, đọc .lrc/.srt/.vtt/lời nhúng, vẽ thành ảnh RGBA."""
import json
import os
import re
import subprocess
import threading
from . import sync
from .assets import _rgba
from .core import _NOWIN, app_data_dir, log_exc
from .deps import np, pygame
from .media import find_ffmpeg

EXTS = (".lrc", ".srt", ".vtt")
SUB_GAP = 0.07  # giây
_cfg, _cache, _fonts = None, {}, {}
_feat, _placed, _final, _busy = {}, {}, {}, set()
_shown, _locks, _queue, _worker = {}, {}, [], None


def _cfg_get():
    global _cfg
    if _cfg is None:
        try:
            with open(os.path.join(app_data_dir(), "lyrics.json"), encoding="utf-8") as f:
                _cfg = json.load(f)
        except (OSError, ValueError):
            _cfg = {}
    return _cfg


def get_source(track):
    """'auto' | 'folder' | 'embed' | 'off' | đường dẫn file"""
    return _cfg_get().get(os.path.abspath(track), "auto")


def set_source(track, src):
    _save(os.path.abspath(track), src)
    _cache.pop(track, None)
    _placed.pop(track, None)


def get_offset(track):
    """Độ trễ của bài (giây); dương = lời hiện muộn hơn."""
    return _cfg_get().get("off:" + os.path.abspath(track), 0.0)


def set_offset(track, sec):
    _save("off:" + os.path.abspath(track), round(sec, 2))


def get_resync(track):
    return _cfg_get().get("sync:" + os.path.abspath(track), False)


def set_resync(track, on):
    _save("sync:" + os.path.abspath(track), bool(on))
    _placed.pop(track, None)


def _save(key, value):
    c = _cfg_get()
    c[key] = value
    _final.clear()
    try:
        with open(os.path.join(app_data_dir(), "lyrics.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    except OSError:
        log_exc("Could not save lyrics settings")


def _sec(h, m, s):
    return int(h or 0) * 3600 + int(m) * 60 + float(s.replace(",", "."))


def parse(text):
    """-> [(bắt đầu, kết thúc, lời)]; lời không có mốc thời gian -> [(None, None, lời)]"""
    text = text.replace("\ufeff", "").replace("\r", "")
    cue = re.compile(r"(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)\s*-->\s*(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)")
    if cue.search(text):  # srt / vtt
        out = []
        for block in re.split(r"\n\s*\n", text):
            L = block.split("\n")
            for i, ln in enumerate(L):
                m = cue.search(ln)
                if m:
                    g = m.groups()
                    t = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", " ".join(L[i + 1:])).strip()
                    if t:
                        out.append((_sec(*g[:3]), _sec(*g[3:]), t))
                    break
        return sorted(out)
    off = re.search(r"\[offset:\s*([+-]?\d+)\]", text, re.I)
    off = int(off.group(1)) / 1000.0 if off else 0.0
    timed, plain = [], []
    for ln in text.split("\n"):
        ts = re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", ln)
        t = re.sub(r"\[[^\]]*\]|<\d+:[\d.]+>", "", ln).strip()
        for m, s in ts:
            timed.append((max(int(m) * 60 + float(s.replace(":", ".")) - off, 0.0), t))
        if not ts and t:
            plain.append(t)
    if not timed:
        out, gap = [], False  # lời không mốc: phần tử thứ 2 = "mở đầu đoạn mới"
        for ln in text.split("\n"):
            t = re.sub(r"\[[^\]]*\]|<\d+:[\d.]+>", "", ln).strip()
            if t:
                out.append((None, gap, t))
            gap = not t
        return out
    timed.sort(key=lambda x: x[0])
    ends = [x[0] for x in timed[1:]] + [1e9]
    return [(a, e, t) for (a, t), e in zip(timed, ends) if t]


def _read(path):
    with open(path, "rb") as f:
        b = f.read()
    for enc in ("utf-16",) if b[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1258"):
        try:
            return b.decode(enc)
        except UnicodeError:
            pass
    return b.decode("latin-1")


def _folder(track):
    stem = os.path.splitext(track)[0]
    for p in [stem + e for e in EXTS] + [track + e for e in EXTS]:
        if os.path.isfile(p):
            return parse(_read(p))
    return []


def _embedded(track):
    ff = find_ffmpeg()
    if not ff:
        return []

    def run(*a):
        r = subprocess.run([ff, "-v", "error", "-i", track, *a, "-"], capture_output=True, timeout=20, creationflags=_NOWIN)
        return r.stdout.decode("utf-8", "ignore") if r.returncode == 0 else ""
    sub = parse(run("-map", "0:s:0", "-f", "srt"))  # phụ đề trong video
    if sub:
        return sub
    val, on = [], False
    for ln in run("-f", "ffmetadata").split("\n"):
        if on:
            val.append(ln)
        elif re.match(r"(?i)(unsynced)?lyrics[^=]*=", ln):
            on, val = True, [ln.split("=", 1)[1]]
        if on:
            if not val[-1].endswith("\\"):  # ffmetadata: '\' cuối dòng = còn tiếp
                break
            val[-1] = val[-1][:-1]
    return parse(re.sub(r"\\(.)", r"\1", "\n".join(val)))


def _raw(track):
    if track not in _cache:
        src, L = get_source(track), []
        try:
            if src in ("auto", "folder"):
                L = _folder(track)
            if src == "embed" or (src == "auto" and not L):
                L = _embedded(track)
            if src not in ("auto", "folder", "embed", "off") and os.path.isfile(src):
                L = parse(_read(src))
        except Exception:
            log_exc("Could not read lyrics for %s" % track)
        _cache[track] = tuple(L)
    return _cache[track]


def _needs(track, L):
    if not L:
        return False
    if track not in _feat:
        return True
    return (L[0][0] is None or get_resync(track)) and track not in _placed and _feat[track][0] is not None


def _analyze(track, L):
    """Phân tích giọng hát (vài giây); lời không mốc hoặc bật đồng bộ lại thì xếp mốc luôn."""
    with _locks.setdefault(track, threading.Lock()):
        try:
            if _needs(track, L):
                if track not in _feat:
                    _feat[track] = sync.features(track)
                v, on = _feat[track]
                if v is not None and (L[0][0] is None or get_resync(track)):
                    breaks = {i for i, x in enumerate(L) if i and (x[1] is True or (x[0] is not None and L[i - 1][1] < x[0] - .05))}
                    T = [max(0.0, float(t) - .4) for t in sync.fit_lines(v, on, [x[2] for x in L], breaks)]
                    if _cache.get(track) is L:
                        _placed[track] = T
                _final.pop(track, None)
        except Exception:
            _feat[track] = (None, None)
            log_exc("Lyrics analysis failed for %s" % track)
        finally:
            _busy.discard(track)


def ready(track):
    return not _needs(track, _raw(track))


def prepare(track):
    """Phân tích xong rồi mới trả về (gọi trước khi phát)."""
    _analyze(track, _raw(track))


def _run_queue():
    while _queue:
        try:
            prepare(_queue.pop(0))
        except IndexError:
            break


def prefetch(tracks):
    """Phân tích ngầm các bài trong danh sách, theo thứ tự ưu tiên."""
    global _worker
    _queue[:] = tracks
    if _queue and (_worker is None or not _worker.is_alive()):
        _worker = threading.Thread(target=_run_queue, daemon=True)
        _worker.start()


def get_lines(track, length, wait=False):
    """Dòng lời đã đồng bộ + nốt nhạc. wait=True (dựng video): chờ phân tích xong."""
    L = _raw(track) if track and length else ()
    if not L:
        return ()
    if _needs(track, L):
        if wait:
            _analyze(track, L)
        else:
            if track not in _busy:
                _busy.add(track)
                threading.Thread(target=_analyze, args=(track, L), daemon=True).start()
            return _shown.get(track, ())  # giữ lời cũ tới khi xong, tránh chớp
    key = round(length)
    if track not in _final or _final[track][0] != key:
        T = _placed.get(track) if (L[0][0] is None or get_resync(track)) else None
        if T is None and L[0][0] is None:  # đang phân tích: tạm chia đều
            T = [i * length / len(L) for i in range(len(L))]
        if T is not None:
            L = tuple((a, b, x[2]) for a, b, x in zip(T, T[1:] + [1e9], L))
        off = get_offset(track)
        L = [(max(a + off, 0.0), e + off, t) for a, e, t in L]
        _final[track] = key, sync.with_notes(L, _feat.get(track, (None,))[0], length)
    _shown[track] = _final[track][1]
    return _shown[track]


def state(lines, pos, mode):
    """-> (chỉ số dòng, vị trí cuộn mượt); chỉ số -1 = chưa/không có dòng"""
    i = -1
    for k, x in enumerate(lines):
        if x[0] > pos:
            break
        i = k
    if mode == "sub":
        if i < 0 or pos >= lines[i][1]:
            return -1, 0.0
        start, end = lines[i][0], lines[i][1]
        # hai câu y hệt nối liền: chớp tắt thật nhanh để thấy đã sang câu mới
        same = i and lines[i][2] == lines[i - 1][2] != sync.NOTE
        if same and start - lines[i - 1][1] < SUB_GAP and pos - start < min(SUB_GAP, (end - start) * .25):
            return -1, 0.0
        return i, 0.0
    a = min(max((pos - lines[i][0]) / 0.35, 0.0), 1.0) if i >= 0 else 1.0
    return i, max(i - 1 + a * a * (3 - 2 * a), 0.0)


def _font(size, text):
    cjk = any(ord(c) > 0x2E7F for c in text)
    key = (size, cjk)
    if key not in _fonts:
        pygame.font.init()
        names = "notosanscjk,notosanscjkjp,yugothic,meiryo,msgothic,malgungothic" if cjk else "segoeui,notosans,arial,dejavusans"
        path = pygame.font.match_font(names, bold=True)
        _fonts[key] = font = pygame.font.Font(path, size)
        if not any(x in os.path.basename(path or "").lower() for x in ("bold", "bd.")):
            font.set_bold(True)
    return _fonts[key]


def _wrap(text, font, width):
    rows, cur = [], ""
    for tok in re.findall(r"[\u2e80-\u9fff\uff00-\uffef]|[^\s\u2e80-\u9fff\uff00-\uffef]+|\s+", text):
        if cur.strip() and font.size(cur + tok)[0] > width:
            rows.append(cur.strip())
            cur = ""
        cur += tok
    return rows + [cur.strip()]


def _note(px, color):
    """Biểu tượng hai nốt nhạc (vẽ tay để không phụ thuộc font)."""
    s = pygame.Surface((int(px * 1.3), int(px * 1.25)), pygame.SRCALPHA)
    u, th = px / 20.0, max(2, px // 10)
    for x, y in ((3, 19), (16, 16)):
        pygame.draw.ellipse(s, color, (x * u, y * u, 8 * u, 6 * u))
        pygame.draw.line(s, color, ((x + 7) * u, (y + 3) * u), ((x + 7) * u, (y - 14) * u), th)
    pygame.draw.line(s, color, (10 * u, 6 * u), (23 * u, 3 * u), th * 2)
    return s


def render(lines, idx, scroll, w, h, mode, size, align, color, light, note=True):
    """Ảnh RGBA (h, w, 4). light=True: nền sáng -> chữ chưa tới màu đen."""
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    if not lines:
        return _rgba(surf)
    px = max(10, int(min(w / 16.0, h / (3.2 if mode == "sub" else 9.0)) * size))
    base = (20, 20, 20) if light else (255, 255, 255)
    hi = tuple(int(c * 255) for c in color)
    if sum(hi) < 150 and not light:  # màu cầu quá tối: nâng sáng để còn đọc được
        hi = tuple((c + 255) // 2 for c in hi)

    def block(k, col):
        if lines[k][2] == sync.NOTE:
            return [_note(px, col)] if mode != "sub" or note else []
        f = _font(px, lines[k][2])
        rows = []
        for r in _wrap(lines[k][2], f, w - 16):
            s = f.render(r, True, col)
            if any(ord(c) > 0x2E7F for c in r):  # CJK: tô dày nét cho dễ đọc như chữ Latin
                d = max(1, round(px / 30.0))
                b = pygame.Surface((s.get_width() + d, s.get_height() + d), pygame.SRCALPHA)
                for dx, dy in ((0, 0), (d, 0), (0, d), (d, d)):
                    b.blit(s, (dx, dy))
                s = b
            rows.append(s)
        return rows

    def put(rows, y, alpha):
        for s in rows:
            s.set_alpha(alpha)
            surf.blit(s, (8 + (w - 16 - s.get_width()) * align // 2, int(y)))
            y += s.get_height()

    if mode == "sub":
        if idx >= 0:
            rows = block(idx, base)
            put(rows, h - sum(s.get_height() for s in rows) - 6, 255)
        return _rgba(surf)
    blocks, tops, y = {}, {}, 0
    a, n = int(scroll), len(lines)
    for k in range(max(a - 12, 0), min(a + 14, n)):
        blocks[k] = block(k, hi if k == idx else base)
        tops[k] = y
        y += sum(s.get_height() for s in blocks[k]) + px // 2
    mid = lambda k: tops[k] + sum(s.get_height() for s in blocks[k]) / 2.0
    c = mid(a) + (mid(min(a + 1, n - 1)) - mid(a)) * (scroll - a)
    for k, rows in blocks.items():
        put(rows, tops[k] - c + h * 0.45, 140 if k < idx else 255)
    out = _rgba(surf).copy()
    fade = max(1, h // 7)  # mờ dần ở mép trên/dưới
    ramp = np.linspace(0, 1, fade)[:, None]
    out[:fade, :, 3] = (out[:fade, :, 3] * ramp).astype(np.uint8)
    out[-fade:, :, 3] = (out[-fade:, :, 3] * ramp[::-1]).astype(np.uint8)
    return out
