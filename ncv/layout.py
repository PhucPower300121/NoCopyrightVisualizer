from .i18n import T
import os
from .assets import LOGO_KEYS, _coerce_logo, _file_b64, _write_asset, build_mask
from .core import log


def parse_grid(name):
    """"2x1+0.5" -> (2, (1.0, 0.5)): số cột, chiều cao tương đối của từng hàng."""
    base, _, extra = name.partition("+")
    c, r = (int(x) for x in base.split("x"))
    return c, (1.0,) * r + ((float(extra),) if extra else ())


def grid_name(cols, rw):
    full = sum(1 for x in rw if x == 1.0)
    return "%dx%d" % (cols, full) + "".join("+%g" % x for x in rw if x != 1.0)


def row_edges(rw):
    """Mép các hàng từ trên xuống, theo tỉ lệ 0..1."""
    out, t = [0.0], float(sum(rw))
    for x in rw:
        out.append(out[-1] + x / t)
    return out


class LayoutSnap:
    """Ảnh chụp bất biến của bố cục, truyền sang luồng render (so sánh theo danh tính nên Params nhận ra thay đổi)."""
    __slots__ = ("cols", "rows", "cells", "rw")

    def __init__(s, cols, rows, cells, rw=None):
        s.cols, s.rows, s.cells = cols, rows, tuple(cells)
        s.rw = tuple(rw or (1.0,) * rows)


