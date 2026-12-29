from . import dialogs
from .i18n import T
from .deps import glfw, tk, ttk, filedialog, messagebox
import os
import sys
import threading
import time
from .core import SETTINGS, log, open_path, vid_snapshot
from .ffenc import CONT_AUDIO, QUALITY, _CAPS, audio_args, ff_encoders, ffmpeg_works, video_args, video_size
from .layout import TIPS
from .media import native_ffmpeg
from .params import ASPECTS
from .uiutil import fmt
from .widgets import QuietTop, Tip, codec_tip, engine_tip


class VideoDialog:
    """Bảng tạo video: tùy chọn xuất, bộ mã hóa, codec và Start / Pause / Stop encode."""
    ENGINES = ["Native FFmpeg", "Extend FFmpeg", "Native MJPEG (AVI)"]
    KEYS = ["native", "extend", "mjpeg"]
    VC, CT = ["H.264", "AV1"], ["MP4", "MKV"]

    def __init__(s, panel):
        s.panel, s.app = panel, panel.app
        s.last_out, s.last_done, s.ext_cmd = "", "", None
        s._busy, s._prev, s._pending = False, 0, 0
        s.has = {"h264": True, "av1": True, "mp3": True, "ogg": True}
        s.vc_now = list(s.VC)
        pf = panel.video_prefs if SETTINGS["remember_session"] else {}
        ct0 = pf.get("ct") if pf.get("ct") in s.CT else SETTINGS["vid_container"]
        vc0 = pf.get("vc") if pf.get("vc") in s.VC else SETTINGS["vid_vcodec"]
        ac0 = pf.get("ac") if pf.get("ac") in CONT_AUDIO[ct0.lower()] else (SETTINGS["vid_acodec"] if SETTINGS["vid_acodec"] in CONT_AUDIO[ct0.lower()] else CONT_AUDIO[ct0.lower()][0])
        s.native = native_ffmpeg() is not None  # Native = chỉ imageio-ffmpeg (mọi nền tảng); FFmpeg cài trên máy thuộc về Extend
        s.top = t = QuietTop(panel.root)
        t.title(T("Tạo video"))
        t.resizable(False, False)
        t.transient(panel.root)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 80, panel.root.winfo_rooty() + 80))
        t.protocol("WM_DELETE_WINDOW", s.close)
        body = tk.Frame(t, padx=10, pady=8)
        body.pack(fill="x")
        opt = tk.LabelFrame(body, text=T("Tùy chọn"), padx=6, pady=4)
        opt.pack(fill="x")
        s.scope = tk.StringVar(value="single")
        sr = tk.Frame(opt)
        sr.pack(fill="x")
        tk.Label(sr, text=T("Phạm vi"), width=12, anchor="w").pack(side="left")
        s.w_scope = [tk.Radiobutton(sr, text=T("Bài hiện tại"), variable=s.scope, value="single", command=s._default_out),
                     tk.Radiobutton(sr, text=T("Cả playlist"), variable=s.scope, value="playlist", command=s._default_out)]
        for w in s.w_scope:
            w.pack(side="left", padx=2)
        Tip(sr, TIPS["vscope"])
        row = tk.Frame(opt)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=T("Độ phân giải"), width=12, anchor="w").pack(side="left")
        s.res = ttk.Combobox(row, values=["720p", "1080p", "1440p"], state="readonly", width=7)
        s.res.set(pf.get("res") if pf.get("res") in ("720p", "1080p", "1440p") else "1080p")
        s.res.pack(side="left")
        s.res.bind("<<ComboboxSelected>>", lambda e: s._info())
        tk.Label(row, text="FPS").pack(side="left", padx=(12, 2))
        s.fps = ttk.Combobox(row, values=["24", "30", "60"], state="readonly", width=4)
        s.fps.set(pf.get("fps") if pf.get("fps") in ("24", "30", "60") else "30")
        s.fps.pack(side="left")
        tk.Label(row, text=T("Chất lượng")).pack(side="left", padx=(12, 2))
        s.q = ttk.Combobox(row, values=QUALITY, state="readonly", width=10)
        s.q.set(pf.get("q") if pf.get("q") in QUALITY else "Cao")
        s.q.pack(side="left")
        Tip(s.q, TIPS["vq"])
        s.info = tk.Label(opt, text="", fg="#666", anchor="w")
        s.info.pack(fill="x")
        orow = tk.Frame(opt)
        orow.pack(fill="x", pady=2)
        tk.Label(orow, text=T("Lưu vào"), width=12, anchor="w").pack(side="left")
        s.out = tk.StringVar()
        s.e_out = tk.Entry(orow, textvariable=s.out, width=34)
        s.e_out.pack(side="left")
        s.b_out = tk.Button(orow, text=T("Chọn…"), command=s._pick_out)
        s.b_out.pack(side="left", padx=4)
        erow = tk.Frame(opt)
        erow.pack(fill="x", pady=(2, 0))
        le = tk.Label(erow, text=T("Bộ mã hóa"), width=12, anchor="w")
        le.pack(side="left")
        Tip(le, TIPS["veng"])
        vals = list(s.ENGINES)
        if not s.native:
            vals[0] = T("Native FFmpeg (thiếu thư viện)")
        s.eng = ttk.Combobox(erow, values=vals, state="readonly", width=26)
        s.use_mjpeg = SETTINGS["vid_engine"] == "mjpeg" or (not s.native and SETTINGS["vid_engine"] != "extend")
        s.want_ext = SETTINGS["vid_engine"] == "extend" and not s.use_mjpeg  # bộ mã hóa mặc định trong Cài đặt là Extend FFmpeg
        s.eng.current(2 if s.use_mjpeg else 0)
        s.eng.pack(side="left")
        Tip(s.eng, lambda: engine_tip(s._key()))
        s.eng.bind("<<ComboboxSelected>>", lambda e: s._on_engine())
        s.b_browse = tk.Button(erow, text="...", width=3, command=s._browse_ext)  # chỉ hiện khi chọn Extend FFmpeg
        Tip(s.b_browse, TIPS["vbrowse"])
        s.eng_info = tk.Label(opt, text="", fg="#666", anchor="w")
        s.eng_info.pack(fill="x")

        cf = tk.LabelFrame(body, text="Codec", padx=6, pady=4)
        cf.pack(fill="x", pady=(6, 0))
        crow = tk.Frame(cf)
        crow.pack(fill="x")
        tk.Label(crow, text="Video").pack(side="left")
        s.vc = ttk.Combobox(crow, values=s.VC, state="readonly", width=8)
        s.vc.set(vc0)
        s.vc.pack(side="left", padx=(4, 14))
        Tip(s.vc, lambda: codec_tip("video", s._key() == "mjpeg", s.ct.get(), vc_avail=s.vc_now))
        tk.Label(crow, text="Audio").pack(side="left")
        s.ac = ttk.Combobox(crow, values=CONT_AUDIO[ct0.lower()], state="readonly", width=8)
        s.ac.set(ac0)
        s.ac.pack(side="left", padx=(4, 14))
        Tip(s.ac, lambda: codec_tip("audio", s._key() == "mjpeg", s.ct.get(), ac_ok=s._aud_ok))
        tk.Label(crow, text=T("Định dạng")).pack(side="left")
        s.ct = ttk.Combobox(crow, values=s.CT, state="readonly", width=6)
        s.ct.set(ct0)
        s.ct.pack(side="left", padx=4)
        Tip(s.ct, lambda: codec_tip("container", s._key() == "mjpeg", s.ct.get()))
        s.ct.bind("<<ComboboxSelected>>", lambda e: s._on_container())
        s._saved = (vc0, ac0, ct0)

        bt = tk.Frame(body)
        bt.pack(fill="x", pady=(8, 0))
        s.b_start = tk.Button(bt, text="Start encode", width=14, command=s.start)
        s.b_start.pack(side="left")
        s.b_pause = tk.Button(bt, text="Pause encode", width=14, command=s.pause, state="disabled")
        s.b_pause.pack(side="left", padx=6)
        s.b_stop = tk.Button(bt, text="Stop encode", width=14, command=s.stop, state="disabled")
        s.b_stop.pack(side="left")
        s.pb = ttk.Progressbar(body, maximum=100, length=440)
        s.pb.pack(fill="x", pady=(8, 2))
        s.status = tk.Label(body, text=T("Sẵn sàng."), anchor="w", justify="left", wraplength=460)
        s.status.pack(fill="x")
        s.b_open = tk.Button(body, text=T("Mở thư mục"), command=s._open_dir)
        s._locked = None
        if s.use_mjpeg:
            s._prev = 2
        s._codec_ui()
        s._vid_snap = vid_snapshot()
        s._default_out()
        if s.want_ext:
            s._prev = 0 if s.native else 2
            s.eng.current(1)
            s._pending = 1
            s.top.after(50, s._resolve_ext)  # kiểm tra FFmpeg trên máy ở nền; thất bại thì quay về lựa chọn trước
        elif s.native and not s.use_mjpeg:  # đọc khả năng của FFmpeg đi kèm ở nền (lần chạy đầu trên Windows có thể chậm do quét virus)
            p0 = native_ffmpeg()
            s._verify(p0, lambda ok, caps: s._engine_done(0, p0, ok, caps, T("Native FFmpeg không chạy được.")) if ok else None)

    # ---------- bộ mã hóa + codec
    def _key(s):
        return s.KEYS[s.eng.current()]

    def _bg(s, fn, cb):
        """Chạy fn ở luồng nền, xong thì gọi cb(kết quả, lỗi) ở luồng giao diện (không làm treo cửa sổ khi ffmpeg chạy chậm)."""
        box = {}

        def work():
            try:
                box["r"] = fn()
            except Exception as e:
                box["e"] = e
            box["done"] = True
        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                if not box.get("done"):
                    s.top.after(60, poll)
                else:
                    cb(box.get("r"), box.get("e"))
            except tk.TclError:
                pass
        s.top.after(60, poll)

    def _set_busy(s, busy, msg=""):
        s._busy = busy
        s.eng.state(["disabled"] if busy else ["!disabled"])
        s.b_browse.config(state="disabled" if busy else "normal")
        if busy:
            s.eng_info.config(text=msg, fg="#666")  # đang kiểm tra: xám
            s.b_start.config(state="disabled")

    def _verify(s, path, then):
        """Chạy thử ffmpeg + đọc danh sách bộ mã hóa (ở nền), rồi gọi then(ok, caps)."""
        s._set_busy(True, T("Đang kiểm tra FFmpeg…"))
        log("Checking FFmpeg: %s" % path)

        def fn():
            ok = ffmpeg_works(path)
            return ok, (ff_encoders(path) if ok else set())

        def cb(r, e):
            s._set_busy(False)
            ok, caps = r if r else (False, set())
            log("FFmpeg check result: ok=%s, %d encoders" % (ok, len(caps)), "INFO" if ok else "WARN")
            then(ok, caps)
        s._bg(fn, cb)

    def _on_engine(s):
        if s._busy:  # đang kiểm tra: bỏ qua, giữ lựa chọn đang được kiểm tra
            s.eng.current(s._pending)
            return
        s._pending = s.eng.current()
        k = s._key()
        log("Encoder selection changed: %s" % k)
        if k == "mjpeg":
            s._prev = 2
            s._codec_ui()
        elif k == "native":
            if not s.native:
                messagebox.showwarning(T("Tạo video"), T("Thiếu thư viện imageio-ffmpeg nên không dùng được Native FFmpeg."), parent=s.top)
                s.eng.current(2)
                s._prev = 2
                s._codec_ui()
                return
            path = native_ffmpeg()
            s._verify(path, lambda ok, caps: s._engine_done(0, path, ok, caps, T("Native FFmpeg không chạy được.")))
        else:
            s._resolve_ext()

    def _engine_done(s, idx, cmd, ok, caps, errmsg):
        if ok and s._apply_caps(caps):
            s._prev = idx
            if idx == 1:
                s.ext_cmd = cmd
            s._codec_ui()
            return
        if errmsg and not ok:
            messagebox.showerror(T("Tạo video"), errmsg, parent=s.top)
        s.eng.current(s._prev)  # thất bại: quay về lựa chọn trước
        s._codec_ui()

    def _resolve_ext(s):
        """Extend FFmpeg: thử lệnh 'ffmpeg' trước. Windows: nếu không được (thường do thiếu PATH) thì hỏi vị trí ffmpeg.exe.
        Linux/macOS: chỉ thử lệnh, không có thì báo chưa cài. Mọi lần chạy thử đều ở luồng nền."""
        first = s.ext_cmd or SETTINGS["ffmpeg_path"] or "ffmpeg"  # ưu tiên file đã chọn trong Cài đặt

        def after_first(ok, caps):
            if ok:
                s._engine_done(1, first, True, caps, "")
                return
            s.ext_cmd = None
            if sys.platform == "win32":
                path = dialogs.open_file("ffmpeg", parent=s.top, title=T("Chọn ffmpeg.exe"),
                                                  filetypes=[("ffmpeg", "ffmpeg.exe"), (T("Tất cả file"), "*.*")])
                if not path:
                    s._engine_done(1, None, False, set(), T("Chưa chọn ffmpeg.exe."))
                    return
                s._verify(path, lambda ok2, caps2: s._engine_done(1, path, ok2, caps2, T("Không chạy được ffmpeg đã chọn.")))
            else:
                s._engine_done(1, None, False, set(), T("Chưa có ffmpeg trên máy.\nCài bằng trình quản lý gói (ví dụ: sudo apt install ffmpeg)."))
        s._verify(first, after_first)

    def _browse_ext(s):
        """Chọn lại vị trí ffmpeg (đổi sang bản cài khác mà không cần khởi động lại app)."""
        if s._busy or s.app.encoding:
            return
        path = dialogs.open_file("ffmpeg", parent=s.top, title=T("Chọn ffmpeg"),
                                          filetypes=[("ffmpeg", "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg*"), (T("Tất cả file"), "*.*")])
        if path:
            s._pending = 1
            s._verify(path, lambda ok, caps: s._engine_done(1, path, ok, caps, T("Không chạy được ffmpeg đã chọn.")))

    def _ffpath(s):
        k = s._key()
        return native_ffmpeg() if k == "native" else (s.ext_cmd if k == "extend" else None)

    def _apply_caps(s, caps):
        """Cập nhật danh sách codec theo đúng những gì bản FFmpeg này mã hóa được. False nếu không có codec video nào dùng được."""
        s.has = {"h264": "libx264" in caps, "av1": bool(caps & {"libsvtav1", "librav1e", "libaom-av1"}),
                 "mp3": "libmp3lame" in caps, "ogg": "libvorbis" in caps}
        s.vc_now = [n for n, k in (("H.264", "h264"), ("AV1", "av1")) if s.has[k]]
        if not s.vc_now:
            messagebox.showerror(T("Tạo video"), T("FFmpeg này không có bộ mã hóa H.264 hay AV1."), parent=s.top)
            return False
        return True

    def _aud_ok(s, a):
        return a == "WAV" or s.has.get(a.lower(), True)

    def _codec_ui(s):
        """Cập nhật bảng codec theo bộ mã hóa: MJPEG chỉ có AVI + PCM nên khóa các ô codec."""
        k = s._key()
        if k == "mjpeg":
            if not getattr(s, "_mj", False):
                s._saved = (s.vc.get(), s.ac.get(), s.ct.get())
            s._mj = True
            for cb, v in ((s.vc, "MJPEG"), (s.ac, "PCM (WAV)"), (s.ct, "AVI")):
                cb.config(values=[v])
                cb.set(v)
                cb.state(["disabled"])
            s.eng_info.config(text=T("MJPEG đi kèm"), fg="#060")
            s.b_browse.pack_forget()
        else:
            if getattr(s, "_mj", False):
                s._mj = False
                s.ct.config(values=s.CT)
                s.vc.set(s._saved[0])
                s.ct.set(s._saved[2])
                s.ac.set(s._saved[1])
            s.vc.config(values=s.vc_now)
            if s.vc.get() not in s.vc_now:
                s.vc.set(s.vc_now[0])
            for cb in (s.vc, s.ac, s.ct):
                cb.state(["!disabled"])
            s._on_container(keep=True)
            s.eng_info.config(text=(s._ff_label() if k == "native" else T("FFmpeg trên máy: %s") % s.ext_cmd), fg="#060")
            if k == "extend" and sys.platform == "win32":  # Linux/macOS: Extend chỉ tìm 'ffmpeg' trong PATH, không có file để chọn
                s.b_browse.pack(side="left", padx=4)
            else:
                s.b_browse.pack_forget()
        s._sync_ext()
        s._info()

    def apply_defaults(s):
        """Edit > Cài đặt changed the default encoder/codecs. This dialog is built once and only hidden afterwards, so adopt them here."""
        snap = vid_snapshot()
        if snap == s._vid_snap or s.app.encoding or s._busy:
            return
        s._vid_snap = snap
        ct0 = SETTINGS["vid_container"]
        vc0 = SETTINGS["vid_vcodec"]
        allowed = CONT_AUDIO[ct0.lower()]
        ac0 = SETTINGS["vid_acodec"] if SETTINGS["vid_acodec"] in allowed else allowed[0]
        want = SETTINGS["vid_engine"]
        want_mj = want == "mjpeg" or (not s.native and want != "extend")
        log("Video dialog adopts new defaults: engine=%s codecs=%s/%s/%s" % ("mjpeg" if want_mj else "ffmpeg", vc0, ac0, ct0))
        if want_mj:
            if s._key() != "mjpeg":
                s.eng.current(2)
                s._pending = s._prev = 2
                s._codec_ui()
        elif s._key() != ("extend" if want == "extend" else "native"):
            s._saved = (vc0, ac0, ct0)  # _codec_ui restores these once FFmpeg has been verified in the background
            s.eng.current(1 if want == "extend" else 0)
            s._on_engine()
            return
        else:
            if vc0 in s.vc_now:
                s.vc.set(vc0)
            s.ct.set(ct0)
            s._on_container()
            if ac0 in s.ac.cget("values"):
                s.ac.set(ac0)
        s._saved = (vc0, ac0, ct0)

    def _ff_label(s):
        return T("FFmpeg đi kèm (imageio-ffmpeg)")

    def _on_container(s, keep=False):
        c = s.ct.get().lower()
        allowed = [a for a in CONT_AUDIO[c] if s._aud_ok(a)]
        if not allowed:  # vd. MP4 cần MP3 mà FFmpeg này không có -> chuyển sang MKV (luôn có WAV)
            s.ct.set("MKV")
            allowed = [a for a in CONT_AUDIO["mkv"] if s._aud_ok(a)]
        s.ac.config(values=allowed)
        if s.ac.get() not in allowed:
            s.ac.set(allowed[0])
        s._sync_ext()

    def _sync_ext(s):
        ext = ".avi" if s._key() == "mjpeg" else "." + s.ct.get().lower()
        cur = s.out.get().strip()
        if cur:
            base = os.path.splitext(cur)[0]
            s.out.set(base + ext)
            if cur == s.last_out:
                s.last_out = base + ext

    def _refresh_ff(s):
        s._info()

    # ---------- tiện ích
    def _ratio(s):
        a = ASPECTS.get(s.app.P["aspect"])
        if a:
            return a[0] / float(a[1])
        try:
            w, h = glfw.get_window_size(s.app.win)
            return w / float(max(h, 1))
        except Exception:
            return 1.0

    def _size(s):
        return video_size(s._ratio(), int(s.res.get()[:-1]))

    def _info(s):
        w, h = s._size()
        s.info.config(text=T("Video %dx%d · %s fps · render nội bộ 760") % (w, h, s.fps.get()))

    def _default_out(s):
        pl = s.app.player
        if not pl.tracks:
            return
        ext = ".avi" if s._key() == "mjpeg" else "." + s.ct.get().lower()
        if s.scope.get() == "playlist":
            base = os.path.join(os.path.dirname(pl.tracks[0]), "playlist")
        else:
            base = os.path.splitext(pl.tracks[pl.cur if pl.cur >= 0 else 0])[0]
        if s.out.get() == "" or s.out.get() == s.last_out:
            s.last_out = base + ext
            s.out.set(s.last_out)

    def _pick_out(s):
        ext = ".avi" if s._key() == "mjpeg" else "." + s.ct.get().lower()
        path = dialogs.save_file("video", parent=s.top, title=T("Lưu video"), defaultextension=ext,
                                            initialfile=os.path.basename(s.out.get()),
                                            filetypes=[(ext[1:].upper(), "*" + ext)])
        if path:
            s.out.set(os.path.splitext(path)[0] + ext)  # đuôi file luôn khớp định dạng đã chọn

    def _open_dir(s):
        d = os.path.dirname(os.path.abspath(s.last_done or s.out.get()))
        if not open_path(d):
            messagebox.showinfo(T("Tạo video"), T("Không mở được trình quản lý file. Thư mục chứa video:\n%s") % d, parent=s.top)

    # ---------- điều khiển
    def start(s):
        app, pl = s.app, s.app.player
        if app.encoding:
            return
        if not pl.tracks:
            s.status.config(text=T("Chưa có nhạc. Hãy thêm nhạc trước khi dựng."), fg="#c00")
            return
        k = s._key()
        ffpath, vargs_ok = None, True
        if k != "mjpeg":
            ffpath = s._ffpath()
            if not ffpath or ffpath not in _CAPS:
                s.status.config(text=T("Chưa kiểm tra xong FFmpeg. Chọn lại bộ mã hóa hoặc dùng Native MJPEG (AVI)."), fg="#c00")
                return
            try:  # kiểm tra trước: bản ffmpeg này có đủ bộ mã hóa đã chọn không
                caps = _CAPS[ffpath]
                video_args(s.vc.get().lower().replace(".", ""), QUALITY.index(s.q.get()), caps)
                audio_args(s.ac.get().lower(), caps)
            except ValueError as e:
                s.status.config(text=str(e), fg="#c00")
                return
        s._sync_ext()
        out = s.out.get().strip()
        if not out:
            s._default_out()
            out = s.out.get().strip()
        if os.path.exists(out) and not messagebox.askyesno(T("Tạo video"), T("File đã tồn tại:\n%s\nGhi đè?") % out, parent=s.top):
            return
        if s.scope.get() == "playlist":
            first, paths = 0, list(pl.tracks)
        else:
            first = pl.cur if pl.cur >= 0 else 0
            paths = [pl.tracks[first]]
        # tua về đầu + khóa: dừng phát, về đầu bài (không đụng tới chế độ lặp) (cả playlist -> về đầu bài đầu tiên)
        if pl.playing:
            pl.toggle()
        pl.load(first, play=False, wait=True)
        w, h = s._size()
        s.last_done = out
        app.enc_cmds.put(("start", {
            "paths": paths, "first": first, "restore": first, "out": out, "fps": int(s.fps.get()), "size": (w, h),
            "engine": k, "ffpath": ffpath, "qidx": QUALITY.index(s.q.get()),
            "vcodec": s.vc.get().lower().replace(".", ""), "acodec": s.ac.get().lower(),
            "container": "avi" if k == "mjpeg" else s.ct.get().lower(),
            "internal": getattr(app, "encode_internal", 760)}))
        s.status.config(text=T("Đang khởi động…"), fg="#000")
        s.b_start.config(state="disabled")
        s.b_open.pack_forget()

    def pause(s):
        j = s.app.enc
        if j is not None and j.state == "running":
            s.app.enc_cmds.put(("pause",))
        elif j is not None and j.state == "paused":
            s.app.enc_cmds.put(("resume",))

    def stop(s):
        if s.app.encoding:
            s.app.enc_cmds.put(("stop",))

    def close(s):
        if s.app.encoding:
            messagebox.showinfo(T("Tạo video"), T("Đang dựng video. Hãy Stop encode trước khi đóng bảng này."), parent=s.top)
            return
        s.panel.mode_var.set("listen")
        s.panel.set_mode("listen")

    def set_locked(s, locked):
        st = "disabled" if locked else "normal"
        for w in s.w_scope + [s.e_out, s.b_out]:
            w.config(state=st)
        for w in (s.res, s.fps, s.q, s.eng):
            w.state(["disabled"] if locked else ["!disabled"])
        s.b_browse.config(state="disabled" if locked else "normal")
        if locked:
            for w in (s.vc, s.ac, s.ct):
                w.state(["disabled"])
        else:
            s._codec_ui()

    def on_finish(s, j):
        if j.state == "done":
            s.status.config(text=T("Hoàn tất: %s") % j.out, fg="#060")
            s.b_open.pack(anchor="e", pady=(4, 0))
        elif j.state == "cancel":
            s.status.config(text=T("Đã hủy."), fg="#a50")
        else:
            s.status.config(text=T("Lỗi: %s") % j.msg, fg="#c00")

    def tick(s):
        app, j = s.app, s.app.enc
        st = j.state if j is not None else "idle"
        act = j is not None and j.active
        if s._locked != act:
            s._locked = act
            s.set_locked(act)
            if not act:
                s._info()
        s.b_start.config(state="normal" if (not act and app.player.tracks and st != "finishing" and not s._busy) else "disabled")
        s.b_pause.config(state="normal" if st in ("running", "paused") else "disabled",
                         text="Resume encode" if st == "paused" else "Pause encode")
        s.b_stop.config(state="normal" if st in ("running", "paused") else "disabled")
        if act:
            pr = j.progress
            s.pb["value"] = pr * 100
            el = time.time() - j.t0
            eta = (T("còn ~%s") % fmt(el * (1 - pr) / pr)) if pr > 0.02 else T("đang tính…")
            multi = len(j.paths) > 1
            s.status.config(fg="#000", text=T("%s · %skhung %d · %s/%s · %s") % (
                T("Tạm dừng") if st == "paused" else T("Đang dựng"), (T("bài %d/%d · ") % (j.k + 1, len(j.paths))) if multi else "",
                j.gf, fmt(j.t_in), fmt(j.dur), eta))
        elif st in ("done", "error", "cancel") and not getattr(j, "_shown", False):
            j._shown = True
            s.pb["value"] = 100 if st == "done" else s.pb["value"]
            s.on_finish(j)
