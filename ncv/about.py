import webbrowser
from .extras import REPO
from .i18n import T
from .deps import np, tk
import base64
import os
import re
from .assets import _app_logo
from .core import APP_CODENAME, APP_VERSION, log_exc
from .widgets import QuietTop


def _agpl3_text():
    """GNU AGPL v3 (verbatim, shipped in data/agpl3.txt so it stays readable offline); read only when the License page opens."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "agpl3.txt"), "r", encoding="utf-8") as f:
        return f.read()


def reflow_license(text):
    """The license is hard-wrapped at ~78 columns: join each paragraph so it wraps to the width of the window instead."""
    return "\n\n".join(" ".join(l.strip() for l in para.split("\n")) for para in re.split(r"\n\s*\n", text.strip("\n")))


ABOUT_INTRO = (
    T("NCV là phần mềm mã nguồn mở tạo hiệu ứng trực quan theo âm thanh, lấy cảm hứng từ phong cách NCS. "
      "Được phát triển bởi Mắt Thần team."),
    T("NCV dùng bộ máy dựng hình do nhóm tự phát triển và chạy trực tiếp trên Python, không cần phần mềm dựng hình bên ngoài."))


ABOUT_PAGES = {
    "authors": T("Cảm ơn những người đã đóng góp cho NCV:\n\n"
                 "Phúc Power (https://github.com/PhucPower300121): tác giả, tác giả ý tưởng và nhà phát triển chính."),
    "license": None,  # built on demand (about_page)
    "thanks": T("Xin cảm ơn:\n\n"
                "• NCS (NoCopyrightSounds): nguồn cảm hứng cho phong cách hình ảnh của NCV\n"
                "• Dự án gốc: mô hình quả cầu NCS trong NCV dựa trên NCS Spectrum GLava của Roonil "
                "(https://github.com/Roonil/NCS_Spectrum_GLava)\n"
                "• PyOpenGL\n• pygame-ce\n• GLFW\n• imageio-ffmpeg\n• Các định dạng danh sách phát WPL, M3U và M3U8\n"
                "• Python và các thư viện liên quan\n"
                "• Và cảm ơn bạn, người dùng, vì đã đồng hành cùng NCV."),
}


def about_page(key):
    if key == "license":
        return "AGPLv3 license\n\n" + reflow_license(_agpl3_text())
    return ABOUT_PAGES[key]


URL_RE = re.compile(r"https?://[^\s)>\]]+")


from .appicon import png_bytes as _png_bytes


def about_logo_rgba(height, color=(24, 24, 24)):
    """App logo as an RGBA array: the (white) logo shape becomes `color` with its brightness as alpha (dark logo for a white window)."""
    m = _app_logo()
    ys, xs = np.nonzero(m > 8)
    if len(ys):
        m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    k = max(1, int(round(max(m.shape) / float(height))))  # integer box-filter downscale: smooth edges, no GUI/GL dependency
    h, w = m.shape[0] // k * k, m.shape[1] // k * k
    a = m[:h, :w].astype(np.float32).reshape(h // k, k, w // k, k).mean(axis=(1, 3))
    rgba = np.empty(a.shape + (4,), np.uint8)
    rgba[..., :3] = color
    rgba[..., 3] = np.clip(a, 0, 255).astype(np.uint8)
    return rgba


def about_logo_image(height):
    """The app logo as a Tk image for the About window. None on failure (logged)."""
    try:
        png = _png_bytes(about_logo_rgba(height))
        return tk.PhotoImage(data=base64.b64encode(png).decode("ascii"))
    except Exception:
        log_exc("Could not build the About logo")
        return None


class AboutDialog:
    """Help > Giới thiệu: VLC-style About window (logo, name, version, intro, links to authors / license / thanks)."""
    BLUE = "#0b5cff"

    def __init__(s, panel):
        import tkinter.font as tkfont
        s.panel, s.page = panel, None
        s.top = t = QuietTop(panel.root)
        t.title(T("Giới thiệu NCV"))
        t.configure(bg="white")
        t.resizable(False, False)
        t.transient(panel.root)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 60, panel.root.winfo_rooty() + 40))
        t.protocol("WM_DELETE_WINDOW", s.close)
        main = tk.Frame(t, bg="white", width=746, height=350)
        main.pack(fill="x")
        main.pack_propagate(False)
        s._img = about_logo_image(230)
        if s._img:
            tk.Label(main, image=s._img, bg="white").pack(side="left", padx=(36, 10))
        right = tk.Frame(main, bg="white")
        right.pack(side="left", fill="both", expand=True, padx=(10, 26), pady=(18, 8))
        base = tkfont.nametofont("TkDefaultFont")
        tk.Label(right, text="NoCopyrightVisualizer", font=(base.actual("family"), 22), bg="white", anchor="w").pack(fill="x")
        tk.Label(right, text="%s %s" % (APP_VERSION, APP_CODENAME), font=(base.actual("family"), 12), bg="white", anchor="w").pack(fill="x", padx=8)
        s.area = tk.Frame(right, bg="white", height=240)
        s.area.pack(fill="both", expand=True, pady=(8, 0))
        s.area.pack_propagate(False)
        s._intro = []
        # wrap the intro to the real width of the area (it is narrower than the window because of the logo)
        s.area.bind("<Configure>", lambda e: [lb.config(wraplength=max(120, e.width - 8)) for lb in s._intro if lb.winfo_exists()])
        bar = tk.Frame(t, bg="#f0f0f0", height=62)
        bar.pack(fill="x")
        bar.grid_propagate(False)
        s.links = {}
        ul = tkfont.Font(family=base.actual("family"), size=base.actual("size"), underline=True)
        ulb = tkfont.Font(family=base.actual("family"), size=base.actual("size"), underline=True, weight="bold")
        s._fonts = (ul, ulb)
        for i, (key, txt) in enumerate((("authors", T("Các tác giả")), ("license", T("Bản quyền")), ("thanks", T("Cảm ơn")))):
            bar.grid_columnconfigure(i, weight=1, uniform="a")
            lb = tk.Label(bar, text=txt, fg=s.BLUE, bg="#f0f0f0", cursor="hand2", font=ul)
            lb.grid(row=0, column=i, pady=20)
            lb.bind("<Button-1>", lambda e, k=key: s.show(k))
            s.links[key] = lb
        s.show(None)

    def show(s, page):
        s.page = None if page == s.page else page  # clicking the active link again goes back to the introduction
        for k, lb in s.links.items():
            lb.config(font=s._fonts[1] if k == s.page else s._fonts[0])
        for w in s.area.winfo_children():
            w.destroy()
        if s.page is None:
            s._intro = []
            for txt in ABOUT_INTRO:
                lb = tk.Label(s.area, text=txt, bg="white", justify="left", anchor="w", wraplength=max(120, s.area.winfo_width() - 8))
                lb.pack(fill="x", pady=(0, 10))
                s._intro.append(lb)
            tk.Label(s.area, text=T("Mã nguồn:"), bg="white", anchor="w").pack(fill="x")
            link = tk.Label(s.area, text=REPO.rsplit("/", 1)[0] + "/\n" + REPO.rsplit("/", 1)[1], fg=s.BLUE, bg="white", cursor="hand2", anchor="w", justify="left")
            link.pack(fill="x")
            link.bind("<Button-1>", lambda e: webbrowser.open(REPO))
            return
        box = tk.Frame(s.area, bd=1, relief="sunken")
        box.pack(fill="both", expand=True)
        t = tk.Text(box, wrap="word", font="TkDefaultFont", relief="flat", padx=8, pady=6)
        ys = tk.Scrollbar(box, command=t.yview)
        t.config(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.tag_config("link", foreground=s.BLUE, underline=True)
        t.tag_bind("link", "<Enter>", lambda e: t.config(cursor="hand2"))
        t.tag_bind("link", "<Leave>", lambda e: t.config(cursor=""))
        pos = 0
        text = about_page(s.page)
        for m in URL_RE.finditer(text):
            url = m.group(0).rstrip(".,;:")
            t.insert("end", text[pos:m.start()])
            tag = "u%d" % m.start()
            t.insert("end", url, ("link", tag))
            t.tag_bind(tag, "<Button-1>", lambda e, u=url: s._open(u))
            pos = m.start() + len(url)
        t.insert("end", text[pos:])
        t.config(state="disabled")

    def _open(s, url):
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            log_exc("Could not open URL: %s" % url)

    def close(s):
        s.top.destroy()
        s.panel._ab = None
