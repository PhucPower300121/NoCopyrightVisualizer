from .i18n import T
from .deps import tk, ttk
from .player import EQ_LABELS, EQ_PRESETS, EQ_RANGE, eq_preset_name
from .widgets import QuietTop


class EQDialog:
    """Edit > Equalizer: 10 bands (31 Hz - 16 kHz, +-12 dB), presets, on/off. Applies to playback and exported video."""

    def __init__(s, panel):
        s.panel, s.app = panel, panel.app
        s.pl = s.app.player
        s._deb, s._init = None, True
        s.top = t = QuietTop(panel.root)
        t.title(T("Equalizer 10 dải"))
        t.resizable(False, False)
        t.transient(panel.root)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 50, panel.root.winfo_rooty() + 40))
        t.protocol("WM_DELETE_WINDOW", s.close)
        body = tk.Frame(t, padx=10, pady=8)
        body.pack()
        top = tk.Frame(body)
        top.pack(fill="x")
        s.onv = tk.BooleanVar(value=s.pl.eq_on)
        tk.Checkbutton(top, text=T("Bật EQ"), variable=s.onv, command=s._commit).pack(side="left")
        s.preset = ttk.Combobox(top, values=list(EQ_PRESETS) + ["Custom"], state="readonly", width=18)
        s.preset.pack(side="left", padx=(10, 4))
        s.preset.bind("<<ComboboxSelected>>", s._on_preset)
        tk.Button(top, text=T("Đặt lại"), command=lambda: s._set_all([0] * 10, "Phẳng")).pack(side="left")
        s.st = tk.Label(top, text="", fg="#666", width=16, anchor="e")
        s.st.pack(side="right")
        grid = tk.Frame(body)
        grid.pack(pady=(8, 0))
        ax = tk.Frame(grid)
        ax.pack(side="left", anchor="n", padx=(0, 4))
        tk.Label(ax, text="+12 dB", fg="#666").pack(pady=(0, 0))
        tk.Label(ax, text="0", fg="#666").pack(pady=(56, 61))
        tk.Label(ax, text="-12 dB", fg="#666").pack()
        s.sc, s.vl = [], []
        for i, lbl in enumerate(EQ_LABELS):
            col = tk.Frame(grid)
            col.pack(side="left", padx=0)
            sc = tk.Scale(col, from_=EQ_RANGE, to=-EQ_RANGE, resolution=0.5, orient="vertical", length=170, width=14,
                          showvalue=0, command=lambda v: s._changed())
            sc.center, sc.curve = True, s._curve
            sc.set(s.pl.eq_gains[i])
            sc.pack(fill="x")
            vl = tk.Label(col, text="", fg="#444", width=5)
            vl.pack()
            tk.Label(col, text=lbl).pack()
            s.sc.append(sc)
            s.vl.append(vl)
        tk.Label(body, text=T("Hz. Áp dụng cả khi tạo video. Kéo thanh trượt, EQ cập nhật sau khoảng 0,2 giây."), fg="#666").pack(anchor="w", pady=(6, 0))
        s._init = False
        s._sync_preset()
        s._poll()
        s.top.after(30, s._redraw_all)
        s.top.after(150, s._redraw_all)  # sau khi cửa sổ hiện hẳn, toạ độ các cột đã chắc chắn

    def _curve(s, cv, w, h):
        """Lớp nền của mỗi thanh: đường đen nối tâm các núm (vẽ liền qua các cột), phía dưới đường tối hơn phía trên."""
        if len(s.sc) < len(EQ_LABELS):
            return None
        try:
            ox, oy = cv.winfo_rootx(), cv.winfo_rooty()
            pts = []
            for sc in s.sc:
                kx, ky = sc.knob_xy()
                pts.append((sc.winfo_rootx() - ox + kx, sc.winfo_rooty() - oy + ky))
            left = s.sc[0].winfo_rootx() - ox
            right = s.sc[-1].winfo_rootx() + s.sc[-1].winfo_width() - ox
        except tk.TclError:
            return None
        pts.sort()
        line = [(left, pts[0][1])] + pts + [(right, pts[-1][1])]
        r, g, b = cv._rgb(cv._bgc)
        dark = "#%02x%02x%02x" % (int(r * 0.72), int(g * 0.72), int(b * 0.72))
        top = min(p[1] for p in line)  # phía dưới đường cong: tối ở trên, trắng dần xuống đáy
        for y in range(int(top), h + 4, 4):
            t = min(max(y / float(h), 0.0), 1.0)
            cv.create_rectangle(0, y, w, y + 4, outline="", fill="#%02x%02x%02x" % tuple(int(c + (255 - c) * t) for c in (r * 0.3, g * 0.3, b * 0.3)))
        above = [c for p in [(left, -2), (right, -2)] + line[::-1] for c in p]
        cv.create_polygon(*above, fill=cv._bgc, outline="")
        cv.create_rectangle(0, 0, left, h + 4, fill=cv._bgc, outline="")
        cv.create_rectangle(right, 0, w + 4, h + 4, fill=cv._bgc, outline="")
        return lambda: cv.create_line(*[c for p in line for c in p], fill="#000000", width=2, joinstyle="round")

    def _redraw_all(s):
        try:
            for sc, vl in zip(s.sc, s.vl):
                v = float(sc.get())
                vl.config(text="%+.1f" % v if v else "0")
            for sc in s.sc:
                sc._draw()
        except tk.TclError:
            pass

    def _gains(s):
        return [float(sc.get()) for sc in s.sc]

    def _sync_preset(s):
        s.preset.set(eq_preset_name(s._gains()))

    def _changed(s):
        if s._init:
            return
        s._redraw_all()
        if s._deb:
            s.top.after_cancel(s._deb)
        s._deb = s.top.after(200, s._commit)

    def _commit(s):
        s._deb = None
        if s.app.encoding:
            return
        s.pl.set_eq(s.onv.get(), s._gains())
        s._sync_preset()

    def _set_all(s, gains, name):
        s._init = True
        for sc, g in zip(s.sc, gains):
            sc.set(g)
        s._init = False
        s.preset.set(name)
        s._redraw_all()
        s._commit()

    def _on_preset(s, e=None):
        name = s.preset.get()
        if name in EQ_PRESETS:
            s._set_all(EQ_PRESETS[name], name)

    def _poll(s):
        try:
            s.st.config(text=T("Đang xử lý…") if s.pl.eq_busy() else "")
            s.top.after(250, s._poll)
        except tk.TclError:
            pass

    def close(s):
        if s._deb:
            s._commit()
        s.top.destroy()
        s.panel._qd = None