class LayoutModel:
    """Bố cục đang chỉnh (luồng chính): lưới + các mục (visualizer, logo) nằm trong ô."""

    def __init__(s, app):
        s.app, s.cols, s.rows, s.nid, s.sel = app, 1, 1, 1, None
        s.rw = (1.0,)
        s.cells = {(0, 0): {"type": "viz"}}
        s.push()

    def viz_cell(s):
        for k, v in s.cells.items():
            if v["type"] == "viz":
                return k
        return None

    def occupant(s, cell, skip=None):
        """Khóa của mục đang phủ lên ô (mục lời nhạc có thể chiếm nhiều ô)."""
        for (c, r), it in s.cells.items():
            if (c, r) != skip and c <= cell[0] < c + it.get("w", 1) and r <= cell[1] < r + it.get("h", 1):
                return (c, r)
        return None

    def fits(s, key, w, h, skip=None):
        c, r = key
        return c + w <= s.cols and r + h <= s.rows and all(
            s.occupant((c + i, r + j), skip) is None for i in range(w) for j in range(h))

    def resize(s, key, w, h):
        it = s.cells.get(key)
        w, h = max(w, 1), max(h, 1)
        if it and it["type"] == "lyrics" and (w, h) != (it["w"], it["h"]) and s.fits(key, w, h, key):
            it["w"], it["h"] = w, h
            s.push()

    def _normalize(s):
        """Thu mục lời nhạc bị tràn/đè và bảo đảm luôn có visualizer."""
        for k, it in s.cells.items():
            if it["type"] == "lyrics" and not s.fits(k, it["w"], it["h"], k):
                it["w"] = it["h"] = 1
        if s.viz_cell() is None:
            allc = [(c, r) for r in range(s.rows) for c in range(s.cols)]
            free = [x for x in allc if s.occupant(x) is None]
            if not free:
                for it in s.cells.values():
                    if it["type"] == "lyrics":
                        it["w"] = it["h"] = 1
                free = [x for x in allc if s.occupant(x) is None]
            s.cells[free[0] if free else (0, 0)] = {"type": "viz"}

    def set_grid(s, cols, rw):
        rows = len(rw)
        log("Layout grid set to %s (aspect=%s)" % (grid_name(cols, rw), s.app.P["aspect"]))
        old, s.cols, s.rows, s.rw = s.cells, cols, rows, tuple(rw)
        s.cells = {(c, r): it for (c, r), it in old.items() if c < cols and r < rows}
        s._normalize()
        if s.sel not in s.cells:
            s.sel = None
        s.push()

    def new_logo(s):
        it = {"type": "logo", "id": s.nid, "mode": 1, "t1": "NCV", "t2": "NoCopyrightVisualizer", "t3": T("Văn bản"),
              "file": "", "inv": False, "font": "", "fpath": "", "bold": True, "italic": False, "underline": False, "up": 1, "scale": 0.7, "align": 1, "shadow": True, "shstyle": 1, "outline": False, "auto": True, "mask": None, "mver": 0, "err": ""}
        s.nid += 1
        s.rebuild(it)
        return it

    def rebuild(s, it):
        it["mask"] = build_mask(it)
        it["mver"] += 1

    def new_lyrics(s):
        return {"type": "lyrics", "w": 1, "h": 1, "mode": "scroll", "scale": 1.0, "align": 1,
                "shadow": True, "shstyle": 1, "outline": False, "auto": True, "note": True}

    def drop_new(s, kind, cell):
        if kind == "viz":
            s.move(s.viz_cell(), cell)
            return
        k = s.occupant(cell)
        cur = s.cells.get(k)
        if kind == "lyrics":
            if cur is not None or any(x["type"] == "lyrics" for x in s.cells.values()):
                return  # chỉ 1 mục lời, đặt vào ô trống
            s.cells[cell], k = s.new_lyrics(), cell
        elif cur is not None and cur["type"] == "viz":
            cur["logo"] = s.new_logo()  # gộp logo vào quả cầu
        elif cur is not None and cur["type"] == "lyrics":
            return
        else:
            s.cells[cell], k = s.new_logo(), cell
        log("%s added at cell %s" % (kind, cell))
        s.sel = k
        s.push()

    def move(s, src, dst):
        if src is None or src == dst or src not in s.cells:
            return
        a, k = s.cells[src], s.occupant(dst, src)
        b = s.cells.get(k)
        if a["type"] == "logo" and b is not None and b["type"] == "viz":
            b["logo"] = s.cells.pop(src)
            dst = k
        elif a["type"] == "lyrics":
            if not s.fits(dst, a["w"], a["h"], src):
                return
            s.cells[dst] = s.cells.pop(src)
        elif b is not None and b["type"] == "lyrics":
            return
        else:
            s.cells.pop(src)
            if b is not None:
                s.cells[src] = b
            s.cells[dst] = a
        s.sel = dst
        s.push()

    def remove(s, cell):
        it = s.cells.get(cell)
        if it is not None and it["type"] != "viz":
            del s.cells[cell]
            log("%s removed from cell %s" % (it["type"], cell))
            s.sel = None
            s.push()

    def _dump_logo(s, it, embed):
        d = {k: it[k] for k in LOGO_KEYS}
        d["type"] = "logo"
        if embed and it["mode"] == 4 and it["file"] and os.path.isfile(it["file"]):
            d["fileData"] = _file_b64(it["file"])  # nhúng ảnh logo riêng để mang sang máy khác
        return d

    def _load_logo(s, x):
        it = s.new_logo()
        for k in LOGO_KEYS:
            if k in x:
                it[k] = _coerce_logo(k, x[k])
        if it["mode"] == 4 and x.get("fileData"):
            pth = _write_asset(x["fileData"], os.path.basename(it["file"]))
            if pth:
                it["file"] = pth
        s.rebuild(it)
        return it

    def dump(s, embed=True):
        cells = []
        for (c, r), it in s.cells.items():
            if it["type"] == "viz":
                d = {"type": "viz", "align": it.get("align", 1)}
                if it.get("logo"):
                    d["logo"] = s._dump_logo(it["logo"], embed)
            elif it["type"] == "lyrics":
                d = dict(it)
            else:
                d = s._dump_logo(it, embed)
            cells.append({"c": c, "r": r, "item": d})
        return {"cols": s.cols, "rows": s.rows, "rw": list(s.rw), "cells": cells}

    def load(s, d):
        cols, rows = min(max(int(d.get("cols", 1)), 1), 8), min(max(int(d.get("rows", 1)), 1), 8)
        cells, viz, lyr = {}, False, False
        for e in d.get("cells", []):
            try:
                c, r, x = int(e["c"]), int(e["r"]), e["item"]
                if not (0 <= c < cols and 0 <= r < rows) or (c, r) in cells:
                    continue
                kind = x.get("type")
                if kind == "viz" and not viz:
                    it = {"type": "viz", "align": min(max(int(x.get("align", 1)), 0), 2)}
                    if isinstance(x.get("logo"), dict):
                        it["logo"] = s._load_logo(x["logo"])
                    viz = True
                    cells[(c, r)] = it
                elif kind == "lyrics" and not lyr:
                    it = s.new_lyrics()
                    it.update(w=min(max(int(x.get("w", 1)), 1), 8), h=min(max(int(x.get("h", 1)), 1), 8),
                              mode="sub" if x.get("mode") == "sub" else "scroll",
                              scale=min(max(float(x.get("scale", 1)), 0.5), 2.0), align=min(max(int(x.get("align", 1)), 0), 2))
                    it.update({k: bool(x.get(k, it[k])) for k in ("shadow", "outline", "auto", "note")})
                    it["shstyle"] = 2 if x.get("shstyle") == 2 else 1
                    lyr = True
                    cells[(c, r)] = it
                elif kind == "logo":
                    cells[(c, r)] = s._load_logo(x)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        try:
            rw = tuple(min(max(float(x), 0.2), 1.0) for x in d["rw"])
        except (KeyError, TypeError, ValueError):
            rw = ()
        s.rw = rw if len(rw) == rows else (1.0,) * rows
        s.cols, s.rows, s.cells, s.sel = cols, rows, cells, None
        s._normalize()
        s.push()

    def push(s):
        keys = ("type", "id", "mver", "mask", "scale", "shadow", "shstyle", "outline", "auto", "up", "align")
        cells = []
        for (c, r), it in s.cells.items():
            if it["type"] == "viz":
                lg = it.get("logo")
                cells.append((c, r, {"type": "viz", "align": it.get("align", 1), "logo": {k: lg[k] for k in keys} if lg else None}))
            elif it["type"] == "lyrics":
                cells.append((c, r, dict(it)))
            else:
                cells.append((c, r, {k: it[k] for k in keys}))
        s.app.P["layout"] = LayoutSnap(s.cols, s.rows, cells, s.rw)


