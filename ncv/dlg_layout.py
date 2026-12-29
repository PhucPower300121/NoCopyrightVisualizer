from . import dialogs
from .i18n import T
from .deps import glfw, tk, ttk, filedialog
import os
import re
from .assets import GRIDS, LOGO_MODES, _sys_fonts
from .layout import TIPS, grid_name, parse_grid, row_edges
from .params import ASPECTS
from .uiutil import hexcol
from .widgets import QuietTop, Tip


class LayoutDialog:
    """Cửa sổ 'Tùy chỉnh bố cục': tỉ lệ khung, lưới, kéo thả visualizer/logo vào ô, chỉnh từng logo."""
    BW, BH = 420, 290

    def __init__(s, panel):
        s.panel, s.app = panel, panel.app
        s.m, P = s.app.layout, s.app.P
        s._drag, s._deb, s._geo = None, None, (0, 0, 1, 1)
        s.top = t = QuietTop(panel.root)
        t.title(T("Tùy chỉnh bố cục"))
        t.resizable(False, False)
        t.transient(panel.root)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 50, panel.root.winfo_rooty() + 30))
        t.protocol("WM_DELETE_WINDOW", s.close)
        body = tk.Frame(t, padx=10, pady=8)
        body.pack()

        row = tk.Frame(body)
        row.pack(fill="x")
        la = tk.Label(row, text=T("Tỉ lệ khung"))
        la.pack(side="left")
        Tip(la, TIPS["aspect"])
        s.asp = ttk.Combobox(row, values=list(ASPECTS), state="readonly", width=8)
        s.asp.set(P["aspect"])
        s.asp.pack(side="left", padx=(4, 16))
        Tip(s.asp, TIPS["aspect"])
        s.asp.bind("<<ComboboxSelected>>", lambda e: s._on_aspect())
        if s.app.encoding:
            s.asp.state(["disabled"])
        lg = tk.Label(row, text=T("Lưới"))
        lg.pack(side="left")
        Tip(lg, TIPS["grid"])
        s.grid_cb = ttk.Combobox(row, values=GRIDS[P["aspect"]], state="readonly", width=9)
        s.grid_cb.pack(side="left", padx=4)
        Tip(s.grid_cb, TIPS["grid"])
        s.grid_cb.bind("<<ComboboxSelected>>", lambda e: s._on_grid())
        cur = grid_name(s.m.cols, s.m.rw)
        s.grid_cb.set(cur if cur in GRIDS[P["aspect"]] else GRIDS[P["aspect"]][0])

        pal = tk.Frame(body)
        pal.pack(fill="x", pady=(8, 4))
        tk.Label(pal, text=T("Kéo thả vào lưới:"), fg="#666").pack(side="left", padx=(0, 6))
        s.chip_v = s._chip(pal, "ring", hexcol(P["color"]), "Visualizer", ("new", "viz"))
        s._chip(pal, "＋", "#444", "Logo", ("new", "logo"))
        s._chip(pal, "♪", "#444", T("Lời bài hát"), ("new", "lyrics"))

        s.cv = tk.Canvas(body, width=s.BW + 20, height=s.BH + 20, bg="#262626", highlightthickness=0)
        s.cv.pack()
        s.cv.bind("<ButtonPress-1>", s._board_press)
        s.cv.bind("<B1-Motion>", s._motion)
        s.cv.bind("<ButtonRelease-1>", s._release)

        s.opts = tk.LabelFrame(body, text=T("Mục đã chọn"), padx=6, pady=4)
        s.opts.pack(fill="x", pady=(8, 0))
        bt = tk.Frame(body)
        bt.pack(fill="x", pady=(8, 0))
        tk.Button(bt, text=T("Đóng"), width=8, command=s.close).pack(side="right")
        s._on_grid(apply=False)
        s._build_opts()

    # ---------- palette + kéo thả
    def _chip(s, parent, icon, fg, text, payload):
        from .dlg_color import draw_ring
        f = tk.Frame(parent, relief="flat", bd=0, highlightthickness=1, highlightbackground="#000000", cursor="hand2", padx=6, pady=1)
        f.pack(side="left", padx=3)
        if icon == "ring":
            ic = tk.Canvas(f, width=24, height=24, highlightthickness=0, bd=0, bg=f.cget("bg"))
            draw_ring(ic, 12, 12, 7, fg)
        else:
            ic = tk.Label(f, text=icon, fg=fg, font=("TkDefaultFont", 13))
        ic.pack(side="left")
        tx = tk.Label(f, text=text)
        tx.pack(side="left", padx=(2, 4))
        for w in (f, ic, tx):
            w.bind("<ButtonPress-1>", lambda e, p=payload: s._press(e, p, text))
            w.bind("<B1-Motion>", s._motion)
            w.bind("<ButtonRelease-1>", s._release)
        f.icon = ic
        return f

    def _press(s, ev, payload, label):
        s._drag = {"p": payload, "label": label, "ghost": None, "x": ev.x_root, "y": ev.y_root, "moved": False}

    def _board_press(s, ev):
        s._drag = None
        for (c, r), it in s.m.cells.items():  # tay nắm góc dưới-phải để kéo dãn mục lời
            if it["type"] == "lyrics":
                x0, y0, bw, bh = s._geo
                hx, hy = x0 + (c + it["w"]) * bw / s.m.cols, y0 + row_edges(s.m.rw)[r + it["h"]] * bh
                if abs(ev.x - hx) < 14 and abs(ev.y - hy) < 14:
                    s.m.sel, s._drag = (c, r), {"p": ("size", (c, r)), "ghost": None, "moved": False}
                    s.redraw()
                    s._build_opts()
                    return
        cell = s._cell_at(ev.x, ev.y)
        key = s.m.occupant(cell) if cell is not None else None
        if key is not None:
            s.m.sel = key
            kind = s.m.cells[key]["type"]
            s._press(ev, ("move", key), {"viz": "Visualizer", "logo": "Logo"}.get(kind, T("Lời bài hát")))
            s.redraw()
            s._build_opts()

    def _motion(s, ev):
        d = s._drag
        if not d:
            return
        if d["p"][0] == "size":
            x0, y0, bw, bh = s._geo
            c, r = d["p"][1]
            col = int((ev.x_root - s.cv.winfo_rootx() - x0) // (bw / s.m.cols))
            row = s._row_at(ev.y_root - s.cv.winfo_rooty())
            s.m.resize((c, r), col - c + 1, row - r + 1)
            s.redraw()
            return
        if d["ghost"] is None and (d["p"][0] == "new" or abs(ev.x_root - d["x"]) + abs(ev.y_root - d["y"]) > 5):
            d["moved"] = True
            g = tk.Toplevel(s.top)
            g.wm_overrideredirect(True)
            try:
                g.attributes("-topmost", True)
            except tk.TclError:
                pass
            tk.Label(g, text=d["label"], bg="#ffcc00", fg="#222", relief="solid", bd=1, padx=8, pady=3).pack()
            d["ghost"] = g
        if d["ghost"] is not None:
            d["ghost"].geometry("+%d+%d" % (ev.x_root + 12, ev.y_root + 12))

    def _release(s, ev):
        d, s._drag = s._drag, None
        if not d:
            return
        if d["ghost"] is not None:
            d["ghost"].destroy()
        if not d["moved"]:
            return
        cell = s._cell_at(ev.x_root - s.cv.winfo_rootx(), ev.y_root - s.cv.winfo_rooty())
        kind, val = d["p"]
        if kind == "new":
            if cell is not None:
                s.m.drop_new(val, cell)
        elif cell is not None:
            s.m.move(val, cell)
        else:
            s.m.remove(val)  # kéo logo ra ngoài bảng = xóa (visualizer thì giữ nguyên)
        s.redraw()
        s._build_opts()

    # ---------- tỉ lệ + lưới
    def _on_aspect(s):
        name = s.asp.get()
        s.app.set_aspect(name)
        opts = GRIDS[name]
        s.grid_cb.config(values=opts)
        cur = grid_name(s.m.cols, s.m.rw)
        s.grid_cb.set(cur if cur in opts else opts[0])
        s._on_grid()

    def _on_grid(s, apply=True):
        c, rw = parse_grid(s.grid_cb.get())
        if apply and (c, rw) != (s.m.cols, s.m.rw):
            s.m.set_grid(c, rw)
        s.redraw()
        s._build_opts()

    # ---------- bảng xem trước
    def _ratio(s):
        a = ASPECTS.get(s.asp.get())
        if a:
            return a[0] / float(a[1])
        try:
            w, h = glfw.get_window_size(s.app.win)
            return min(max(w / float(max(h, 1)), 0.5), 2.5)
        except Exception:
            return 1.0

    def _row_at(s, y):
        x0, y0, bw, bh = s._geo
        return sum(1 for e in row_edges(s.m.rw)[1:-1] if y - y0 >= e * bh)

    def _cell_at(s, x, y):
        x0, y0, bw, bh = s._geo
        if not (x0 <= x < x0 + bw and y0 <= y < y0 + bh):
            return None
        return (min(int((x - x0) / (bw / s.m.cols)), s.m.cols - 1), s._row_at(y))

    def redraw(s):
        from .dlg_color import draw_ring
        P, cv, m = s.app.P, s.cv, s.m
        cv.delete("all")
        ratio = s._ratio()
        bw = min(s.BW, s.BH * ratio)
        bh = bw / ratio
        x0, y0 = 10 + (s.BW - bw) / 2, 10 + (s.BH - bh) / 2
        s._geo = (x0, y0, bw, bh)
        cv.create_rectangle(x0, y0, x0 + bw, y0 + bh, fill="#3c3c3c" if P["bgImg"] else hexcol(P["bg"]), outline="#aaa")
        cw = bw / m.cols
        ys = [y0 + e * bh for e in row_edges(m.rw)]
        for i in range(1, m.cols):
            cv.create_line(x0 + i * cw, y0, x0 + i * cw, y0 + bh, fill="#888", dash=(3, 3))
        for j in range(1, m.rows):
            cv.create_line(x0, ys[j], x0 + bw, ys[j], fill="#888", dash=(3, 3))
        n = 0
        for (c, r), it in sorted(m.cells.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            ch = ys[r + 1] - ys[r]
            cx, cy = x0 + c * cw + cw / 2, ys[r] + ch / 2
            if it["type"] == "lyrics":
                x1, y1 = x0 + c * cw, ys[r]
                x2, y2 = x1 + it["w"] * cw, ys[r + it["h"]]
                cv.create_rectangle(x1 + 3, y1 + 3, x2 - 3, y2 - 3, fill="#2e4a62", outline="#ffcc00" if (c, r) == m.sel else "#8ab")
                cv.create_text((x1 + x2) / 2, (y1 + y2) / 2, text="♪ " + T("Lời bài hát"), fill="#fff")
                cv.create_polygon(x2 - 3, y2 - 15, x2 - 3, y2 - 3, x2 - 15, y2 - 3, fill="#ffcc00")
                continue
            if it["type"] == "viz":
                cx += (it.get("align", 1) - 1) * (cw - min(cw, ch)) / 2.0
                draw_ring(cv, cx, cy, 0.33 * min(cw, ch), hexcol(P["color"]), "viz")
                if it.get("logo"):
                    cv.create_text(cx, cy, text="Logo", fill="#fff", font=("TkDefaultFont", 9, "bold"))
            else:
                n += 1
                hw = 0.42 * min(cw, 2.0 * ch) * it["scale"] + 4  # khung logo giữ tỉ lệ ~2:1, vừa trong ô
                hh = hw / 2.0
                cx += (it.get("align", 1) - 1) * max(0.0, cw - 2 * hw) / 2.0
                cv.create_rectangle(cx - hw + 2, cy - hh + 2, cx + hw + 2, cy + hh + 2, fill="#000", outline="")
                cv.create_rectangle(cx - hw, cy - hh, cx + hw, cy + hh, fill="#f4f4f4", outline="#999")
                cv.create_text(cx, cy, text="Logo %d" % n, fill="#222", font=("TkDefaultFont", 9, "bold"))
            if (c, r) == m.sel:
                cv.create_rectangle(x0 + c * cw + 2, ys[r] + 2, x0 + (c + 1) * cw - 2, ys[r + 1] - 2,
                                    outline="#ffcc00", width=2)
        s.chip_v.icon.itemconfig("ring", outline=hexcol(P["color"]))

    # ---------- tùy chọn của mục đang chọn
    def _build_opts(s):
        for w in s.opts.winfo_children():
            w.destroy()
        m = s.m
        it = m.cells.get(m.sel) if m.sel is not None else None
        if it is None:
            tk.Label(s.opts, text=T("Chọn một mục trong lưới để chỉnh."), fg="#666").pack(anchor="w")
            return
        if it["type"] == "lyrics":
            s._lyrics_opts(it)
            return
        in_viz = False
        if it["type"] == "viz" and it.get("logo"):
            viz, it, in_viz = it, it["logo"], True
            tk.Label(s.opts, text=T("Logo đặt ở tâm quả cầu; canh lề áp dụng cho cả hai."), fg="#666").pack(anchor="w")
            s._align_row(viz, s.opts)
            s._pad_row()
        if it["type"] == "viz":
            tk.Label(s.opts, text=T("Quả cầu visualizer (chỉ có 1). Kéo để đổi ô."), fg="#666").pack(anchor="w")
            s._align_row(it, s.opts)
            s._pad_row()
            return
        mr = tk.Frame(s.opts)
        mr.pack(fill="x")
        mv = tk.IntVar(value=it["mode"])
        for i, nm in enumerate(LOGO_MODES, 1):
            tk.Radiobutton(mr, text=nm, variable=mv, value=i,
                           command=lambda: (it.__setitem__("mode", mv.get()), s._commit(it), s._build_opts())).pack(side="left", padx=2)
        fr = tk.Frame(s.opts)
        fr.pack(fill="x", pady=(4, 0))

        def entry(label, key, width=28):
            r = tk.Frame(fr)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, width=14, anchor="w").pack(side="left")
            var = tk.StringVar(value=it[key])
            tk.Entry(r, textvariable=var, width=width).pack(side="left")
            var.trace_add("write", lambda *_: (it.__setitem__(key, var.get()), s._later(it)))
        if it["mode"] == 2:
            entry(T("Chữ lớn"), "t1")
            entry(T("Chữ trong hộp"), "t2")
        elif it["mode"] == 3:
            entry(T("Chữ"), "t3")
            allf = [T("Mặc định")] + _sys_fonts()
            ff = tk.Frame(fr)
            ff.pack(fill="x", pady=1)
            tk.Label(ff, text="Font", width=14, anchor="w").pack(side="left")
            fv = tk.StringVar(value=os.path.basename(it["fpath"]) if it["fpath"] else (it["font"] or T("Mặc định")))
            cb = ttk.Combobox(ff, textvariable=fv, values=allf, width=24)
            cb.pack(side="left")
            Tip(cb, TIPS["font"])

            def apply_font(e=None):
                t = fv.get().strip().lower().replace(" ", "")
                if t in ("", "mặcđịnh", T("Mặc định").lower().replace(" ", "")):
                    it["font"], it["fpath"] = "", ""
                elif t in _sys_fonts():
                    it["font"], it["fpath"] = t, ""
                else:
                    return
                s._commit(it)

            def filt(e):
                if e.keysym in ("Return", "Up", "Down", "Left", "Right", "Tab", "Escape"):
                    return
                t = fv.get().lower().replace(" ", "")
                cb["values"] = [f for f in allf if t in f] or allf
            cb.bind("<<ComboboxSelected>>", apply_font)
            cb.bind("<Return>", apply_font)
            cb.bind("<KeyRelease>", filt)

            def pick_font():
                path = dialogs.open_file("font", parent=s.top, title=T("Chọn file font"),
                                                  filetypes=[("Font", "*.ttf *.otf *.ttc"), (T("Tất cả file"), "*.*")])
                if path:
                    it["fpath"], it["font"] = path, ""
                    s._commit(it)
                    s._build_opts()
            tk.Button(ff, text=T("Tệp…"), command=pick_font).pack(side="left", padx=4)
            fs = tk.Frame(fr)
            fs.pack(fill="x")
            bv, iv, uv = tk.BooleanVar(value=it["bold"]), tk.BooleanVar(value=it["italic"]), tk.BooleanVar(value=it["underline"])
            tk.Checkbutton(fs, text=T("Đậm"), variable=bv,
                           command=lambda: (it.__setitem__("bold", bv.get()), s._commit(it))).pack(side="left", padx=(100, 6))
            tk.Checkbutton(fs, text=T("Nghiêng"), variable=iv,
                           command=lambda: (it.__setitem__("italic", iv.get()), s._commit(it))).pack(side="left", padx=(0, 6))
            tk.Checkbutton(fs, text=T("Gạch chân"), variable=uv,
                           command=lambda: (it.__setitem__("underline", uv.get()), s._commit(it))).pack(side="left")
        elif it["mode"] == 4:
            r = tk.Frame(fr)
            r.pack(fill="x", pady=1)
            tk.Button(r, text=T("Chọn file…"), command=lambda: s._pick_logo(it)).pack(side="left")
            tk.Label(r, text=os.path.basename(it["file"]) if it["file"] else T("Ảnh đơn sắc: trắng = đặc, đen = trong suốt"),
                     fg="#666").pack(side="left", padx=6)
            iv = tk.BooleanVar(value=it["inv"])
            tk.Checkbutton(fr, text=T("Đảo vùng (hình đen trên nền trắng)"), variable=iv,
                           command=lambda: (it.__setitem__("inv", iv.get()), s._commit(it))).pack(anchor="w")
        if it["err"]:
            tk.Label(fr, text=it["err"], fg="#c00").pack(anchor="w")
        cr = tk.Frame(s.opts)
        cr.pack(fill="x", pady=(4, 0))
        tk.Label(cr, text=T("Kích thước"), width=10, anchor="w").pack(side="left")
        sc = tk.Scale(cr, from_=30, to=100, orient="horizontal", length=180, showvalue=1,
                      command=lambda v: (it.__setitem__("scale", float(v) / 100.0), m.push()))
        sc.set(int(it["scale"] * 100))
        sc.pack(side="left")
        if not in_viz:
            s._align_row(it, s.opts)
        cr = tk.Frame(s.opts)
        cr.pack(fill="x", pady=(4, 0))
        sh = tk.BooleanVar(value=it["shadow"])
        c1 = tk.Checkbutton(cr, text=T("Đổ bóng"), variable=sh, command=lambda: (it.__setitem__("shadow", sh.get()), m.push()))
        c1.pack(side="left", padx=(10, 0))
        Tip(c1, TIPS["shadow"])
        SHS = ["Lệch phải", "Tỏa đều"]
        shs = ttk.Combobox(cr, values=SHS, state="readonly", width=9)
        shs.set(SHS[1 if it.get("shstyle", 1) == 2 else 0])
        shs.pack(side="left", padx=(0, 10))
        shs.bind("<<ComboboxSelected>>", lambda e: (it.__setitem__("shstyle", 2 if shs.get() == SHS[1] else 1), m.push()))
        Tip(shs, TIPS["shstyle"])
        cr2 = tk.Frame(s.opts)
        cr2.pack(fill="x", pady=(2, 0))
        ov = tk.BooleanVar(value=it.get("outline", False))
        c3 = tk.Checkbutton(cr2, text=T("Viền 1px"), variable=ov, command=lambda: (it.__setitem__("outline", ov.get()), m.push()))
        c3.pack(side="left", padx=(10, 6))
        Tip(c3, TIPS["outline"])
        au = tk.BooleanVar(value=it["auto"])
        c2 = tk.Checkbutton(cr2, text=T("Tự đảo trắng/đen"), variable=au, command=lambda: (it.__setitem__("auto", au.get()), m.push()))
        c2.pack(side="left")
        Tip(c2, TIPS["autoinv"])
        tk.Button(s.opts, text=T("Xóa logo"), command=lambda: (viz.pop("logo"), m.push(), s.redraw(), s._build_opts()) if in_viz else (m.remove(m.sel), s.redraw(), s._build_opts())).pack(anchor="e", pady=(4, 0))

    def _lyrics_opts(s, it):
        m = s.m
        tk.Label(s.opts, text=T("Kích thước: %d × %d ô (kéo góc vàng để thay đổi)") % (it["w"], it["h"]), fg="#666").pack(anchor="w")
        r = tk.Frame(s.opts)
        r.pack(fill="x")
        mv = tk.StringVar(value=it["mode"])
        for val, nm in (("sub", "Phụ đề"), ("scroll", "Cuộn lời")):
            tk.Radiobutton(r, text=T(nm), variable=mv, value=val,
                           command=lambda: (it.__setitem__("mode", mv.get()), m.push())).pack(side="left", padx=2)
        r = tk.Frame(s.opts)
        r.pack(fill="x")
        tk.Label(r, text=T("Cỡ chữ"), width=10, anchor="w").pack(side="left")
        sc = tk.Scale(r, from_=50, to=200, orient="horizontal", length=180,
                      command=lambda v: (it.__setitem__("scale", float(v) / 100.0), m.push()))
        sc.set(int(it["scale"] * 100))
        sc.pack(side="left")
        s._align_row(it, s.opts)
        r = tk.Frame(s.opts)
        r.pack(fill="x")

        def check(key, label, tip):
            v = tk.BooleanVar(value=it[key])
            c = tk.Checkbutton(r, text=T(label), variable=v, command=lambda: (it.__setitem__(key, v.get()), m.push()))
            c.pack(side="left")
            Tip(c, TIPS[tip])
        check("shadow", "Đổ bóng", "shadow")
        names = ["Lệch phải", "Tỏa đều"]
        cb = ttk.Combobox(r, values=names, state="readonly", width=9)
        cb.set(names[it["shstyle"] - 1])
        cb.pack(side="left", padx=(0, 6))
        cb.bind("<<ComboboxSelected>>", lambda e: (it.__setitem__("shstyle", names.index(cb.get()) + 1), m.push()))
        Tip(cb, TIPS["shstyle"])
        r = tk.Frame(s.opts)
        r.pack(fill="x")
        check("outline", "Viền 1px", "outline")
        check("auto", "Tự đảo trắng/đen", "autoinv")
        v = tk.BooleanVar(value=it["note"])
        tk.Checkbutton(s.opts, text=T("Chế độ phụ đề: hiện biểu tượng nốt nhạc khi không có lời"), variable=v,
                       command=lambda: (it.__setitem__("note", v.get()), m.push())).pack(anchor="w")
        tk.Button(s.opts, text=T("Xóa"), command=lambda: (m.remove(m.sel), s.redraw(), s._build_opts())).pack(side="right", pady=(4, 0))

    def _pad_row(s):
        pr = tk.Frame(s.opts)
        pr.pack(fill="x", pady=(4, 0))
        lp = tk.Label(pr, text="Padding", width=10, anchor="w")
        lp.pack(side="left")
        Tip(lp, TIPS["padding"])
        pc = ttk.Combobox(pr, values=["Tắt", "0", "1", "2", "3"], state="readonly", width=6)
        pc.set("Tắt" if s.app.P["padding"] < 0 else str(int(s.app.P["padding"])))
        pc.pack(side="left")
        Tip(pc, TIPS["padding"])

        def on_pad(e=None):
            s.app.P["padding"] = -1 if pc.get() == "Tắt" else int(pc.get())
        pc.bind("<<ComboboxSelected>>", on_pad)

    def _align_row(s, it, parent):
        r = tk.Frame(parent)
        r.pack(fill="x", pady=(4, 0))
        tk.Label(r, text=T("Canh lề"), width=10, anchor="w").pack(side="left")
        av = tk.IntVar(value=it.get("align", 1))
        for i, nm in enumerate((T("Trái"), T("Giữa"), T("Phải"))):
            tk.Radiobutton(r, text=nm, variable=av, value=i,
                           command=lambda: (it.__setitem__("align", av.get()), s.m.push(), s.redraw())).pack(side="left", padx=2)

    def _pick_logo(s, it):
        path = dialogs.open_file("logo", parent=s.top, title=T("Chọn logo"),
                                          filetypes=[(T("Ảnh"), "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), (T("Tất cả file"), "*.*")])
        if path:
            it["file"] = path
            s._commit(it)
            s._build_opts()

    def _later(s, it):
        if s._deb:
            s.top.after_cancel(s._deb)
        s._deb = s.top.after(250, lambda: s._commit(it))

    def _commit(s, it):
        s.m.rebuild(it)
        s.m.push()
        s.redraw()

    def close(s):
        if s._deb:
            try:
                s.top.after_cancel(s._deb)
            except tk.TclError:
                pass
        s.top.destroy()
        s.panel._ld = None


LOG_ENTRY_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} \[")
