import os
import unicodedata
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from urllib.request import url2pathname
from xml.sax.saxutils import escape
from .media import MEDIA_EXTS

PL_EXTS = (".wpl", ".m3u", ".m3u8")


def _text(path):
    with open(path, "rb") as f:
        b = f.read()
    for enc in ("utf-8-sig", "utf-16" if b[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeError:
            pass
    return b.decode("latin-1")


def read_playlist(path):
    """-> (các bài hợp lệ, tổng số mục)"""
    best = _read_with(path, _text(path))
    if path.lower().endswith(".m3u") and len(best[0]) < best[1]:  # m3u cũ lưu bằng bảng mã Windows tiếng Việt
        with open(path, "rb") as f:
            alt = _read_with(path, f.read().decode("cp1258", "replace"), nfc=True)
        best = max(best, alt, key=lambda r: len(r[0]))
    return best


def _read_with(path, text, nfc=False):
    if path.lower().endswith((".m3u", ".m3u8")):
        srcs = [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#")]
    else:
        srcs = [m.get("src") or "" for m in ET.parse(path).getroot().iter("media")]
    base, out = os.path.dirname(os.path.abspath(path)), []
    for src in srcs:
        if src.lower().startswith("file:"):
            src = url2pathname(urlparse(src).path)
        if nfc:
            src = unicodedata.normalize("NFC", src)
        src = src.replace("\\", os.sep).replace("/", os.sep)
        full = src if os.path.isabs(src) else os.path.normpath(os.path.join(base, src))
        if src and os.path.isfile(full) and full.lower().endswith(MEDIA_EXTS):
            out.append(full)
    return out, len(srcs)


def write_playlist(path, tracks):
    base, rels = os.path.dirname(os.path.abspath(path)), []
    for t in tracks:
        try:
            rels.append(os.path.relpath(t, base))
        except ValueError:  # khác ổ đĩa
            rels.append(os.path.abspath(t))
    if path.lower().endswith((".m3u", ".m3u8")):
        L = ["#EXTM3U"]
        for r in rels:
            L += ["#EXTINF:-1,%s" % os.path.splitext(os.path.basename(r))[0], r]
    else:
        L = ['<?wpl version="1.0"?>', "<smil>", "    <head>", '        <meta name="Generator" content="NCV"/>',
             '        <meta name="ItemCount" content="%d"/>' % len(rels), "        <author/>", "        <title>NCV Playlist</title>",
             "    </head>", "    <body>", "        <seq>"]
        L += ['            <media src="%s"/>' % escape(r, {'"': "&quot;"}) for r in rels]
        L += ["        </seq>", "    </body>", "</smil>"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
