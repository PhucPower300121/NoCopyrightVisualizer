from .i18n import T
from .deps import np, pygame
import base64
import hashlib
import io
import json
import os
import re
from .core import app_data_dir, log_exc
from .logo_data import LOGO_B64
from .media import VIDEO_EXTS


_LOW = ["1x1+0.2", "2x1+0.2", "3x1+0.2"]  # "+0.2": thêm 1 hàng thấp ở dưới (chỗ cho phụ đề)


GRIDS = {  # lưới theo tỉ lệ: "CxR" = số cột x số hàng
    "Tự động": ["1x1", "2x2", "3x3"] + _LOW,
    "1:1": ["1x1", "2x2", "3x3"] + _LOW,
    "4:3": ["1x1", "2x2", "3x3"] + _LOW,
    "16:9": ["3x3", "3x2", "2x3", "3x1", "2x2", "2x1"] + _LOW,
    "9:16": ["1x2", "1x3", "1x1+0.2", "1x2+0.2"],
}


LOGO_MODES = ["Logo app", T("Chữ + hộp"), T("Chữ tự do"), T("Logo riêng")]


_FONT = {"path": None, "init": False}


def _sys_fonts():
    """Danh sách font hệ thống (tên pygame: chữ thường, không dấu cách). Lấy một lần rồi nhớ lại."""
    if _FONT.get("list") is None:
        pygame.font.init()
        try:
            _FONT["list"] = sorted(pygame.font.get_fonts())
        except Exception:
            _FONT["list"] = []
    return _FONT["list"]


def _font(size, name="", path="", bold=True, italic=False, underline=False):
    pygame.font.init()
    fp = None
    if path and os.path.isfile(path):
        fp = path
    elif name:
        try:
            fp = pygame.font.match_font(name)
        except Exception:
            fp = None
    if fp is None:  # mặc định: Arial Black -> Arial -> ... -> font của pygame
        if not _FONT["init"]:
            _FONT["init"] = True
            try:
                _FONT["path"] = pygame.font.match_font("arialblack,arial,segoeui,dejavusansbold,dejavusans")
            except Exception:
                _FONT["path"] = None
        fp = _FONT["path"]
    try:
        f = pygame.font.Font(fp, size)  # None -> font mặc định của pygame
    except Exception:
        f = pygame.font.Font(None, size)
    f.set_bold(bool(bold))
    f.set_italic(bool(italic))
    f.set_underline(bool(underline))
    return f


def _rgba(surf):
    raw = pygame.image.tobytes(surf, "RGBA") if hasattr(pygame.image, "tobytes") else pygame.image.tostring(surf, "RGBA")
    return np.frombuffer(raw, np.uint8).reshape(surf.get_height(), surf.get_width(), 4)


def _text_alpha(text, size=320, **fk):
    """Chữ trắng -> mảng alpha uint8, cắt sát nét chữ. fk: name/path/bold/italic của font."""
    surf = _font(size, **fk).render(text if text.strip() else " ", True, (255, 255, 255))
    a = _rgba(surf)[..., 3]
    ys, xs = np.nonzero(a > 6)
    if len(ys) == 0:
        return np.zeros((8, 8), np.uint8)
    return np.ascontiguousarray(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1])


def _pad_mask(m, frac=0.09):
    n = int(max(m.shape) * frac) + 2
    return np.pad(m, n)


def _app_logo():
    """Logo gốc (512x512, giữ nguyên độ phân giải) -> mảng xám uint8."""
    surf = pygame.image.load(io.BytesIO(base64.b64decode(LOGO_B64)), "logo.png")
    return _rgba(_to24(surf))[..., :3].mean(2).astype(np.uint8)


def _cubic_taps(n_out, k, n_in):
    """Chỉ số + trọng số bicubic (Catmull-Rom) để phóng n_in -> n_out = n_in*k mẫu."""
    x = (np.arange(n_out) + 0.5) / k - 0.5
    i0 = np.floor(x).astype(int)
    f = x - i0
    idx = np.clip(np.stack([i0 - 1, i0, i0 + 1, i0 + 2], 1), 0, n_in - 1)
    d = np.abs(np.stack([1 + f, f, 1 - f, 2 - f], 1))
    a = -0.5
    w = np.where(d <= 1, (a + 2) * d ** 3 - (a + 3) * d ** 2 + 1, np.where(d < 2, a * d ** 3 - 5 * a * d ** 2 + 8 * a * d - 4 * a, 0.0))
    return idx, w.astype(np.float32)


def _upscale_cubic(m, k):
    """Phóng mask k lần bằng bicubic (mượt hơn bilinear, ít bậc thang). Shader sẽ làm sắc lại viền theo độ phóng thực tế."""
    h, w = m.shape
    x = m.astype(np.float32)
    ix, wx = _cubic_taps(w * k, k, w)
    iy, wy = _cubic_taps(h * k, k, h)
    tmp = sum(x[:, ix[:, j]] * wx[:, j] for j in range(4))
    out = sum(tmp[iy[:, j], :] * wy[:, j][:, None] for j in range(4))
    return np.clip(out, 0, 255).astype(np.uint8)


def _to24(surf):
    t = pygame.Surface(surf.get_size(), 0, 24)
    t.blit(surf, (0, 0))
    return t