DEFAULT_LAYOUT = LayoutSnap(1, 1, [(0, 0, {"type": "viz"})])


DEFAULTS = dict(
    color=(1.0, 0.8, 0.0), glowColor=(1.0, 0.8, 0.0), glowSame=True, bg=(0.0, 0.0, 0.0),
    opacity=0.6, colorAdd=0.24, antiAlias=5.0,
    glowSize=6.0, glowIntensity=0.5,
    radiusAudioMultiplier=140.0, fractalAudioMixing=0.5, fractalAudioMultiplier=6.0,
    octaveMultiplier=0.25, octaveScale=1.0, complexity=3, fScale=4.6, gamma=1.0,
    minVal=-5.0, maxVal=5.0, offset=0.0, noiseMultiplier=1.0,
    radial=False, displace=(110.0, 95.0, 115.0), flow=(0.0, 0.033, 0.0), flowEvolution=0.015,
    sphereRadius=320.0, feather=0.45, particleSize=1, spaces=1, gainDb=-10.0,
    rotAngle=0.0, rotSpeed=0.7, rimDent=0.5, smooth=1.0, bgPulse=0, bgStrength=0.6, bgImg=False, bgImgPath="", aspect="Tự động", layout=DEFAULT_LAYOUT, bgUseColor=True, bgOpacity=0.5, bgTintSync=False, bgSync=False, rotAxis=0, rotDir=-1, padding=1, fps=0,
)


# (nhãn, key, min, max, bước)
SLIDERS = [
    (T("Độ đậm hạt"), "opacity", 0.005, 1.0, 0.005),
    (T("Độ chồng sáng"), "colorAdd", 0.0, 1.0, 0.01),
    (T("Glow: cường độ"), "glowIntensity", 0.0, 2.0, 0.05),
    (T("Glow: kích thước"), "glowSize", 0.0, 20.0, 0.1),
    (T("Kích thước cầu"), "sphereRadius", 278.0, 380.0, 1.0),
    (T("Độ đập (bass)"), "radiusAudioMultiplier", 0.0, 300.0, 1.0),
    (T("Phản hồi fractal"), "fractalAudioMultiplier", 0.0, 20.0, 0.1),
    (T("Kích thước hạt"), "particleSize", 1, 6, 1),
    (T("Độ nhạy (dB)"), "gainDb", -12.0, 18.0, 0.5),
    (T("Tốc độ xoay"), "rotSpeed", 0.0, 2.0, 0.05),
    (T("Biến dạng viền"), "rimDent", 0.0, 1.5, 0.05),
    (T("Độ mượt"), "smooth", 0.0, 2.0, 0.05),
]


