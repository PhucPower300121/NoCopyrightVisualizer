"""Các tính năng 1.1: chọn nền, mở gần đây, menu Hiển thị, thay đổi gần đây, chụp ảnh."""
import base64
import json
import os
import subprocess
import time
import webbrowser
from tkinter import messagebox
from . import dialogs, templates
from .core import _NOWIN, app_data_dir, log_exc
from .deps import glfw, tk, ttk
from .i18n import T
from .media import ANIM_EXTS, find_ffmpeg
from .widgets import QuietTop

REPO = "https://github.com/PhucPower300121/NoCopyrightVisualizer"
ISSUES = REPO + "/issues/new"


def _load(name, default):
    try:
        with open(os.path.join(app_data_dir(), name), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _save(name, data):
    try:
        with open(os.path.join(app_data_dir(), name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        log_exc("Could not save %s" % name)


def recent(kind):
    return [p for p in _load("recent_%s.json" % kind, []) if isinstance(p, str) and os.path.isfile(p)]


def push(kind, paths):
    new = [os.path.abspath(p) for p in paths]
    _save("recent_%s.json" % kind, (new + [p for p in recent(kind) if p not in new])[:12])


def thumbnail(path):
    ff = find_ffmpeg()
    if not ff:
        return None
    try:
        r = subprocess.run([ff, "-v", "error", "-i", path, "-frames:v", "1", "-vf",
                            "scale=160:90:force_original_aspect_ratio=increase,crop=160:90",
                            "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=15, creationflags=_NOWIN)
        return tk.PhotoImage(data=base64.b64encode(r.stdout).decode()) if r.stdout else None
    except (OSError, subprocess.SubprocessError, tk.TclError):
        return None


class BackgroundPicker:
    def __init__(s, panel):
        s.panel = panel
        s.top = t = QuietTop(panel.root)
        t.title(T("Chọn hình nền"))
        t.transient(panel.root)
        t.geometry("560x440+%d+%d" % (panel.root.winfo_rootx() + 60, panel.root.winfo_rooty() + 40))
        bar = tk.Frame(t, padx=8, pady=6)
        bar.pack(fill="x", side="bottom")
        tk.Button(bar, text=T("Chọn file…"), command=lambda: (panel.pick_img(), s.close())).pack(side="left")
        tk.Button(bar, text=T("Đóng"), command=s.close).pack(side="right")
        s.cv = cv = tk.Canvas(t, highlightthickness=0)
        sb = ttk.Scrollbar(t, command=cv.yview)
        sb.pack(side="right", fill="y")
        cv.pack(fill="both", expand=True)
        cv.config(yscrollcommand=sb.set)
        s.box = tk.Frame(cv, padx=8)
        cv.create_window(0, 0, window=s.box, anchor="nw")
        s.box.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        for ev, d in (("<Button-4>", -1), ("<Button-5>", 1)):
            t.bind(ev, lambda e, d=d: cv.yview_scroll(d * 2, "units"))
        t.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        s.fill()

    def close(s):
        s.top.destroy()

    def fill(s):
        for w in s.box.winfo_children():
            w.destroy()
        s.images = []
        builtin = [(templates.builtin_path(n), T(n)) for n in templates.BUILTIN]
        paths = [b[0] for b in builtin]
        row = 0
        for title, items in ((T("Mẫu có sẵn"), builtin),
                             (T("Mở gần đây"), [(p, os.path.basename(p)) for p in recent("bg") if p not in paths])):
            if not items:
                continue
            tk.Label(s.box, text=title, anchor="w").grid(row=row, column=0, columnspan=3, sticky="w", pady=(8, 2))
            for i, (path, name) in enumerate(items):
                img = thumbnail(path)
                s.images.append(img)
                b = tk.Label(s.box, image=img or "", text=name[:24], compound="top" if img else "none", cursor="hand2", padx=3, pady=3)
                b.grid(row=row + 1 + i // 3, column=i % 3)
                b.bind("<Button-1>", lambda e, p=path: (s.panel.use_bg(p), s.close()))
            row += 2 + (len(items) - 1) // 3


class View:
    """Menu Hiển thị: ẩn/hiện các nhóm của bảng điều khiển, toàn màn hình visualizer."""

    def __init__(s, panel, sections):
        s.panel, s.sections = panel, sections  # [(khóa, tên, widget, pack_info)]
        hidden = set(_load("view.json", []))
        s.vars = {k: tk.BooleanVar(panel.root, value=k not in hidden) for k, *_ in sections}
        s.full, s.geo = tk.BooleanVar(panel.root, value=False), None
        s.compact = tk.BooleanVar(panel.root, value=not any(v.get() for v in s.vars.values()))
        s.apply()

    def apply(s):
        for _, _, w, _ in s.sections:
            w.pack_forget()
        for k, _, w, info in s.sections:
            if s.vars[k].get():
                w.pack(**info)
        rf = s.sections[-1][2].master
        if any(s.vars[k].get() for k, _, w, _ in s.sections if w.master is rf):
            rf.grid()
        else:
            rf.grid_remove()
        s.compact.set(not any(v.get() for v in s.vars.values()))
        _save("view.json", [k for k, v in s.vars.items() if not v.get()])

    def toggle_compact(s):
        on = not s.compact.get()  # ô tick đã đổi trước khi gọi
        for v in s.vars.values():
            v.set(on)
        s.apply()

    def fullscreen(s, toggle=False):
        app, root = s.panel.app, s.panel.root
        if toggle:
            s.full.set(not s.full.get())
        if s.full.get():
            x, y = glfw.get_window_pos(app.win) if glfw.get_platform() != glfw.PLATFORM_WAYLAND else (100, 100)
            s.geo = (x, y) + tuple(glfw.get_window_size(app.win))
            glfw.set_window_aspect_ratio(app.win, glfw.DONT_CARE, glfw.DONT_CARE)
            mon = glfw.get_primary_monitor()
            m = glfw.get_video_mode(mon)
            root.iconify()  # Wayland không cho giành focus: thu bảng điều khiển để visualizer nằm trên
            glfw.set_window_monitor(app.win, mon, 0, 0, m.size.width, m.size.height, m.refresh_rate)
            glfw.focus_window(app.win)
        elif s.geo:
            glfw.set_window_monitor(app.win, None, *s.geo, 0)
            s.geo = None
            app.set_aspect(app.P["aspect"])
            root.deiconify()
        app.dirty = True

    def build(s, mb):
        p = s.panel
        m = tk.Menu(mb, tearoff=0)
        for k, name, *_ in s.sections:
            m.add_checkbutton(label=T(name), variable=s.vars[k], command=s.apply)
        m.add_checkbutton(label=T("Thu gọn bảng điều khiển"), variable=s.compact, command=s.toggle_compact)
        m.add_separator()
        m.add_checkbutton(label=T("Toàn màn hình visualizer"), accelerator="F11", variable=s.full, command=s.fullscreen)
        m.add_command(label=T("Luôn ở trên cùng"), command=lambda: p.ctop.invoke())
        mb.insert_cascade(mb.index("end"), label=T("Hiển thị"), menu=m)  # đứng trước Trợ giúp


def screenshot(panel):
    app = panel.app
    if app.encoding:
        return
    base = os.path.join(dialogs._user_dir("PICTURES", "Pictures"), "NCV")
    try:
        os.makedirs(base, exist_ok=True)
    except OSError as e:
        messagebox.showerror("NCV", T("Không lưu được:\n%s") % e, parent=panel.root)
        return
    path, i = os.path.join(base, time.strftime("NCV-%Y%m%d-%H%M%S.png")), 1
    while os.path.exists(path):
        i += 1
        path = path.rsplit(".", 1)[0].split("_")[0] + "_%d.png" % i
    app.shot, app.dirty = path, True
    panel.root.title(T("Đã chụp: %s") % os.path.basename(path))
    panel.root.after(2500, lambda: panel.root.title("NCV"))


def recent_music_menu(panel, m):
    m.delete(0, "end")
    st = "disabled" if panel.app.encoding else "normal"
    items = recent("music")
    for p in items:
        m.add_command(label=os.path.basename(p), state=st, command=lambda p=p: panel.app.player.add([p]))
    if items:
        m.add_separator()
        m.add_command(label=T("Xóa danh sách"), command=lambda: _save("recent_music.json", []))
    else:
        m.add_command(label=T("Trống"), state="disabled")


def install(panel, mb, help_menu, sections):
    r = panel.root
    panel.view = View(panel, sections)
    panel.view.build(mb)
    fm = panel.fm
    at = panel._i_saveas + 1
    rm = tk.Menu(fm, tearoff=0)
    rm.config(postcommand=lambda: recent_music_menu(panel, rm))
    fm.insert_cascade(at, label=T("Nhạc mở gần đây"), menu=rm)
    fm.insert_command(at + 1, label=T("Chụp ảnh visualizer"), accelerator="F12", command=lambda: screenshot(panel))
    help_menu.insert_command(1, label=T("Đóng góp"), accelerator="F4", command=lambda: webbrowser.open(REPO))
    help_menu.insert_command(2, label=T("Báo lỗi…"), accelerator="F5", command=lambda: webbrowser.open(ISSUES))
    r.bind("<F4>", lambda e: webbrowser.open(REPO))
    r.bind("<F5>", lambda e: webbrowser.open(ISSUES))
    r.bind("<F11>", lambda e: panel.view.fullscreen(True))
    r.bind("<F12>", lambda e: screenshot(panel))
    last = [None]

    def watch():
        try:
            path = panel.app.P["bgImgPath"] if panel.app.P["bgImg"] else None
            if path and path != last[0] and os.path.isfile(path):
                last[0] = path
                push("bg", [path])
            r.after(400, watch)
        except tk.TclError:
            pass
    r.after(400, watch)
