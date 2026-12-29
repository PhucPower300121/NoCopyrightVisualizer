from .deps import np, tk


# ----------------------------------------------------------------------------- UI (tkinter)
def hexcol(c):
    return "#%02x%02x%02x" % tuple(int(round(max(0, min(1, x)) * 255)) for x in c)


def fmt(t, ms=False):
    if ms:
        t = max(0, int(round(t * 1000)))
        return "%d:%02d.%03d" % (t // 60000, t // 1000 % 60, t % 1000)
    t = int(t)
    return "%d:%02d" % (t // 60, t % 60)


def _hsv_arr(h, sat, val):
    """HSV -> RGB (uint8) cho mảng numpy, h/sat/val trong [0,1]."""
    h6 = (h % 1.0) * 6.0
    i = np.floor(h6).astype(int) % 6
    f = h6 - np.floor(h6)
    p, q, t = val * (1 - sat), val * (1 - f * sat), val * (1 - (1 - f) * sat)
    sel = [i == k for k in range(6)]
    r = np.select(sel, [val, q, p, p, t, val])
    g = np.select(sel, [t, val, val, q, p, p])
    b = np.select(sel, [p, p, t, val, val, q])
    return (np.stack([r, g, b], -1) * 255.0 + 0.5).astype(np.uint8)


def _photo(arr):
    """Ảnh Tk từ mảng RGB uint8 (định dạng PPM)."""
    hh, ww = arr.shape[:2]
    return tk.PhotoImage(data=b"P6 %d %d 255\n" % (ww, hh) + arr.tobytes(), format="ppm")