def build_mask(it):
    """Tạo mask (uint8, trắng = đặc) cho 1 logo theo chế độ của nó."""
    try:
        mode = it["mode"]
        it["up"] = 1
        if mode == 1:
            m = _app_logo()
            ys, xs = np.nonzero(m > 8)
            if len(ys):  # cắt sát nội dung rồi phóng bicubic lên ~2048px: viền được nội suy mượt, shader làm sắc lại
                m = m[max(ys.min() - 3, 0):ys.max() + 4, max(xs.min() - 3, 0):xs.max() + 4]
            up = int(np.clip(2048 // max(m.shape), 1, 8))
            m = _upscale_cubic(m, up)
            it["up"] = up  # mask đã phóng `up` lần so với ảnh gốc (shader cần biết độ phân giải gốc để quyết định làm sắc viền)
        elif mode == 2:  # chữ lớn ở trên + hộp trắng có chữ (chữ khoét trong suốt) ở dưới
            big = _text_alpha(it["t1"], 320)
            h1, w1 = big.shape
            s2 = int(320 * 0.30)
            a2 = _text_alpha(it["t2"], s2)
            if a2.shape[1] > 0.9 * w1:
                a2 = _text_alpha(it["t2"], max(8, int(s2 * 0.9 * w1 / a2.shape[1])))
            h2, w2 = a2.shape
            pv, ph = int(0.35 * h2), int(0.10 * w2) + 6
            bw, bh = max(w1, w2 + 2 * ph), h2 + 2 * pv
            gap = int(0.08 * h1)
            m = np.zeros((h1 + gap + bh, bw), np.uint8)
            m[:h1, (bw - w1) // 2:(bw - w1) // 2 + w1] = big
            m[h1 + gap:, :] = 255
            y2, x2 = h1 + gap + pv, (bw - w2) // 2
            m[y2:y2 + h2, x2:x2 + w2] = 255 - a2
        elif mode == 3:
            m = _text_alpha(it["t3"], 320, name=it["font"], path=it["fpath"], bold=it["bold"], italic=it["italic"],
                            underline=it["underline"])
        else:  # logo riêng: đơn sắc, trắng = đặc, đen = trong suốt
            src = pygame.image.load(it["file"])
            if max(src.get_size()) > 1024:
                k = 1024.0 / max(src.get_size())
                src = pygame.transform.smoothscale(_to24(src), (max(1, int(src.get_width() * k)), max(1, int(src.get_height() * k))))
            c = _rgba(src).astype(np.float32)
            lum = c[..., :3].mean(2)
            if it.get("inv"):
                lum = 255.0 - lum
            m = np.clip(lum * (c[..., 3] / 255.0), 0, 255).astype(np.uint8)
        it["err"] = ""
        ys, xs = np.nonzero(m > 8)  # cắt sát phần nội dung (bỏ viền đen thừa) rồi thêm lề cho bóng đổ
        if len(ys):
            m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        return _pad_mask(m)
    except Exception:
        it["err"] = T("Không tạo được logo")
        log_exc("Logo mask build failed (mode=%s, file=%s)" % (it.get("mode"), it.get("file")))
        return np.zeros((16, 16), np.uint8)


def _cfg_dir():
    return app_data_dir()


def _write_asset(b64, name):
    """Giải mã base64 (ảnh nhúng trong .ncvp) ra file cache, trả về đường dẫn (None nếu lỗi)."""
    try:
        raw = base64.b64decode(b64)
        d = os.path.join(_cfg_dir(), "assets")
        os.makedirs(d, exist_ok=True)
        base = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(name or "")).strip(" .")
        ext = os.path.splitext(base)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp") + VIDEO_EXTS:
            base = (os.path.splitext(base)[0] or "image") + ".png"
        # keep the original file name (shown in the UI); a per-content hash folder avoids clashes between different files with the same name
        d = os.path.join(d, hashlib.sha1(raw).hexdigest()[:12])
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, base)
        if not os.path.isfile(path):
            with open(path, "wb") as f:
                f.write(raw)
        return path
    except Exception:
        return None


def _file_b64(path):
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return ""


def load_recent():
    try:
        with open(os.path.join(_cfg_dir(), "recent.json"), "r", encoding="utf-8") as f:
            d = json.load(f)
        return [x for x in d if isinstance(x, dict) and x.get("path")][:8]
    except Exception:
        return []


def save_recent(lst):
    try:
        with open(os.path.join(_cfg_dir(), "recent.json"), "w", encoding="utf-8") as f:
            json.dump(lst[:8], f, ensure_ascii=False)
    except OSError:
        pass


def push_recent(path, name):
    path = os.path.abspath(path)
    lst = [x for x in load_recent() if os.path.abspath(x["path"]) != path]
    save_recent([{"path": path, "name": name}] + lst)


LOGO_KEYS = ("mode", "t1", "t2", "t3", "file", "inv", "font", "fpath", "bold", "italic", "underline",
             "scale", "align", "shadow", "shstyle", "outline", "auto")


def _coerce_logo(k, v):
    if k in ("t1", "t2", "t3", "file", "font", "fpath"):
        return str(v)
    if k in ("inv", "bold", "italic", "underline", "shadow", "outline", "auto"):
        return bool(v)
    if k == "scale":
        return min(max(float(v), 0.3), 1.0)
    if k == "mode":
        return min(max(int(v), 1), 4)
    if k == "align":
        return min(max(int(v), 0), 2)
    if k == "shstyle":
        return 2 if int(v) == 2 else 1
    return v
