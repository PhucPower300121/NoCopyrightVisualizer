from . import dialogs
from .core import schedule_factory_reset
from .appicon import create_shortcut, has_shortcut, remove_shortcut, supports_shortcut
from .i18n import LANGS, T
from .deps import tk, ttk, filedialog, messagebox
import os
import re
import sys
import threading
from .core import DEFAULT_SETTINGS, PRIORITY_LABEL, SETTINGS, app_data_dir, log, open_path, save_settings
from .ffenc import CONT_AUDIO
from .media import ffmpeg_version, find_ffmpeg
from .system import SAVER_FPS, SAVER_RES, boost_priority, normal_priority
from .widgets import QuietTop, Tip, codec_tip, engine_tip


class SettingsDialog:
    """Edit > Cài đặt: app-wide settings kept in settings.json, independent of layout/color presets (.ncvp)."""
    MODES = (("auto", "Tự động"), ("bundled", "Native FFmpeg"), ("path", "Extend FFmpeg"))
    LANG_CHOICES = (("auto", T("Tự động")),) + LANGS
    ENGINES = (("native", "Native FFmpeg"), ("extend", "Extend FFmpeg"), ("mjpeg", "Native MJPEG (AVI)"))

    def __init__(s, panel):
        s.panel, s._res = panel, None
        s.top = t = QuietTop(panel.root)
        t.title(T("Cài đặt"))
        t.transient(panel.root)
        t.resizable(False, False)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 50, panel.root.winfo_rooty() + 40))
        t.protocol("WM_DELETE_WINDOW", s.close)
        body = tk.Frame(t, padx=12, pady=10)
        body.pack()
        cols = tk.Frame(body)
        cols.pack()
        c0 = tk.Frame(cols)  # left column: FFmpeg, playback, log
        c0.pack(side="left", anchor="n")
        c1 = tk.Frame(cols)  # right column: session, performance, video encoder
        c1.pack(side="left", anchor="n", padx=(10, 0))
        WL = 330
        lf = tk.LabelFrame(c0, text=T("Tách âm thanh/hình từ video bằng:"), padx=8, pady=6)
        lf.pack(fill="x")
        s.mode = tk.StringVar(value=SETTINGS["ffmpeg_mode"])
        s.path = tk.StringVar(value=SETTINGS["ffmpeg_path"])
        mrow = tk.Frame(lf)
        mrow.pack(fill="x", pady=(2, 0))
        s.mode_cb = ttk.Combobox(mrow, values=[t for _, t in s.MODES], state="readonly", width=26)
        s.mode_cb.pack(side="left")
        s.mode_cb.bind("<<ComboboxSelected>>", lambda e: s._pick_mode())
        Tip(s.mode_cb, T("Tự động: dùng Native FFmpeg (đi kèm app), không có thì dùng FFmpeg trên máy.\n"
                       "Native FFmpeg: chỉ dùng bản đi kèm app (imageio-ffmpeg).\n"
                       "Extend FFmpeg: chỉ dùng FFmpeg cài trên máy (PATH hoặc file chọn bằng nút ...)."))
        s.btn_browse = tk.Button(mrow, text="...", width=3, command=s._browse)
        Tip(s.btn_browse, T("Chọn file ffmpeg trên máy (dùng cho Tự động và Extend FFmpeg, cả tách âm thanh lẫn tạo video)."))
        s._mode_sync()
        row2 = tk.Frame(lf)
        row2.pack(fill="x", pady=(6, 0))
        tk.Button(row2, text=T("Kiểm tra"), command=s.check).pack(side="left", anchor="n")
        s.info = tk.Label(row2, text="", anchor="w", justify="left", wraplength=250)
        s.info.pack(side="left", padx=(8, 0), fill="x")
        lf2 = tk.LabelFrame(c0, text=T("Phát nhạc"), padx=8, pady=6)
        lf2.pack(fill="x", pady=(8, 0))
        r = tk.Frame(lf2)
        r.pack(fill="x")
        tk.Label(r, text=T("Âm lượng mặc định\n(áp dụng từ lần mở app sau)"), justify="left").pack(side="left")
        s.vol = tk.Scale(r, from_=0, to=100, orient="horizontal", length=130)
        s.vol.set(SETTINGS["default_volume"])
        s.vol.pack(side="right")
        s.auto = tk.BooleanVar(value=SETTINGS["autoplay_on_add"])
        tk.Checkbutton(lf2, text=T("Tự phát khi thêm nhạc"), variable=s.auto).pack(anchor="w")
        s.precise = tk.BooleanVar(value=SETTINGS["precise_time"])
        tk.Checkbutton(lf2, text=T("Hiện thời gian siêu chính xác (tính cả mili giây)"), variable=s.precise).pack(anchor="w")
        lf3 = tk.LabelFrame(c0, text=T("Nhật ký"), padx=8, pady=6)
        lf3.pack(fill="x", pady=(8, 0))
        r = tk.Frame(lf3)
        r.pack(fill="x")
        tk.Label(r, text=T("Tối đa mỗi file")).pack(side="left")
        s.logmb = ttk.Combobox(r, values=["1", "2", "5", "10", "20"], width=4)
        s.logmb.set(str(SETTINGS["log_max_mb"]))
        s.logmb.pack(side="left", padx=4)
        tk.Label(r, text="MB").pack(side="left")
        tk.Button(lf3, text=T("Mở thư mục dữ liệu"), command=s._open_data).pack(anchor="w", pady=(6, 0))
        lfl = tk.LabelFrame(c0, text=T("Ngôn ngữ"), padx=8, pady=6)
        lfl.pack(fill="x", pady=(8, 0))
        rl = tk.Frame(lfl)
        rl.pack(fill="x")
        tk.Label(rl, text=T("Ngôn ngữ giao diện")).pack(side="left")
        s.lang_cb = ttk.Combobox(rl, values=[n for _, n in s.LANG_CHOICES], state="readonly", width=12)
        s.lang_cb.current([k for k, _ in s.LANG_CHOICES].index(SETTINGS["lang"]))
        s.lang_cb.pack(side="right")
        Tip(s.lang_cb, T("Áp dụng sau khi khởi động lại NCV."))
        if supports_shortcut():
            lfs = tk.LabelFrame(c0, text=T("Lối tắt ứng dụng"), padx=8, pady=6)
            lfs.pack(fill="x", pady=(8, 0))
            s.sc_btn = tk.Button(lfs, command=s._toggle_shortcut, width=14)
            s.sc_btn.pack(side="right")
            s.sc_lbl = tk.Label(lfs, anchor="w", justify="left", wraplength=WL - 140)
            s.sc_lbl.pack(side="left", fill="x")
            s._sc_sync()
        lf4 = tk.LabelFrame(c1, text=T("Phiên làm việc"), padx=8, pady=6)
        lf4.pack(fill="x")
        s.remember = tk.BooleanVar(value=SETTINGS["remember_session"])
        tk.Checkbutton(lf4, text=T("Ghi nhớ cài đặt của phiên trước (mọi thứ đã chỉnh, trừ danh sách phát)"), variable=s.remember,
                       anchor="w", justify="left", wraplength=WL).pack(fill="x")
        lf5 = tk.LabelFrame(c1, text=T("Hiệu năng"), padx=8, pady=6)
        lf5.pack(fill="x", pady=(8, 0))
        s.prio = tk.BooleanVar(value=SETTINGS["high_priority"])
        tk.Checkbutton(lf5, text=PRIORITY_LABEL, variable=s.prio, anchor="w",
                       justify="left", wraplength=WL).pack(fill="x")
        s.hwacc = tk.BooleanVar(value=SETTINGS["anim_hwaccel"])
        tk.Checkbutton(lf5, text=T("Tăng tốc phần cứng khi giải mã video nền (nếu máy hỗ trợ; tự quay về CPU nếu lỗi)"), variable=s.hwacc, anchor="w",
                       justify="left", wraplength=WL).pack(fill="x")
        s.saver = tk.BooleanVar(value=SETTINGS["low_battery_saver"])
        tk.Checkbutton(lf5, text=T("Pin yếu: khóa FPS (%d) và độ phân giải (%d) ở mức cực thấp") % (SAVER_FPS, SAVER_RES), variable=s.saver,
                       anchor="w", justify="left", wraplength=WL).pack(fill="x")
        r = tk.Frame(lf5)
        r.pack(fill="x")
        tk.Label(r, text=T("Ngưỡng pin yếu")).pack(side="left", padx=(22, 4))
        s.batpct = ttk.Combobox(r, values=["10", "15", "20", "30"], width=3)
        s.batpct.set(str(SETTINGS["battery_low_pct"]))
        s.batpct.pack(side="left")
        tk.Label(r, text="%").pack(side="left", padx=(2, 0))
        lf6 = tk.LabelFrame(c1, text=T("Trình dựng video: bộ mã hóa mặc định"), padx=8, pady=6)
        lf6.pack(fill="x", pady=(8, 0))
        s.vid = {}
        for i, (key, lbl, vals, w) in enumerate((("vid_engine", T("Bộ mã hóa"), [t for _, t in s.ENGINES], 18),
                                                 ("vid_vcodec", "Video", ["H.264", "AV1"], 18),
                                                 ("vid_acodec", "Audio", ["MP3", "OGG", "WAV"], 18),
                                                 ("vid_container", T("Định dạng"), ["MP4", "MKV"], 18))):
            tk.Label(lf6, text=lbl, anchor="w").grid(row=i, column=0, sticky="w", pady=1)
            if key == "vid_acodec":
                vals = CONT_AUDIO[SETTINGS["vid_container"].lower()]  # MP4 allows MP3 only, MKV allows MP3 / OGG / WAV
            cb = ttk.Combobox(lf6, values=vals, state="readonly", width=w)
            cb.set(dict(s.ENGINES)[SETTINGS[key]] if key == "vid_engine" else SETTINGS[key])
            cb.grid(row=i, column=1, sticky="w", padx=(8, 0), pady=1)
            Tip(cb, lambda k=key: s._vid_tip(k))
            s.vid[key] = cb
        # same rules as the video dialog: MJPEG locks every codec box, the container decides which audio codecs are offered
        s.btn_eng = tk.Button(lf6, text="...", width=3, command=s._browse)  # chỉ hiện khi chọn Extend FFmpeg (Windows)
        Tip(s.btn_eng, T("Chọn file ffmpeg trên máy cho Extend FFmpeg."))
        s.eng_btn_check = tk.Button(lf6, text=T("Kiểm tra"), command=s._check_eng)
        s.eng_btn_check.grid(row=4, column=0, sticky="nw", pady=(6, 0))
        s.eng_info = tk.Label(lf6, text="", anchor="w", justify="left", wraplength=190)
        s.eng_info.grid(row=4, column=1, columnspan=2, sticky="w", padx=(8, 0), pady=(6, 0))
        s._eng_res = None
        s._vid_mj, s._vid_saved = False, (SETTINGS["vid_vcodec"], SETTINGS["vid_acodec"], SETTINGS["vid_container"])
        s.vid["vid_engine"].bind("<<ComboboxSelected>>", lambda e: s._vid_ui())
        s.vid["vid_container"].bind("<<ComboboxSelected>>", lambda e: s._vid_container())
        s._vid_ui()
        bar = tk.Frame(body)
        bar.pack(fill="x", pady=(10, 0))
        tk.Button(bar, text=T("Lưu"), width=9, command=s.save).pack(side="right")
        tk.Button(bar, text=T("Hủy"), width=9, command=s.close).pack(side="right", padx=6)
        tk.Button(bar, text=T("Khôi phục mặc định"), width=18, command=s.factory_reset).pack(side="left")
        s._mode_changed()
        s.check()

    def _sc_sync(s):
        on = has_shortcut()
        s.sc_lbl.config(text=T("Đã có trong menu ứng dụng.") if on else T("Chưa có trong menu ứng dụng."))
        s.sc_btn.config(text=T("Xóa lối tắt") if on else T("Tạo lối tắt"))

    def _toggle_shortcut(s):
        (remove_shortcut if has_shortcut() else create_shortcut)()
        s._sc_sync()

    def _vid_tip(s, key):
        mj = s._eng_key() == "mjpeg"
        if key == "vid_engine":
            return engine_tip(s._eng_key())
        ct = s._vid_saved[2] if mj else s.vid["vid_container"].get()
        return codec_tip({"vid_vcodec": "video", "vid_acodec": "audio", "vid_container": "container"}[key], mj, ct)

    def _vid_container(s):
        """The container decides which audio codecs exist (MP4: MP3 only; MKV: MP3 / OGG / WAV)."""
        v = s.vid
        allowed = CONT_AUDIO[v["vid_container"].get().lower()]
        v["vid_acodec"].config(values=allowed)
        if v["vid_acodec"].get() not in allowed:
            v["vid_acodec"].set(allowed[0])

    def _eng_key(s):
        lbl = s.vid["vid_engine"].get()
        return next(k for k, t in s.ENGINES if t == lbl)

    def _vid_ui(s):
        v = s.vid
        s._check_eng()
        if sys.platform == "win32" and s._eng_key() == "extend":
            s.btn_eng.grid(row=0, column=2, padx=(4, 0))
        else:
            s.btn_eng.grid_remove()
        if s._eng_key() == "mjpeg":  # MJPEG: video MJPEG, audio PCM, container AVI, nothing to choose
            if not s._vid_mj:
                s._vid_saved = (v["vid_vcodec"].get(), v["vid_acodec"].get(), v["vid_container"].get())
            s._vid_mj = True
            for key, val in (("vid_vcodec", "MJPEG"), ("vid_acodec", "PCM (WAV)"), ("vid_container", "AVI")):
                v[key].config(values=[val])
                v[key].set(val)
                v[key].state(["disabled"])
            return
        if s._vid_mj:  # leaving MJPEG: bring back the FFmpeg choices that were selected before
            s._vid_mj = False
            vc, ac, ct = s._vid_saved
            v["vid_vcodec"].config(values=["H.264", "AV1"])
            v["vid_container"].config(values=["MP4", "MKV"])
            v["vid_vcodec"].set(vc)
            v["vid_container"].set(ct)
            v["vid_acodec"].set(ac)
        for key in ("vid_vcodec", "vid_acodec", "vid_container"):
            v[key].state(["!disabled"])
        s._vid_container()

    def _pick_mode(s):
        s.mode.set(s.MODES[s.mode_cb.current()][0])
        s._mode_changed()

    def _mode_sync(s):
        s.mode_cb.current([k for k, _ in s.MODES].index(s.mode.get()))

    def _mode_changed(s):
        if sys.platform == "win32" and s.mode.get() in ("auto", "path"):  # Linux/macOS: Extend chỉ tìm 'ffmpeg' trong PATH, không có file để chọn
            s.btn_browse.pack(side="left", padx=(4, 0))
        else:
            s.btn_browse.pack_forget()
        s.check()

    def _browse(s):
        f = dialogs.open_file("ffmpeg", parent=s.top, title=T("Chọn file ffmpeg"),
                                       filetypes=[("ffmpeg", "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg*"), (T("Tất cả file"), "*.*")])
        if f:
            s.path.set(f)
            s.check()
            s._check_eng()

    def check(s):
        s._run_check(s.mode.get(), s.path.get().strip(), s.info, "_res")

    def _check_eng(s):
        """Trạng thái FFmpeg của bộ mã hóa video đang chọn (Native / Extend; MJPEG không cần FFmpeg)."""
        k = s._eng_key()
        if k == "mjpeg":
            s._eng_res = None
            s.eng_info.config(text=T("MJPEG đi kèm app, không cần FFmpeg."), fg="#1a8a2a")
            return
        s._run_check("bundled" if k == "native" else "path", s.path.get().strip(), s.eng_info, "_eng_res")

    def _run_check(s, mode, path, label, slot):
        label.config(text=T("Đang kiểm tra…"), fg="#666")
        res = {}
        setattr(s, slot, res)

        def work():
            ff = find_ffmpeg(mode, path, strict=True)
            if not ff:
                res["r"] = (False, T("Không tìm thấy FFmpeg theo lựa chọn này."))
                return
            v = ffmpeg_version(ff)
            short = (re.match(r"ffmpeg version \S+", v) or re.match(r".*", v)).group(0)  # drop the long copyright tail
            res["r"] = (bool(v), ("%s\n%s" % (short, ff)) if v else T("Có file nhưng không chạy được: %s") % ff)
        threading.Thread(target=work, name="ffmpeg-check", daemon=True).start()
        s._poll(res, label, slot)

    def _poll(s, res, label, slot):
        try:
            if getattr(s, slot) is not res:  # a newer check replaced this one
                return
            if "r" not in res:
                s.top.after(120, lambda: s._poll(res, label, slot))
                return
            ok, txt = res["r"]
            label.config(text=txt, fg="#1a8a2a" if ok else "#c00000")
        except tk.TclError:
            pass

    def _open_data(s):
        d = app_data_dir()
        if not open_path(d):
            messagebox.showinfo("NCV", T("Không mở được trình quản lý file. Thư mục dữ liệu:\n%s") % d, parent=s.top)

    def factory_reset(s):
        """Delete all settings + the saved session and restart NCV, which opens the welcome wizard again."""
        app = s.panel.app
        if app.encoding:
            messagebox.showinfo("NCV", T("Đang dựng video. Hãy dừng việc dựng video trước khi khôi phục mặc định."), parent=s.top)
            return
        if not messagebox.askyesno("NCV", T("Khôi phục mặc định sẽ xóa mọi cài đặt và phiên làm việc đã lưu, rồi khởi động lại NCV để thiết lập lại từ đầu.\nTiếp tục?"),
                                   icon="warning", parent=s.top):
            return
        log("Factory reset requested: settings and session will be wiped and NCV restarted")
        schedule_factory_reset()
        s.close()
        app.quit()

    def save(s):
        mode, path = s.mode.get(), s.path.get().strip()
        if path and not os.path.isfile(path):
            if not messagebox.askyesno("NCV", T("File ffmpeg đã chọn không tồn tại. Vẫn lưu?\n(App sẽ dùng ffmpeg trong PATH.)"), parent=s.top):
                return
        try:
            mb = min(max(int(s.logmb.get()), 1), 50)
        except ValueError:
            mb = SETTINGS["log_max_mb"]
        try:
            bp = min(max(int(s.batpct.get()), 5), 50)
        except ValueError:
            bp = SETTINGS["battery_low_pct"]
        old_prio, old_rem, old_lang = SETTINGS["high_priority"], SETTINGS["remember_session"], SETTINGS["lang"]
        mj = s._eng_key() == "mjpeg"
        vc, ac, ct = s._vid_saved if mj else (s.vid["vid_vcodec"].get(), s.vid["vid_acodec"].get(), s.vid["vid_container"].get())
        SETTINGS.update({"ffmpeg_mode": mode, "ffmpeg_path": path, "default_volume": int(s.vol.get()),
                         "autoplay_on_add": bool(s.auto.get()), "precise_time": bool(s.precise.get()), "log_max_mb": mb, "remember_session": bool(s.remember.get()),
                         "high_priority": bool(s.prio.get()), "anim_hwaccel": bool(s.hwacc.get()), "low_battery_saver": bool(s.saver.get()), "battery_low_pct": bp,
                         "vid_engine": s._eng_key(), "vid_vcodec": vc, "vid_acodec": ac, "vid_container": ct,
                         "lang": s.LANG_CHOICES[s.lang_cb.current()][0]})
        if not save_settings():
            messagebox.showerror("NCV", T("Không lưu được cài đặt (xem nhật ký)."), parent=s.top)
            return
        log("Settings saved: %s | FFmpeg in use: %s" % (SETTINGS, find_ffmpeg()))
        if SETTINGS["lang"] != old_lang:
            messagebox.showinfo("NCV", T("Ngôn ngữ mới sẽ được áp dụng sau khi khởi động lại NCV."), parent=s.top)
        if s.panel._vd is not None:
            s.panel._vd.apply_defaults()
        if SETTINGS["high_priority"] != old_prio:
            if SETTINGS["high_priority"]:
                boost_priority()
            else:
                normal_priority()
            log("Process priority %s" % ("boosted" if SETTINGS["high_priority"] else "set back to normal"))
        s.panel.app._saver_t = 0.0  # re-evaluate the battery saver right away
        if SETTINGS["remember_session"]:
            s.panel._as_sig = None
            s.panel.save_session()
        elif old_rem:
            try:
                os.remove(s.panel._session_path())  # no stale session is left to resurface later
            except OSError:
                pass
        s.close()

    def close(s):
        s.top.destroy()
        s.panel._sd = None