# Chú thích hiện khi rê chuột (giữ nhãn ngắn gọn, thông tin chi tiết nằm ở đây)
TIPS = {
    "opacity": T("Độ đậm của từng hạt."),
    "colorAdd": T("Mức sáng thêm ở chỗ các hạt chồng lên nhau."),
    "glowIntensity": T("Cường độ quầng sáng quanh vùng màu dày."),
    "glowSize": T("Bán kính quầng sáng. 0 = tắt glow."),
    "sphereRadius": T("Bán kính quả cầu khi yên lặng."),
    "radiusAudioMultiplier": T("Mức quả cầu to ra theo bass."),
    "fractalAudioMultiplier": T("Mức fractal biến dạng theo nhạc."),
    "particleSize": T("Kích thước mỗi hạt (pixel)."),
    "gainDb": T("Độ nhạy với âm thanh. Tăng nếu hiệu ứng yếu."),
    "rotSpeed": T("Tốc độ xoay của fractal. 0 = đứng yên."),
    "rimDent": T("Độ lồi lõm của viền theo fractal. 0 = viền tròn."),
    "smooth": T("Làm mượt chuyển động. Thấp = phản hồi nhanh, cao = mượt hơn nhưng chậm hơn."),
    "axis": T("Trục xoay của quả cầu."),
    "dir": T("Chiều xoay, tính khi nhìn từ đầu + của trục."),
    "top": T("Giữ cửa sổ visualizer luôn nằm trên các cửa sổ khác."),
    "aspect": T("Khóa tỉ lệ khung hình của cửa sổ visualizer.\nTự động: kéo giãn tự do."),
    "layout": T("Tỉ lệ khung hình, lưới và vị trí của visualizer/logo."),
    "font": T("Gõ để lọc tên font hệ thống, hoặc bấm Tệp… để dùng file .ttf/.otf."),
    "grid": T("Lưới chia khung thành các ô (cột x hàng) để xếp visualizer và logo."),
    "shadow": T("Đổ bóng ngược màu để logo tách khỏi nền."),
    "outline": T("Viền mảnh ~1px bám sát hình logo, màu nghịch đảo với logo."),
    "shstyle": T("Lệch phải: bóng đổ về phía dưới-phải.\nTỏa đều: quầng sáng mờ nhẹ tỏa tứ phía (kiểu NCS)."),
    "autoinv": T("Tự đảo logo từ trắng sang đen khi nền/ảnh sáng."),
    "veng": T("Native FFmpeg: dùng FFmpeg đi kèm app (imageio-ffmpeg).\nExtend FFmpeg: dùng FFmpeg cài trên máy, tìm trong PATH (Windows: nếu không có sẽ hỏi vị trí ffmpeg.exe; nút ... để chọn lại. Linux/macOS: chỉ tìm và dùng).\nNative MJPEG: tự ghi AVI, không cần FFmpeg nhưng dung lượng lớn."),
    "vbrowse": T("Chọn lại vị trí ffmpeg (ví dụ khi cài song song nhiều bản)."),
    "vcodec": T("H.264 nhanh, tương thích rộng. AV1 nhỏ hơn nhưng dựng chậm hơn."),
    "vaudio": T("MP4 chỉ nhận MP3 trong các lựa chọn này. Chọn MKV để dùng WAV hoặc OGG."),
    "vcont": T("Định dạng file video: MP4 hoặc MKV."),
    "vscope": T("Bài hiện tại: dựng bài đang chọn. Cả playlist: dựng lần lượt từ bài đầu tiên."),
    "vq": T("Cao: dung lượng lớn, đẹp nhất. Nhẹ: dung lượng nhỏ."),
    "padding": T("Lề quanh quả cầu.\nTắt: sát khung. 0: vừa khít khi cầu to nhất. 1-3: thêm lề."),
    "bgm": T("Nền sáng/tối theo độ to của quả cầu.\nDark không có tác dụng với nền đen."),
    "bgStrength": T("Cường độ hiệu ứng nền."),
    "bgSync": T("Nền động (GIF/video) luôn bắt đầu từ khung đầu tại mốc 0:00 của nhạc và chạy theo vị trí phát;\ntua nhạc/đổi bài thì nền động nhảy theo. Dài ngắn khác nhau thì nền tự lặp."),
    "tint": T("Chỉ khi dùng ảnh không phủ màu, chế độ Light:\nám bằng màu nền thay vì màu trắng."),
    "bgOpacity": T("Độ phủ của màu nền lên ảnh."),
    "bgUseColor": T("Phủ màu nền lên ảnh nền."),
    "res": T("Độ phân giải render nội bộ. Thấp hơn = nhẹ hơn."),
    "fps": T("Tự động: 60 khi cắm điện, 30 khi dùng pin."),
    "glowSame": T("Glow dùng cùng màu với hạt."),
}
