from .deps import np
from .widgets import BLACK, WHITE


PRESETS = {
    "Xanh dương": ((0.0118, 0.1412, 0.3412), BLACK),
    "Xanh sáng": ((0.0, 0.3176, 1.0), BLACK),
    "Xanh lá": ((0.0, 0.8, 0.25), BLACK),
    "Tím": ((0.1961, 0.0, 0.4549), BLACK),
    "Đỏ": ((0.6667, 0.0784, 0.0784), BLACK),
    "Hồng đỏ": ((1.0, 0.0, 0.298), BLACK),
    "Đỏ thẫm": ((0.4196, 0.0314, 0.149), BLACK),
    "Hồng": ((1.0, 0.25, 0.6), BLACK),
    "Vàng": ((1.0, 0.8, 0.0), BLACK),
    "Cam": ((1.0, 0.4, 0.0), BLACK),
    "Trắng": ((1.0, 1.0, 1.0), BLACK),
    "Đen (nền trắng)": (BLACK, WHITE),
}


def spring(x, v, target, dt, w):
    """Lò xo tắt dần tới hạn (chính xác với mọi dt): đuổi theo target nhanh, đi theo đường cong mượt (không bước nhảy)."""
    e = float(np.exp(-w * dt))
    d = x - target
    tmp = (v + w * d) * dt
    return target + (d + tmp) * e, (v - w * tmp) * e


def env(cur, target, dt, att, rel):
    """Làm mượt bất đối xứng (độc lập tốc độ khung): lên theo hằng số thời gian att, xuống theo rel."""
    tau = max(att if target > cur else rel, 1e-3)
    return cur + (target - cur) * (1.0 - float(np.exp(-dt / tau)))


class Params(dict):
    """dict có bộ đếm phiên bản: nhận biết thay đổi tham số rất rẻ (bỏ qua rotAngle)."""
    ver = 0

    def __setitem__(s, k, v):
        if k != "rotAngle" and (k not in s or s[k] != v):
            s.ver += 1
        dict.__setitem__(s, k, v)


# Tỉ lệ khung hình của cửa sổ visualizer (None = tự do)
ASPECTS = {"Tự động": None, "1:1": (1, 1), "16:9": (16, 9), "9:16": (9, 16), "4:3": (4, 3)}


MIN_SPHERE = 278.0  # nhỏ hơn sẽ lộ lưới hạt hình vuông phía sau cầu
