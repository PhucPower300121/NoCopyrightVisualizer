"""Mẫu hình nền: mẫu có sẵn (tự vẽ, không kèm file) và mẫu người dùng tự thêm."""
import math
import os
import random
import shutil
from .core import app_data_dir
from .deps import np, pygame

W, H = 1920, 1080


def _gradient(stops):
    y = np.linspace(0, 1, H)
    pos = [p for p, _ in stops]
    rows = np.stack([np.interp(y, pos, [c[i] for _, c in stops]) for i in range(3)], axis=1)
    return pygame.surfarray.make_surface(np.repeat(rows[None], W, axis=0).astype(np.uint8))


def _glow(s, x, y, r, color, strength=90):
    g = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
    for i in range(20, 0, -1):
        pygame.draw.circle(g, color + (strength // 12,), (r, r), r * i // 20)
    s.blit(g, (x - r, y - r))


def _tet(s, rnd):
    for _ in range(40):
        _glow(s, rnd.randrange(W), rnd.randrange(H), rnd.randrange(30, 110), (255, 190, 60), 60)
    for cx, cy, dx in ((0, 0, 1), (W, 0, -1)):  # hai cành đào ở góc trên
        x, y, ang = cx, cy + 90, 0.35
        for _ in range(16):
            ang += rnd.uniform(-.35, .35)
            nx, ny = x + dx * math.cos(ang) * 48, y + math.sin(ang) * 34
            pygame.draw.line(s, (60, 20, 10), (x, y), (nx, ny), 9)
            x, y = nx, ny
            for _ in range(4):
                fx, fy, r = x + rnd.randint(-55, 55), y + rnd.randint(-50, 60), rnd.randint(8, 14)
                for k in range(5):
                    a = k * 2 * math.pi / 5
                    pygame.draw.circle(s, (255, 150, 170), (int(fx + r * math.cos(a)), int(fy + r * math.sin(a))), int(r * .75))
                pygame.draw.circle(s, (255, 215, 90), (int(fx), int(fy)), r // 2)


def _stars(s, rnd):
    for _ in range(14):
        _glow(s, rnd.randrange(W), rnd.randrange(H), rnd.randrange(150, 380), rnd.choice([(80, 60, 180), (30, 110, 160)]), 55)
    for _ in range(700):
        v = rnd.randint(120, 255)
        pygame.draw.circle(s, (v, v, 255), (rnd.randrange(W), rnd.randrange(H)), rnd.choice((1, 1, 1, 2)))


def _sunset(s, rnd):
    _glow(s, W // 2, 660, 420, (255, 190, 110), 130)
    pygame.draw.circle(s, (255, 214, 140), (W // 2, 700), 170)
    for base, col in ((760, (90, 40, 80)), (880, (45, 22, 55))):
        pts = [(0, H)] + [(x, base + rnd.randint(-90, 60)) for x in range(0, W + 241, 240)] + [(W, H)]
        pygame.draw.polygon(s, col, pts)


def _aurora(s, rnd):
    _stars(s, rnd)
    band = pygame.Surface((W, H), pygame.SRCALPHA)
    for k, col in enumerate(((40, 255, 160), (60, 200, 255), (150, 90, 255))):
        for x in range(0, W, 6):
            y = 230 + k * 110 + 90 * math.sin(x / 260.0 + k * 2)
            for i in range(14):
                pygame.draw.rect(band, col + (max(0, 30 - i * 2),), (x, y + i * 16, 6, 16))
    s.blit(band, (0, 0))


BUILTIN = {
    "Tết": (_tet, [(0, (150, 8, 18)), (1, (60, 0, 8))]),
    "Đêm sao": (_stars, [(0, (6, 8, 30)), (1, (2, 2, 10))]),
    "Hoàng hôn": (_sunset, [(0, (40, 30, 90)), (.55, (240, 110, 90)), (1, (120, 40, 80))]),
    "Cực quang": (_aurora, [(0, (3, 10, 28)), (1, (2, 24, 34))]),
}


def _dir(sub):
    d = os.path.join(app_data_dir(), "templates", sub)
    os.makedirs(d, exist_ok=True)
    return d


def builtin_path(name):
    """Vẽ mẫu lần đầu rồi lưu lại."""
    path = os.path.join(_dir("builtin"), "%d.png" % list(BUILTIN).index(name))
    if not os.path.isfile(path):
        draw, stops = BUILTIN[name]
        s = _gradient(stops)
        draw(s, random.Random(7))
        pygame.image.save(s, path)
    return path


def user_templates():
    d = _dir("user")
    return [os.path.join(d, n) for n in sorted(os.listdir(d), key=str.lower)]


def add(src):
    """Sao chép file vào kho mẫu -> đường dẫn mới."""
    stem, ext = os.path.splitext(os.path.basename(src))
    d, i = _dir("user"), 1
    dst = os.path.join(d, stem + ext)
    while os.path.exists(dst):
        i += 1
        dst = os.path.join(d, "%s (%d)%s" % (stem, i, ext))
    shutil.copy(src, dst)
    return dst
