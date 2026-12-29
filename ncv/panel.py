from . import dialogs
from .i18n import T
from .deps import glfw, tk, ttk, filedialog, messagebox, simpledialog
import json
import os
import re
import sys
import time
from .fonts import fix_fixed_font
from . import lyrics, templates, xfocus
from .playlist import PL_EXTS, read_playlist, write_playlist
from .assets import _file_b64, _write_asset, load_recent, push_recent, save_recent
from .core import APP_VERSION, SETTINGS, app_data_dir, log, log_error, log_exc
from .layout import DEFAULTS, SLIDERS, TIPS
from .ontop import can_set, set_on_top
from .media import ANIM_EXTS, MEDIA_EXTS, _glob
from .params import ASPECTS, PRESETS
from .player import eq_preset_name
from .system import SAVER_FPS, SAVER_RES
from .uiutil import fmt, hexcol
from .widgets import install_menu_fixes, close_menus, ColorDot, EllLabel, FlatBase, FlatScale, IconButton, MarqueeLabel, Tip, lb_set


class Panel:
    def __init__(s, app):
        from .dlg_playlist import make_reorderable
        s.app, s.drag, s.shown, s._ld, s._vd, s._hw, s._locked = app, False, None, None, None, None, False
        s._pd, s._lsig, s.cfg_name = None, (), ""
        s._bgm = None
        s._ctx, s._focused, s._pf_sig = None, True, None
        app.player.before_play = s._prepare_lyrics
        s._xstate = (None, None)
        xfocus.watch_windows_menus()
        s._qd = s._lgd = s._sd = s._ab = None
        s.video_prefs, s._as_t, s._as_sig = {}, 0.0, None
        r = s.root = tk.Tk(className="NCV")
        fix_fixed_font(r)
        if sys.platform != "win32":  # 'clam' is flatter than the Linux/macOS default; Windows keeps its native theme
            try:
                ttk.Style().theme_use("clam")
            except tk.TclError:
                pass
        r.title("NCV")
        r.protocol("WM_DELETE_WINDOW", lambda: app.request_quit("control window closed"))
        r.report_callback_exception = lambda t, v, tb: (log_error("Tk callback exception:\n" + "".join(__import__("traceback").format_exception(t, v, tb)).rstrip()),
                                                        sys.__excepthook__(t, v, tb))
        r.resizable(False, False)
        # thanh menu: File (chế độ nghe nhạc / tạo video, thoát) và Help
        mb = tk.Menu(r)
        s.loopv = tk.IntVar(r, value=0)
        install_menu_fixes(r)
        r.after(500, s._watch_focus)
        s.fm = tk.Menu(mb, tearoff=0)
        s.mode_var = tk.StringVar(value="listen")
        s.fm.add_radiobutton(label=T("Nghe nhạc"), variable=s.mode_var, accelerator="1", value="listen", command=lambda: s.set_mode("listen"))
        s.fm.add_radiobutton(label=T("Tạo video"), variable=s.mode_var, accelerator="2", value="video", command=lambda: s.set_mode("video"))
        s.fm.add_separator()
        s.fm.add_command(label=T("Thêm nhạc…"), accelerator="O", command=app.open_dialog)
        s.wpl_path = None  # .wpl đang mở/đã lưu của danh sách chờ hiện tại
        s.fm.add_command(label=T("Mở danh sách chờ…"), accelerator="Ctrl+Shift+O", command=s.open_wpl)
        s.fm.add_command(label=T("Lưu danh sách chờ"), accelerator="Ctrl+S", command=s.save_wpl)
        s._i_save = s.fm.index("end")
        s.fm.add_command(label=T("Lưu danh sách thành…"), accelerator="Ctrl+Shift+S", command=s.save_wpl_as)
        s._i_saveas = s.fm.index("end")
        s.fm.config(postcommand=s._wpl_menu_state)
        r.bind("<bracketleft>", lambda e: s.shift_lyrics(-0.1))
        r.bind("<bracketright>", lambda e: s.shift_lyrics(0.1))
        r.bind("<Control-O>", lambda e: s.open_wpl())
        r.bind("<Control-s>", lambda e: s.save_wpl())
        r.bind("<Control-S>", lambda e: s.save_wpl_as())
        s.fm.add_separator()
        s.fm.add_command(label=T("Thoát"), accelerator="⌘Q" if sys.platform == "darwin" else "Alt+F4", command=lambda: app.request_quit("File > Exit menu"))
        mb.add_cascade(label=T("Tệp tin"), menu=s.fm)
        s._build_playback(mb)
        s.em = tk.Menu(mb, tearoff=0)
        s.em.add_command(label=T("Tùy chỉnh bố cục…"), accelerator="B", command=s.open_layout)
        s.em.add_command(label=T("Equalizer…"), accelerator="E", command=s.open_eq)
        s.em.add_command(label=T("Quản lý danh sách phát…"), accelerator="Q", command=s.open_playlist_mgr)
        lm = tk.Menu(s.em, tearoff=0)
        lm.config(postcommand=lambda: s.fill_lyrics_menu(lm))
        s.em.add_cascade(label=T("Lời bài hát"), menu=lm)
        s.em.add_separator()
        s.em.add_command(label=T("Xuất thiết lập…"), accelerator="Ctrl+E", command=s.export_ncvp)
        s.em.add_command(label=T("Nhập thiết lập…"), accelerator="Ctrl+I", command=lambda: s.import_ncvp())
        s.rm = tk.Menu(s.em, tearoff=0)
        s.em.add_cascade(label=T("Thiết lập gần đây"), menu=s.rm)
        s.em.add_separator()
        s.em.add_command(label=T("Cài đặt…"), accelerator="S", command=s.open_settings)
        s.em.config(postcommand=s._edit_menu)
        mb.add_cascade(label=T("Chỉnh sửa"), menu=s.em)
        hm = tk.Menu(mb, tearoff=0)
        hm.add_command(label=T("Trợ giúp"), accelerator="F1", command=s.open_help)
        hm.add_command(label=T("Nhật ký trình chạy…"), accelerator="F2", command=s.open_log)
        hm.add_separator()
        hm.add_command(label=T("Giới thiệu"), accelerator="F3", command=s.open_about)
        mb.add_cascade(label=T("Trợ giúp"), menu=hm)
        r.config(menu=mb)
        r.bind("<F1>", lambda e: s.open_help())
        r.bind("<F2>", lambda e: s.open_log())
        r.bind("<F3>", lambda e: s.open_about())
        for ks, fn in (("e", s.export_ncvp), ("i", s.import_ncvp)):
            for k in (ks, ks.upper()):
                r.bind("<Control-%s>" % k, lambda e, fn=fn: fn())
        r.bind("<Command-q>" if sys.platform == "darwin" else "<Alt-F4>", lambda e: (app.request_quit("Quit shortcut"), "break")[1])
        # phím tắt giống cửa sổ visualizer (bỏ qua khi đang gõ chữ / chỉnh thanh trượt / chọn trong danh sách)
        for ks, gk, arrow in (("space", glfw.KEY_SPACE, False), ("Right", glfw.KEY_RIGHT, True), ("Left", glfw.KEY_LEFT, True),
                              ("n", glfw.KEY_N, False), ("p", glfw.KEY_P, False), ("l", glfw.KEY_L, False), ("o", glfw.KEY_O, False),
                              ("Escape", glfw.KEY_ESCAPE, False),
                              ("1", glfw.KEY_1, False), ("2", glfw.KEY_2, False), ("s", glfw.KEY_S, False), ("e", glfw.KEY_E, False),
                              ("b", glfw.KEY_B, False), ("q", glfw.KEY_Q, False), ("Up", glfw.KEY_UP, True), ("Down", glfw.KEY_DOWN, True)):
            r.bind("<Key-%s>" % ks, lambda e, gk=gk, arrow=arrow: s._hotkey(e, gk, arrow))
            if len(ks) == 1:
                r.bind("<%s>" % ks.upper(), lambda e, gk=gk: s._hotkey(e, gk, False))
        s.pbtns = []
        outer = tk.Frame(r, padx=8, pady=6)
        outer.pack()
        f = tk.Frame(outer)
        f.grid(row=0, column=0, sticky="n")
        rf = tk.Frame(outer)
        rf.grid(row=0, column=1, sticky="n", padx=(10, 0))
        s.name = MarqueeLabel(f, text=T("Chưa có nhạc"))
        s.name.pack(fill="x")
        s.seek = tk.Scale(f, from_=0, to=1, resolution=0.001, orient="horizontal", showvalue=0, length=330)
        s.seek.hover_knob = True
        s.seek.pack(fill="x")
        s._stip = None
        s.seek.bind("<Enter>", s._seek_tip, add="+")
        s.seek.bind("<Motion>", s._seek_tip, add="+")
        s.seek.bind("<Leave>", s._seek_tip_hide, add="+")
        s.seek.bind("<Destroy>", s._seek_tip_hide, add="+")
        s.seek.bind("<ButtonPress-1>", s._press)
        s.seek.bind("<B1-Motion>", s._move)
        s.seek.bind("<ButtonRelease-1>", s._release)
        s.time = tk.Label(f, text="0:00 / 0:00")
        s.time.pack()

        row = tk.Frame(f)
        row.pack(pady=3)
        pl = app.player
        for txt, cmd in ((T("Thêm nhạc"), app.open_dialog), ("prev", pl.prev), ("play", pl.toggle), ("next", pl.next),
                         ("-10s", lambda: pl.seek(pl.position() - 10)), ("+10s", lambda: pl.seek(pl.position() + 10))):
            if txt in ("prev", "play", "next"):  # vector icons instead of text glyphs
                b = IconButton(row, icon=txt, command=cmd)
                if txt == "play":
                    s.b_play = b
            else:
                b = tk.Button(row, text=txt, command=cmd, width=9 if len(txt) > 5 else 5)
            b.pack(side="left", padx=2)
            s.pbtns.append(b)
        s.b_loop = IconButton(row, icon="repeat0", command=s.cycle_repeat)
        s.b_loop.pack(side="left", padx=2)
        Tip(s.b_loop, T("Chế độ lặp (L): không lặp → lặp danh sách → lặp một bài"))

        row = tk.Frame(f)
        row.pack(fill="x")
        tk.Label(row, text=T("Âm lượng")).pack(side="left")
        s.vol_lbl = tk.Label(row, text="%d%%" % int(pl.vol * 100), width=5, anchor="w")
        v = tk.Scale(row, from_=0, to=100, orient="horizontal", showvalue=0, length=150,
                     command=lambda x: (pl.set_volume(float(x) / 100), s.vol_lbl.config(text="%d%%" % int(float(x)))))
        s.vol_sc = v
        v.set(int(pl.vol * 100))
        v.pack(side="left")
        s.vol_lbl.pack(side="left")
        s.btn_clear = tk.Button(row, text=T("Xóa hết"), command=s.clear_list)
        s.btn_clear.pack(side="right")

        s.lb = tk.Listbox(f, height=4, exportselection=False)
        s.lb.pack(fill="x", pady=3)
        s.lb.bind("<Button-2>" if sys.platform == "darwin" else "<Button-3>", lambda e: s.track_menu(s.lb, e))
        s.lb.bind("<Delete>", lambda e: s.lb.curselection() and s.remove_track(s.lb.curselection()[0]))
        s.lb.bind("<Double-Button-1>", lambda e: (not app.encoding) and s.lb.curselection() and pl.load(s.lb.curselection()[0]))
        make_reorderable(s.lb, s._main_move)

        # màu
        P = app.P
        cf = tk.LabelFrame(f, text=T("Màu"), padx=4, pady=4)
        cf.pack(fill="x", pady=3)
        s.sw = {}
        for i, (txt, key) in enumerate(((T("Hạt"), "color"), ("Glow", "glowColor"), (T("Nền"), "bg"))):
            b = tk.Button(cf, text=txt, width=8, command=lambda k=key: s.pick(k))
            b.grid(row=0, column=i * 2, padx=2)
            s.sw[key] = ColorDot(cf, color=hexcol(P[key]))
            s.sw[key].grid(row=0, column=i * 2 + 1, padx=(0, 6))
        s.gsame = tk.BooleanVar(value=P["glowSame"])
        cgs = tk.Checkbutton(cf, text=T("Glow theo hạt"), variable=s.gsame,
                             command=lambda: P.__setitem__("glowSame", s.gsame.get()))
        cgs.grid(row=1, column=0, columnspan=3, sticky="w")
        Tip(cgs, TIPS["glowSame"])
        s.preset = ttk.Combobox(cf, values=list(PRESETS) + ["Custom"], state="readonly", width=16)
        s.preset.set("Vàng")
        s.preset.grid(row=1, column=3, columnspan=3, sticky="e")
        s.preset.bind("<<ComboboxSelected>>", s._preset)
        s.imgv = tk.BooleanVar(value=False)
        tk.Checkbutton(cf, text=T("Ảnh nền"), variable=s.imgv, command=s._img_toggle).grid(row=2, column=0, columnspan=2, sticky="w")
        bf = tk.Frame(cf)
        bf.grid(row=2, column=2, columnspan=2, padx=2)
        tk.Button(bf, text=T("Chọn…"), command=s.pick_img).pack(side="left")
        s.b_tpl = tk.Button(bf, text=T("Mẫu") + " ▾", command=s.bg_menu)
        s.b_tpl.pack(side="left", padx=(2, 0))
        s.imgname = EllLabel(cf, text="", fg="#666", anchor="w", width=18)
        s.imgname.grid(row=2, column=4, columnspan=2, sticky="w")
        s.colv = tk.BooleanVar(value=P["bgUseColor"])
        ccv = tk.Checkbutton(cf, text=T("Phủ màu nền"), variable=s.colv,
                             command=lambda: P.__setitem__("bgUseColor", s.colv.get()))
        ccv.grid(row=3, column=0, columnspan=3, sticky="w")
        Tip(ccv, TIPS["bgUseColor"])
        lop = tk.Label(cf, text=T("Độ phủ"))
        lop.grid(row=3, column=3, columnspan=2, sticky="e")
        Tip(lop, TIPS["bgOpacity"])
        so = tk.Scale(cf, from_=0.0, to=1.0, resolution=0.05, orient="horizontal", showvalue=1, length=70,
                      command=lambda v: P.__setitem__("bgOpacity", float(v)))
        so.set(P["bgOpacity"])
        s.sc_bgop = so
        so.grid(row=3, column=5, sticky="w")

        xf = tk.LabelFrame(f, text=T("Hiển thị"), padx=4, pady=3)
        xf.pack(fill="x", pady=3)
        lax = tk.Label(xf, text=T("Trục xoay"))
        lax.grid(row=0, column=0)
        Tip(lax, TIPS["axis"])
        s.axis = ttk.Combobox(xf, values=["X", "Y", "Z"], state="readonly", width=3)
        Tip(s.axis, TIPS["axis"])
        s.axis.set("XYZ"[P["rotAxis"]])
        s.axis.grid(row=0, column=1, padx=(2, 10))
        s.axis.bind("<<ComboboxSelected>>", lambda e: P.__setitem__("rotAxis", "XYZ".index(s.axis.get())))
        ldr = tk.Label(xf, text=T("Chiều"))
        ldr.grid(row=0, column=2)
        Tip(ldr, TIPS["dir"])
        DIRS = ["Thuận (CW)", "Ngược (CCW)"]
        s.dir = ttk.Combobox(xf, values=DIRS, state="readonly", width=12)
        Tip(s.dir, TIPS["dir"])
        s.dir.set(DIRS[0 if P["rotDir"] > 0 else 1])
        s.dir.grid(row=0, column=3, padx=2)
        s.dir.bind("<<ComboboxSelected>>", lambda e: P.__setitem__("rotDir", 1 if s.dir.get() == DIRS[0] else -1))

        s.btn_layout = tk.Button(xf, text=T("Tùy chỉnh bố cục…"), command=s.open_layout)
        s.btn_layout.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        Tip(s.btn_layout, TIPS["layout"])

        s.top = tk.BooleanVar(value=False)

        def _toggle_top():
            if not set_on_top(glfw, app.win, s.top.get()):  # Wayland không hỗ trợ / KWin không phản hồi -> khóa ô tick
                s.top.set(False)
                ctop.config(state="disabled")
                Tip(ctop, T("Wayland không cho ứng dụng tự đặt chế độ này. Hãy nhấp chuột phải vào thanh tiêu đề cửa sổ visualizer và chọn \"Always on Top\"."))
        ctop = tk.Checkbutton(xf, text=T("Luôn ở trên cùng"), variable=s.top, command=_toggle_top)
        ctop.grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
        if can_set(glfw)[0]:  # X11/Windows: GLFW; KDE Wayland: KWin script
            Tip(ctop, TIPS["top"])
        else:  # Wayland không phải KDE (hoặc không có D-Bus): ứng dụng không tự đặt được
            ctop.config(state="disabled")
            Tip(ctop, T("Wayland không cho ứng dụng tự đặt chế độ này. Hãy nhấp chuột phải vào thanh tiêu đề cửa sổ visualizer và chọn \"Always on Top\"."))

        lbg = tk.Label(xf, text=T("Nền theo nhạc"))
        lbg.grid(row=4, column=0, columnspan=2, sticky="w")
        Tip(lbg, TIPS["bgm"])
        BGM = ["Tắt", "Light", "Dark"]
        s.bgm = ttk.Combobox(xf, values=BGM, state="readonly", width=12)
        Tip(s.bgm, TIPS["bgm"])
        s.bgm.set(BGM[int(P["bgPulse"])])
        s.bgm.grid(row=4, column=2, columnspan=2, sticky="w", padx=2, pady=2)
        s.bgm.bind("<<ComboboxSelected>>", lambda e: P.__setitem__("bgPulse", BGM.index(s.bgm.get())))
        lst = tk.Label(xf, text=T("Cường độ"))
        lst.grid(row=5, column=0, columnspan=2, sticky="w")
        Tip(lst, TIPS["bgStrength"])
        sb = tk.Scale(xf, from_=0.0, to=1.0, resolution=0.05, orient="horizontal", showvalue=1, length=190,
                      command=lambda v: P.__setitem__("bgStrength", float(v)))
        sb.set(P["bgStrength"])
        s.sc_bgstr = sb
        sb.grid(row=5, column=2, columnspan=2, sticky="w")
        s.tint = tk.BooleanVar(value=P["bgTintSync"])
        ctn = tk.Checkbutton(xf, text=T("Ám theo màu nền"), variable=s.tint,
                             command=lambda: P.__setitem__("bgTintSync", s.tint.get()))
        ctn.grid(row=6, column=0, columnspan=4, sticky="w")
        Tip(ctn, TIPS["tint"])
        s.bgsync = tk.BooleanVar(value=P["bgSync"])
        csy = tk.Checkbutton(xf, text=T("Đồng bộ nền động với nhạc"), variable=s.bgsync,
                             command=lambda: P.__setitem__("bgSync", s.bgsync.get()))
        csy.grid(row=7, column=0, columnspan=4, sticky="w")
        Tip(csy, TIPS["bgSync"])

        # hiệu ứng
        sf = tk.LabelFrame(rf, text=T("Hiệu ứng"), padx=4, pady=2)
        sf.pack(fill="both")
        s.sc = {}
        for i, (txt, key, lo, hi, step) in enumerate(SLIDERS):
            lb = tk.Label(sf, text=txt, anchor="w", width=18)
            lb.grid(row=i, column=0, sticky="w")
            sc = tk.Scale(sf, from_=lo, to=hi, resolution=step, orient="horizontal", length=200,
                          command=lambda v, k=key: P.__setitem__(k, float(v)))
            sc.set(P[key])
            sc.grid(row=i, column=1)
            s.sc[key] = sc
            Tip(lb, TIPS[key])
            Tip(sc, TIPS[key])

        # hiệu năng
        pf = tk.LabelFrame(rf, text=T("Hiệu năng"), padx=4, pady=3)
        pf.pack(fill="x", pady=(6, 0))
        lrs = tk.Label(pf, text=T("Độ phân giải"), anchor="w", width=18)
        lrs.grid(row=0, column=0, sticky="w")
        Tip(lrs, TIPS["res"])
        s.rs = ttk.Combobox(pf, values=["256", "380", "512", "760", "1024", "1280", "1920"], state="readonly", width=8)
        s.rs.set(str(app.rd.R))
        s.rs.grid(row=0, column=1, sticky="w")
        s.rs.bind("<<ComboboxSelected>>", lambda e: setattr(app, "req_size", int(s.rs.get())))  # GL chỉ đụng ở luồng render
        lfp = tk.Label(pf, text=T("FPS tối đa"), anchor="w", width=18)
        lfp.grid(row=1, column=0, sticky="w")
        Tip(lfp, TIPS["fps"])
        s.fps = ttk.Combobox(pf, values=["Tự động", "60", "45", "30", "24", "15"], state="readonly", width=8)
        s.fps.set("Tự động")
        s.fps.grid(row=1, column=1, sticky="w")
        s.fps.bind("<<ComboboxSelected>>", lambda e: P.__setitem__("fps", 0 if s.fps.get() == "Tự động" else int(s.fps.get())))

    # --- seek bar
    def _jump(s, e):
        w = max(s.seek.winfo_width() - 2 * FlatScale.M, 1)
        s.seek.set(min(max((e.x - FlatScale.M) / w, 0.0), 1.0) * float(s.seek.cget("to")))

    def _press(s, e):
        if s.app.encoding:
            return "break"
        s.drag = True
        s._jump(e)
        return "break"

    def _move(s, e):
        if s.app.encoding:
            return "break"
        s._jump(e)
        return "break"

    def _release(s, e):
        if s.app.encoding:
            s.drag = False
            return "break"
        s.app.player.seek(float(s.seek.get()))
        s.drag = False
        return "break"

    def _seek_tip(s, e):
        """Rê chuột trên thanh time: hiện mốc thời gian ngay phía trên con trỏ."""
        if s.app.encoding:
            s._seek_tip_hide()
            return
        w = max(s.seek.winfo_width() - 2 * FlatScale.M, 1)
        t = min(max((e.x - FlatScale.M) / w, 0.0), 1.0) * float(s.seek.cget("to"))
        txt = fmt(t, SETTINGS["precise_time"])
        if s._stip is None:
            tw = tk.Toplevel(s.root)
            tw.withdraw()
            tw.wm_overrideredirect(True)
            lb = tk.Label(tw, text=txt, bg="#ffffe0", fg="#000000", relief="solid", bd=1, padx=4)
            lb.pack()
            s._stip = (tw, lb)
        tw, lb = s._stip
        lb.config(text=txt)
        tw.update_idletasks()
        tw.geometry("+%d+%d" % (e.x_root - tw.winfo_reqwidth() // 2, e.y_root - tw.winfo_reqheight() - 14))
        tw.deiconify()

    def _seek_tip_hide(s, e=None):
        if s._stip is not None:
            try:
                s._stip[0].destroy()
            except tk.TclError:
                pass
            s._stip = None

    def set_repeat(s, mode):
        s.app.player.repeat = mode
        s.loopv.set(mode)
        s.b_loop.set_icon("repeat%d" % mode)

    def cycle_repeat(s):
        s.set_repeat((s.app.player.repeat + 1) % 3)

    def _playback_menu(s):
        m, state = s.pm, "disabled" if s.app.encoding else "normal"
        for i in range(m.index("end") + 1):
            if m.type(i) != "separator":
                m.entryconfig(i, state=state)

    def _build_playback(s, mb):
        pl = s.app.player
        m = s.pm = tk.Menu(mb, tearoff=0)
        m.add_command(label=T("Phát / Tạm dừng"), accelerator="Space", command=pl.toggle)
        m.add_command(label=T("Bài trước"), accelerator="P", command=pl.prev)
        m.add_command(label=T("Bài tiếp theo"), accelerator="N", command=pl.next)
        m.add_command(label=T("Tua lại 5 giây"), accelerator="←", command=lambda: pl.seek(pl.position() - 5))
        m.add_command(label=T("Tua tới 5 giây"), accelerator="→", command=lambda: pl.seek(pl.position() + 5))
        m.add_separator()
        for mode, text in enumerate(("Không lặp", "Lặp cả danh sách", "Lặp một bài")):
            m.add_radiobutton(label=T(text), variable=s.loopv, value=mode, command=lambda v=mode: s.set_repeat(v))
        m.add_separator()
        m.add_command(label=T("Tăng âm lượng"), accelerator="↑", command=lambda: s.vol_sc.set(s.vol_sc.get() + 5))
        m.add_command(label=T("Giảm âm lượng"), accelerator="↓", command=lambda: s.vol_sc.set(s.vol_sc.get() - 5))
        m.config(postcommand=s._playback_menu)
        mb.add_cascade(label=T("Phát lại"), menu=m)

    def bg_menu(s):
        """Menu mẫu hình nền, mở ngay dưới nút."""
        if s._bgm is not None:
            s._bgm.destroy()
        m = s._bgm = tk.Menu(s.root, tearoff=0)
        for name in templates.BUILTIN:
            m.add_command(label=T(name), command=lambda n=name: s.use_bg(templates.builtin_path(n)))
        mine = templates.user_templates()
        if mine:
            m.add_separator()
            for p in mine:
                m.add_command(label=os.path.basename(p), command=lambda p=p: s.use_bg(p))
        m.add_separator()
        m.add_command(label=T("Thêm file vào mẫu…"), command=s.add_bg_template)
        if mine:
            dm = tk.Menu(m, tearoff=0)
            for p in mine:
                dm.add_command(label=os.path.basename(p), command=lambda p=p: s.del_bg_template(p))
            m.add_cascade(label=T("Xóa mẫu của tôi"), menu=dm)
        b = s.b_tpl
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def use_bg(s, path):
        s.app.P["bgImgPath"] = path
        s.app.P["bgImg"] = True
        s.imgv.set(True)

    def add_bg_template(s):
        fs = dialogs.open_files("background", parent=s.root, title=T("Thêm file vào mẫu…"),
                                filetypes=[(T("Ảnh / GIF / Video"), "*.png *.jpg *.jpeg *.bmp *.webp " + _glob(ANIM_EXTS)), (T("Tất cả file"), "*.*")])
        try:
            added = [templates.add(f) for f in s.root.tk.splitlist(fs or ())]
        except OSError as e:
            log_exc("Could not add background template")
            messagebox.showerror("NCV", T("Không lưu được:\n%s") % e, parent=s.root)
            return
        if added:
            s.use_bg(added[-1])

    def del_bg_template(s, path):
        if not messagebox.askyesno("NCV", T("Xóa mẫu này khỏi danh sách? (File gốc của bạn không bị ảnh hưởng.)") + "\n" + os.path.basename(path), parent=s.root):
            return
        if s.app.P["bgImgPath"] == path:
            s.app.P["bgImgPath"], s.app.P["bgImg"] = "", False
            s.imgv.set(False)
        try:
            os.remove(path)
        except OSError:
            log_exc("Could not remove template: %s" % path)

    def shortcut(s, key, ctrl=False, shift=False):
        """Lệnh menu gọi bằng phím từ cửa sổ visualizer."""
        def mode(m):
            s.mode_var.set(m)
            s.set_mode(m)
        if ctrl:
            cmds = {glfw.KEY_O: s.open_wpl if shift else None, glfw.KEY_S: s.save_wpl_as if shift else s.save_wpl,
                    glfw.KEY_E: s.export_ncvp, glfw.KEY_I: s.import_ncvp}
        else:
            cmds = {glfw.KEY_1: lambda: mode("listen"), glfw.KEY_2: lambda: mode("video"), glfw.KEY_S: s.open_settings,
                    glfw.KEY_E: s.open_eq, glfw.KEY_B: s.open_layout, glfw.KEY_Q: s.open_playlist_mgr,
                    glfw.KEY_F1: s.open_help, glfw.KEY_F2: s.open_log, glfw.KEY_F3: s.open_about,
                    glfw.KEY_UP: lambda: s.vol_sc.set(s.vol_sc.get() + 5), glfw.KEY_DOWN: lambda: s.vol_sc.set(s.vol_sc.get() - 5)}
        fn = cmds.get(key)
        if fn:
            s.root.after(1, fn)  # không mở hộp thoại ngay trong callback của GLFW

    def _hotkey(s, e, gk, arrow):
        if e.state & 0x4:  # Ctrl+...: để cho các phím tắt menu
            return
        w = e.widget
        try:
            cls = w.winfo_class()
        except tk.TclError:
            return
        if cls in ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox") and gk != glfw.KEY_ESCAPE:
            return
        if arrow and cls in ("Scale", "TScale", "Listbox"):
            return
        if gk == glfw.KEY_SPACE and cls in ("Listbox", "Button", "TButton", "TCombobox"):
            return
        s.app.key_action(gk, glfw.PRESS)
        return "break"

    # ---------- chế độ nghe nhạc / tạo video, trợ giúp, khóa điều khiển khi dựng
    def set_mode(s, mode):
        from .dlg_video import VideoDialog
        log("Mode changed: %s" % mode)
        if mode == "video":
            if s._vd is None:
                s._vd = VideoDialog(s)
            else:
                s._vd.top.deiconify()
                s._vd.apply_defaults()
                s._vd._refresh_ff()
                s._vd._default_out()
            s._vd.top.lift()
        elif s._vd is not None:
            s._vd.top.withdraw()

    def open_help(s):
        from .dlg_help import HelpWindow
        if s._hw is not None:
            try:
                s._hw.top.lift()
                return
            except tk.TclError:
                s._hw = None
        s._hw = HelpWindow(s)

    def _apply_lock(s, locked):
        """Đang dựng video: vô hiệu mọi điều khiển trong cửa sổ này (kể cả menu chế độ) để tránh trường hợp đặc biệt.
        Thanh tiến độ bài hát (s.seek) giữ nguyên để hiển thị tiến độ, thao tác trên nó đã bị chặn."""
        if locked:  # đóng các bảng phụ đang mở
            close_menus(s.root)
            for name in ("_pd", "_sd"):
                d = getattr(s, name, None)
                if d is not None:
                    try:
                        getattr(d, "close", d.top.destroy)()
                    except tk.TclError:
                        pass
                    setattr(s, name, None)
            if s._ld is not None:
                try:
                    s._ld.close()
                except tk.TclError:
                    s._ld = None
            if s._qd is not None:
                try:
                    s._qd.close()
                except tk.TclError:
                    s._qd = None
            cd = getattr(s, "_cd", None)
            if cd is not None:
                try:
                    cd.ok()
                except tk.TclError:
                    s._cd = None

        def walk(w):
            for c in w.winfo_children():
                if c.winfo_class() == "Toplevel":  # các cửa sổ riêng (bố cục, bảng video, trợ giúp) không thuộc cửa sổ này
                    continue
                yield c
                yield from walk(c)
        for w in walk(s.root):
            if w is s.seek:
                continue
            cls = w.winfo_class()
            if isinstance(w, FlatBase) or cls in ("Button", "Checkbutton", "Radiobutton", "Scale", "Listbox", "Entry"):
                w.config(state="disabled" if locked else "normal")
            elif cls == "TCombobox":
                w.state(["disabled"] if locked else ["!disabled"])
        for i in (0, 1):
            s.fm.entryconfig(i, state="disabled" if locked else "normal")  # không đổi chế độ khi đang dựng

    def open_layout(s):
        from .dlg_layout import LayoutDialog
        if s.app.encoding:
            return
        if s._ld is not None:
            try:
                s._ld.top.lift()
                return
            except tk.TclError:
                s._ld = None
        s._ld = LayoutDialog(s)

    def pick_img(s):
        path = dialogs.open_file("background", parent=s.root, title=T("Chọn ảnh / GIF / video nền"),
                                          filetypes=[(T("Ảnh / GIF / Video"), "*.png *.jpg *.jpeg *.bmp *.webp " + _glob(ANIM_EXTS)), (T("Ảnh"), "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), (T("Video / GIF (nền động)"), _glob(ANIM_EXTS)), (T("Tất cả file"), "*.*")])
        if path:
            s.app.P["bgImgPath"] = path
            s.app.P["bgImg"] = True
            s.imgv.set(True)
        elif not s.app.P["bgImgPath"]:
            s.imgv.set(False)
            s.app.P["bgImg"] = False

    def _img_toggle(s):
        if s.imgv.get() and not s.app.P["bgImgPath"]:
            s.pick_img()  # chưa có ảnh -> mở hộp chọn ảnh luôn
        else:
            s.app.P["bgImg"] = s.imgv.get()

    def pick(s, key):
        from .dlg_color import ColorDialog
        if s.app.encoding:
            return
        if getattr(s, "_cd", None):  # đang mở bảng chọn màu -> đưa lên trên
            try:
                s._cd.top.lift()
                return
            except tk.TclError:
                s._cd = None

        def apply(rgb):
            s.set_color(key, rgb)
            if key == "glowColor":
                s.gsame.set(False)
                s.app.P["glowSame"] = False
        s._cd = ColorDialog(s.root, s.app.P[key], apply, lambda: setattr(s, "_cd", None))

    def set_color(s, key, rgb):
        s.app.P[key] = rgb
        s.sw[key].config(bg=hexcol(rgb))
        if s._ld is not None:
            try:
                s._ld.redraw()
            except tk.TclError:
                s._ld = None
        if key == "color" and s.app.P["glowSame"]:  # glow theo hạt: ô màu glow cũng đổi theo cho khớp
            s.app.P["glowColor"] = rgb
            s.sw["glowColor"].config(bg=hexcol(rgb))
        s.sync_color_preset()

    def apply_saver_lock(s, on):
        """Battery saver: show and lock the resolution/FPS boxes while the limits are forced."""
        if on == getattr(s, "_saver_locked", False):
            return
        s._saver_locked = on
        for cb in (s.rs, s.fps):
            cb.state(["disabled"] if on else ["!disabled"])
        if on:
            s.rs.set(T("%d (pin yếu)") % SAVER_RES)
            s.fps.set(T("%d (pin yếu)") % SAVER_FPS)
        else:
            s.rs.set(str(s.app._saver_prev or s.app.rd.R))
            s.fps.set("Tự động" if not s.app.P["fps"] else str(int(s.app.P["fps"])))

    # ---------- remember previous session (everything except the playlist)
    def _session_path(s):
        return os.path.join(app_data_dir(), "session.json")

    def _session_sig(s):
        pl = s.app.player
        return (s.app.P.ver, pl.eq_ver, round(pl.vol, 2), pl.repeat, tuple(sorted(s.video_prefs.items())))

    def _autosave(s):
        if not SETTINGS["remember_session"]:
            return
        t = time.monotonic()
        if t - s._as_t < 2.0:
            return
        s._as_t = t
        vd = s._vd
        if vd is not None:
            try:
                p = {"res": vd.res.get(), "fps": vd.fps.get(), "q": vd.q.get()}
                if vd._key() != "mjpeg":
                    p.update(vc=vd.vc.get(), ac=vd.ac.get(), ct=vd.ct.get())
                s.video_prefs = p
            except tk.TclError:
                pass
        sig = s._session_sig()
        if sig != s._as_sig:
            s._as_sig = sig
            s.save_session()

    def save_session(s):
        if not SETTINGS["remember_session"]:
            return
        try:
            d = s.build_preset(s.cfg_name, embed=False)
            pl = s.app.player
            d["session"] = {"volume": int(round(pl.vol * 100)), "repeat": pl.repeat, "cfg_name": s.cfg_name, "video": s.video_prefs}
            pth = s._session_path()
            with open(pth + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1, default=float)
            os.replace(pth + ".tmp", pth)
        except Exception:
            log_exc("Could not save session")

    def restore_session(s):
        if not SETTINGS["remember_session"]:
            return
        pth = s._session_path()
        if not os.path.isfile(pth):
            log("Remember-session is on but there is no previous session yet")
            return
        try:
            with open(pth, "r", encoding="utf-8") as f:
                d = json.load(f)
            s.apply_preset(d)
            se = d.get("session") or {}
            if "volume" in se:
                s.vol_sc.set(min(max(int(se["volume"]), 0), 100))
            mode = se.get("repeat", 2 if se.get("loop") else 0)  # phiên cũ: "loop" = lặp một bài
            s.set_repeat(mode if mode in (0, 1, 2) else 0)
            s.cfg_name = str(se.get("cfg_name", ""))
            if isinstance(se.get("video"), dict):
                s.video_prefs = se["video"]
            s.sync_ui((d.get("colors") or {}).get("preset"))
            log("Previous session restored")
        except Exception:
            log_exc("Could not restore previous session (file ignored)")
        s._as_sig = s._session_sig()

    def sync_color_preset(s, name=None):
        """Show the preset matching the current colors; "Custom" when none matches. name: saved preset name to restore."""
        P = s.app.P
        if name not in PRESETS and name != "Custom":
            name = "Custom"
            for k, (c, b) in PRESETS.items():
                if all(abs(x - y) < 0.004 for x, y in zip(P["color"], c)) and all(abs(x - y) < 0.004 for x, y in zip(P["bg"], b)):
                    name = k
                    break
        s.preset.set(name)

    def _preset(s, e):
        if s.preset.get() not in PRESETS:  # "Custom": keep the current colors
            return
        col, bg = PRESETS[s.preset.get()]
        s.set_color("color", col)
        s.set_color("bg", bg)

    # ---------- danh sách phát: xóa, đổi thứ tự, trình quản lý
    def clear_list(s):
        s.app.player.clear()
        s.wpl_path = None
        s.refresh_list()

    def apply_move(s, lb, i, j):
        """Đổi vị trí bài i -> j trong Player, cập nhật tại chỗ listbox đang thao tác."""
        if s.app.encoding or not s.app.player.move(i, j):
            return False
        txt = lb.get(i)
        lb.delete(i)
        lb.insert(j, txt)
        lb.selection_clear(0, "end")
        lb.selection_set(j)
        lb.activate(j)
        lb.see(j)
        return True

    def _main_move(s, i, j):
        if s.apply_move(s.lb, i, j):
            s._lsig = tuple(s.app.player.tracks)
            s.shown = s.app.player.cur  # tránh tick chọn lại bài đang phát đè lên mục đang kéo
            return True
        return False

    def open_eq(s):
        from .dlg_eq import EQDialog
        if s.app.encoding:
            return
        if s._qd is not None:
            try:
                s._qd.top.lift()
                return
            except tk.TclError:
                s._qd = None
        s._qd = EQDialog(s)

    def open_about(s):
        from .about import AboutDialog
        if s._ab is not None:
            try:
                s._ab.top.lift()
                return
            except tk.TclError:
                s._ab = None
        s._ab = AboutDialog(s)

    def open_settings(s):
        from .dlg_settings import SettingsDialog
        if s.app.encoding:
            return
        if s._sd is not None:
            try:
                s._sd.top.lift()
                return
            except tk.TclError:
                s._sd = None
        s._sd = SettingsDialog(s)

    def open_log(s):
        from .dlg_log import LogDialog
        if s._lgd is not None:
            try:
                s._lgd.top.lift()
                s._lgd.refresh()
                return
            except tk.TclError:
                s._lgd = None
        s._lgd = LogDialog(s)

    def open_playlist_mgr(s):
        from .dlg_playlist import PlaylistDialog
        if s.app.encoding:
            return
        if s._pd is not None:
            try:
                s._pd.top.lift()
                return
            except tk.TclError:
                s._pd = None
        s._pd = PlaylistDialog(s)

    # ---------- thiết lập .ncvp (JSON đổi đuôi)
    _COLOR_KEYS = ("color", "glowColor", "glowSame", "bg", "bgUseColor", "bgOpacity", "bgTintSync")
    _SKIP_KEYS = frozenset(_COLOR_KEYS) | {"layout", "aspect", "bgImg", "bgImgPath", "fps", "rotAngle"}

    def _edit_menu(s):
        s._recent_menu()
        st = "disabled" if s.app.encoding else "normal"
        # bố cục, EQ, danh sách, lời, nhập thiết lập, gần đây, cài đặt (xuất thiết lập không đổi gì nên để nguyên)
        for i in (0, 1, 2, 3, 6, 7, 9):
            s.em.entryconfig(i, state=st)

    def _recent_menu(s):
        s.rm.delete(0, "end")
        lst = load_recent()
        if not lst:
            s.rm.add_command(label=T("(Trống)"), state="disabled")
            return
        for x in lst:
            s.rm.add_command(label="%s  (%s)" % (x.get("name") or T("Thiết lập"), os.path.basename(x["path"])),
                             command=lambda p=x["path"]: s.import_ncvp(p))
        s.rm.add_separator()
        s.rm.add_command(label=T("Xóa danh sách"), command=lambda: save_recent([]))

    def build_preset(s, name="", embed=True):
        """Everything a preset holds (layout, colors, parameters, background, performance, EQ). embed=False keeps image paths only."""
        app, P = s.app, s.app.P
        ip = P["bgImgPath"]
        try:
            cpreset = s.preset.get()
        except tk.TclError:
            cpreset = "Custom"
        return {
            "version": APP_VERSION,
            "name": name,
            "aspect": P["aspect"],
            "layout": app.layout.dump(embed),
            "params": {k: v for k, v in P.items() if k not in s._SKIP_KEYS},
            "colors": dict({k: P[k] for k in s._COLOR_KEYS}, preset=cpreset),
            "bgImage": {"enabled": bool(P["bgImg"]), "name": os.path.basename(ip), "path": ip,
                        "data": _file_b64(ip) if embed and ip and os.path.isfile(ip) and os.path.getsize(ip) <= 60e6 else ""},
            "performance": {"resolution": int(s.app._saver_prev if s.app.saver and s.app._saver_prev else app.rd.R), "fps": int(P["fps"])},
            "eq": {"enabled": bool(app.player.eq_on), "preset": eq_preset_name(app.player.eq_gains),
                   "gains": [float(g) for g in app.player.eq_gains]},
        }

    def apply_preset(s, d):
        """Apply a preset dict to the app (raises on invalid data). Does not touch the playlist."""
        app, P = s.app, s.app.P
        if s._ld is not None:
            try:
                s._ld.close()
            except tk.TclError:
                s._ld = None
        if d.get("aspect") in ASPECTS:
            app.set_aspect(d["aspect"])
        col = d.get("colors") or {}
        par = dict(d.get("params") or {})
        par.update({k: v for k, v in col.items() if k in s._COLOR_KEYS})
        for k, v in par.items():
            if k not in DEFAULTS or k in ("layout", "aspect", "bgImg", "bgImgPath", "fps", "rotAngle"):
                continue
            ref = DEFAULTS[k]
            try:
                if isinstance(ref, bool):
                    v = bool(v)
                elif isinstance(ref, int):
                    v = int(v)
                elif isinstance(ref, float):
                    v = float(v)
                elif isinstance(ref, tuple):
                    v = tuple(float(x) for x in v)
                    if len(v) != len(ref):
                        continue
                else:
                    continue
            except (TypeError, ValueError):
                continue
            P[k] = v
        bi = d.get("bgImage") or {}
        if bi.get("data"):
            pth = _write_asset(bi["data"], bi.get("name", ""))
            if pth:
                P["bgImgPath"] = pth
        P["bgImg"] = bool(bi.get("enabled")) and bool(P["bgImgPath"])
        if isinstance(d.get("layout"), dict):
            app.layout.load(d["layout"])
        pf = d.get("performance") or {}
        if int(pf.get("resolution", 0)) in (256, 380, 512, 760, 1024, 1280, 1920):
            app.req_size = int(pf["resolution"])
        P["fps"] = max(0, int(pf.get("fps", P["fps"])))
        eq = d.get("eq")
        if isinstance(eq, dict) and isinstance(eq.get("gains"), list):
            if s._qd is not None:
                try:
                    s._qd.close()
                except tk.TclError:
                    s._qd = None
            app.player.set_eq(eq.get("enabled", True), [float(x) for x in eq["gains"]])

    def export_ncvp(s):
        app, P = s.app, s.app.P
        name = simpledialog.askstring(T("Xuất thiết lập"), T("Tên bố cục:"), initialvalue=s.cfg_name or T("Thiết lập của tôi"), parent=s.root)
        if name is None:
            return
        name = name.strip() or T("Thiết lập")
        safe = re.sub(r'[\\/:*?"<>|]+', "_", name)
        path = dialogs.save_file("preset", parent=s.root, title=T("Xuất thiết lập"), defaultextension=".ncvp", initialfile=safe,
                                            filetypes=[(T("Thiết lập NCV"), "*.ncvp")])
        if not path:
            return
        data = s.build_preset(name)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1, default=float)
        except OSError as e:
            log_exc("Could not save preset: %s" % path)
            messagebox.showerror("NCV", T("Không lưu được:\n%s") % e, parent=s.root)
            return
        s.cfg_name = name
        push_recent(path, name)
        log("Preset exported: %s (name='%s')" % (path, name))

    def import_ncvp(s, path=None):
        app = s.app
        if app.encoding:
            return
        if path is None:
            path = dialogs.open_file("preset", parent=s.root, title=T("Nhập thiết lập"),
                                              filetypes=[(T("Thiết lập NCV"), "*.ncvp"), (T("Tất cả file"), "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict) or not ("params" in d or "layout" in d):
                raise ValueError(T("Không phải file thiết lập NCV."))
        except Exception as e:
            log_exc("Could not read preset file: %s" % path)
            messagebox.showerror("NCV", T("Không đọc được file thiết lập:\n%s") % e, parent=s.root)
            if not os.path.isfile(path):  # file đã bị xóa/di chuyển -> bỏ khỏi danh sách gần đây
                save_recent([x for x in load_recent() if os.path.abspath(x["path"]) != os.path.abspath(path)])
            return
        try:
            major = int(str(d.get("version", "1.0")).split(".")[0])
        except ValueError:
            major = 1
        if major > 1 and not messagebox.askyesno("NCV", T("Thiết lập từ phiên bản mới hơn (%s), có thể thiếu vài tùy chọn.\nVẫn nhập?") % d.get("version"), parent=s.root):
            return
        P = app.P
        if s._ld is not None:  # đóng bảng bố cục để không giữ trạng thái cũ
            try:
                s._ld.close()
            except tk.TclError:
                s._ld = None
        try:
            s.apply_preset(d)
        except Exception as e:
            log_exc("Preset is invalid or could not be applied: %s" % path)
            messagebox.showerror("NCV", T("Thiết lập bị lỗi:\n%s") % e, parent=s.root)
            return
        s.cfg_name = str(d.get("name", ""))
        log("Preset imported: %s (name='%s', version=%s)" % (path, s.cfg_name, d.get("version")))
        s.sync_ui((d.get("colors") or {}).get("preset"))
        push_recent(path, s.cfg_name or os.path.splitext(os.path.basename(path))[0])

    def sync_ui(s, preset=None):
        """Đồng bộ các widget của bảng điều khiển theo P (sau khi nhập thiết lập)."""
        P = s.app.P
        for key, sc in s.sc.items():
            sc.set(P[key])
        for key in ("color", "glowColor", "bg"):
            s.sw[key].config(bg=hexcol(P[key]))
        s.gsame.set(P["glowSame"])
        s.colv.set(P["bgUseColor"])
        s.tint.set(P["bgTintSync"])
        s.bgsync.set(P["bgSync"])
        s.imgv.set(P["bgImg"])
        s.sc_bgop.set(P["bgOpacity"])
        s.sc_bgstr.set(P["bgStrength"])
        s.axis.set("XYZ"[int(P["rotAxis"]) % 3])
        s.dir.set("Thuận (CW)" if P["rotDir"] > 0 else "Ngược (CCW)")
        s.bgm.set(["Tắt", "Light", "Dark"][min(max(int(P["bgPulse"]), 0), 2)])
        s.fps.set("Tự động" if not P["fps"] else str(int(P["fps"])))
        s.rs.set(str(getattr(s.app, "req_size", None) or s.app.rd.R))
        s.sync_color_preset(preset)

    # ---------- danh sách chờ .wpl
    def _wpl_menu_state(s):
        busy = s.app.encoding
        st = "disabled" if busy else "normal"
        for i in (0, 1, s._i_save - 2, s._i_save - 1):  # chế độ, thêm nhạc, mở danh sách
            s.fm.entryconfig(i, state=st)
        has = bool(s.app.player.tracks) and not busy
        s.fm.entryconfig(s._i_save, state="normal" if (has and s.wpl_path) else "disabled")
        s.fm.entryconfig(s._i_saveas, state="normal" if has else "disabled")

    def fill_lyrics_menu(s, m, track=None):
        """Đổ các lựa chọn nguồn lời của 1 bài (mặc định: bài đang phát) vào submenu."""
        m.delete(0, "end")
        for w in m.winfo_children():
            w.destroy()
        pl = s.app.player
        track = track or (pl.tracks[pl.cur] if 0 <= pl.cur < len(pl.tracks) else None)
        if s.app.encoding:
            return
        if not track:
            m.add_command(label=T("Chưa có nhạc"), state="disabled")
            return
        cur = lyrics.get_source(track)
        own = cur not in ("auto", "folder", "embed", "off")
        var = m._var = tk.StringVar(m, value="file" if own else cur)

        def apply(src):
            lyrics.set_source(track, src)
            s.app.dirty = True

        def pick():
            p = dialogs.open_file("lyrics", parent=s.root, title=T("Chọn tệp lời bài hát"),
                                           filetypes=[(T("Lời bài hát"), _glob(lyrics.EXTS)), (T("Tất cả file"), "*.*")])
            if p:
                apply(p)
        for val, nm in (("auto", "Tự động"), ("folder", "Tệp lời cùng thư mục"), ("embed", "Lời nhúng trong tệp"), ("off", "Không hiển thị lời")):
            m.add_radiobutton(label=T(nm), variable=var, value=val, command=lambda v=val: apply(v))
        label = T("Chọn tệp lời…") + (" (%s)" % os.path.basename(cur) if own else "")
        m.add_radiobutton(label=label, variable=var, value="file", command=pick)
        m.add_separator()
        dm = tk.Menu(m, tearoff=0)
        for d in (-10.0, -5.0, -2.0, -1.0, -0.5, -0.1, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0):
            if d == 0.1:
                dm.add_separator()
            text = (T("Trễ %gs") if d > 0 else T("Sớm %gs")) % abs(d)
            dm.add_command(label=text, command=lambda d=d: s.shift_lyrics(d, track))
        dm.add_separator()
        dm.add_command(label=T("Nhập giá trị…"), command=lambda: s.ask_offset(track))
        dm.add_separator()
        dm.add_command(label=T("Đặt lại"), command=lambda: s.shift_lyrics(None, track))
        m.add_cascade(label=T("Hiệu chỉnh thời gian") + " (%+gs)" % lyrics.get_offset(track), menu=dm)
        rv = m._sync = tk.BooleanVar(m, value=lyrics.get_resync(track))
        m.add_checkbutton(label=T("Đồng bộ theo giọng hát"), variable=rv,
                          command=lambda: (lyrics.set_resync(track, rv.get()), setattr(s.app, "dirty", True)))

    def ask_offset(s, track):
        v = simpledialog.askfloat("NCV", T("Thời gian hiệu chỉnh (giây, số âm = lời hiện sớm hơn):"),
                                  initialvalue=lyrics.get_offset(track), minvalue=-600, maxvalue=600, parent=s.root)
        if v is not None:
            lyrics.set_offset(track, v)
            s.app.dirty = True

    def track_menu(s, lb, e):
        """Menu ngữ cảnh của một bài trong danh sách phát."""
        n = len(s.app.player.tracks)
        i = lb.nearest(e.y)
        if not 0 <= i < n:
            return
        lb.selection_clear(0, "end")
        lb.selection_set(i)
        lb.focus_set()
        close_menus(lb)
        if s._ctx is not None:
            s._ctx.destroy()
        m = s._ctx = tk.Menu(s.root, tearoff=0)
        busy = "disabled" if s.app.encoding else "normal"
        m.add_command(label=T("Phát"), state=busy, command=lambda: s.app.player.load(i))
        lm = tk.Menu(m, tearoff=0)
        s.fill_lyrics_menu(lm, s.app.player.tracks[i])
        m.add_cascade(label=T("Lời bài hát"), menu=lm, state=busy)
        m.add_separator()
        for text, j in (("Chuyển lên", i - 1), ("Chuyển xuống", i + 1), ("Đưa lên đầu", 0), ("Đưa xuống cuối", n - 1)):
            ok = busy == "normal" and 0 <= j < n and j != i
            m.add_command(label=T(text), state="normal" if ok else "disabled", command=lambda j=j: s.apply_move(lb, i, j))
        m.add_separator()
        m.add_command(label=T("Xóa khỏi danh sách"), state=busy, command=lambda: s.remove_track(i))
        m.tk_popup(e.x_root, e.y_root)  # giữ grab: nhấp ra ngoài sẽ đóng menu

    def remove_track(s, i):
        if s.app.encoding or not s.app.player.remove(i):
            return
        if not s.app.player.tracks:
            s.wpl_path = None
        s.refresh_list()
        s.app.dirty = True

    def _prepare_lyrics(s, track, length):
        """Gọi từ luồng nạp bài: chỉ đọc ảnh chụp bố cục, không đụng tới Tk."""
        if any(x[2]["type"] == "lyrics" for x in s.app.P["layout"].cells):
            lyrics.prepare(track)

    def _watch_focus(s):
        """Đóng menu khi chuyển sang app khác (Linux: menu đang giữ grab nên Tk không tự biết)."""
        try:
            base = s.root.winfo_id() & ~0x1FFFFF  # mọi cửa sổ Tk của app chung dải XID này
            state = tuple(None if w is None else (w & ~0x1FFFFF) == base for w in (xfocus.active_window(), xfocus.input_focus()))
            if any(old and new is False for old, new in zip(s._xstate, state)):
                close_menus(s.root)
            s._xstate = state
            s.root.after(150, s._watch_focus)
        except tk.TclError:
            pass

    def _background(s):
        """Gọi định kỳ: đóng menu khi mất focus, phân tích lời ngầm cho danh sách."""
        try:
            focused = bool(s.root.tk.call("focus"))
        except tk.TclError:
            focused = True
        if s._focused and not focused:
            close_menus(s.root)
        s._focused = focused
        pl = s.app.player
        has = any(x["type"] == "lyrics" for x in s.app.layout.cells.values())
        sig = (tuple(pl.tracks), pl.cur, has)
        if sig != s._pf_sig:
            s._pf_sig = sig
            c = max(pl.cur, 0)
            lyrics.prefetch(pl.tracks[c:] + pl.tracks[:c] if has else [])

    def shift_lyrics(s, d, track=None):
        """Tăng/giảm độ trễ lời (d=None: đặt lại)."""
        pl = s.app.player
        track = track or (pl.tracks[pl.cur] if 0 <= pl.cur < len(pl.tracks) else None)
        if track and not s.app.encoding:
            lyrics.set_offset(track, 0.0 if d is None else lyrics.get_offset(track) + d)
            s.app.dirty = True

    def open_wpl(s):
        if s.app.encoding:
            return
        path = dialogs.open_file("playlist", parent=s.root, title=T("Mở danh sách chờ"),
                                          filetypes=[(T("Danh sách phát"), _glob(PL_EXTS)), (T("Tất cả file"), "*.*")])
        if not path:
            return
        try:
            paths, total = read_playlist(path)
        except Exception as e:
            log_exc("Could not read playlist file: %s" % path)
            messagebox.showerror("NCV", T("Không đọc được danh sách phát:\n%s") % e, parent=s.root)
            return
        log("Opened playlist %s: %d valid, %d skipped (missing or unsupported)" % (path, len(paths), total - len(paths)),
            "INFO" if paths else "WARN")
        if not paths:
            messagebox.showinfo("NCV", T("Không có file nhạc hợp lệ trong danh sách này."), parent=s.root)
            return
        s.app.player.clear()
        s.app.player.add(paths)
        s.wpl_path = path
        s.refresh_list()

    def _write_wpl(s, path):
        try:
            write_playlist(path, s.app.player.tracks)
        except OSError as e:
            log_exc("Could not save playlist: %s" % path)
            messagebox.showerror("NCV", T("Không lưu được:\n%s") % e, parent=s.root)
            return False
        log("Saved playlist: %s (%d tracks)" % (path, len(s.app.player.tracks)))
        s.wpl_path = path
        s.root.title(T("NCV - Đã lưu danh sách chờ"))
        s.root.after(1500, lambda: s.root.title("NCV"))
        return True

    def save_wpl(s):
        if not s.app.player.tracks:
            return
        if s.wpl_path:
            s._write_wpl(s.wpl_path)
        else:
            s.save_wpl_as()

    def save_wpl_as(s):
        if not s.app.player.tracks:
            return
        path = dialogs.save_file("playlist", parent=s.root, title=T("Lưu danh sách chờ"), defaultextension=".m3u8",
                                            filetypes=[("M3U8", "*.m3u8"), ("M3U", "*.m3u"), ("Windows Media Playlist", "*.wpl")])
        if path:
            s._write_wpl(path)

    def refresh_list(s):
        lb_set(s.lb, [os.path.basename(p) for p in s.app.player.tracks])
        s.shown = None
        s._lsig = tuple(s.app.player.tracks)

    def tick(s):
        pl = s.app.player
        s._background()
        s.app.update_saver()
        s._autosave()
        s.b_play.set_icon("pause" if pl.playing else "play")
        if tuple(pl.tracks) != s._lsig:
            s.refresh_list()
        if s._pd is not None:
            try:
                s._pd.sync()
            except tk.TclError:
                s._pd = None
        if s.shown != pl.cur:
            s.shown = pl.cur
            s.lb.selection_clear(0, "end")
            if pl.cur >= 0:
                s.lb.selection_set(pl.cur)
                s.lb.see(pl.cur)
        name = pl.err or (T("Đang nạp: %s") % os.path.basename(pl.tracks[pl.cur]) if pl.loading and pl.cur >= 0 else None) or (os.path.basename(pl.tracks[pl.cur]) if pl.cur >= 0 else T("Chưa có nhạc"))
        if s.name.text != name:
            s.name.set_text(name)
        if float(s.seek.cget("to")) != max(pl.length, 1.0):
            s.seek.config(to=max(pl.length, 1.0))
        pos = pl.position()
        if not s.drag:
            s.seek.set(pos)
        pm = SETTINGS["precise_time"]
        s.time.config(text="%s / %s" % (fmt(s.seek.get() if s.drag else pos, pm), fmt(pl.length, pm)))
        enc = s.app.encoding
        if enc != s._locked:
            s._locked = enc
            s._apply_lock(enc)
        j = s.app.enc
        if j is not None and j.state in ("done", "error", "cancel") and not getattr(j, "_restored", False):
            j._restored = True  # dựng xong: đưa trình phát về lại bài/đầu bài ban đầu (tạm dừng)
            s.app.player.load(j.restore_idx, play=False)
        if s._vd is not None:
            try:
                s._vd.tick()
            except tk.TclError:
                s._vd = None
        if s.imgv.get() != bool(s.app.P["bgImg"]):  # luồng render có thể tự tắt khi ảnh lỗi
            s.imgv.set(bool(s.app.P["bgImg"]))
        ip = s.app.P["bgImgPath"]
        txt = s.app.img_err or (os.path.basename(ip) if ip else "")
        if s.imgname.full != txt:
            s.imgname.set_full(txt)
