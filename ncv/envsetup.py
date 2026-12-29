"""Tự cài thư viện thiếu (lần đầu chạy). Chỉ dùng thư viện chuẩn + tkinter nên chạy được trước khi import phần còn lại của NCV.
- Bản đóng gói (.exe / PyInstaller): đã có sẵn thư viện -> bỏ qua. Windows chạy trực tiếp bằng .py: cài như Linux.
- Thử pip vào Python hiện tại; nếu bị chặn (Ubuntu/Fedora 'externally-managed') thì tạo venv ~/.ncv/venv rồi chạy lại bằng venv."""
import importlib
import importlib.util as iu
import os
import subprocess
import sys
import threading
import traceback

REQS = [("numpy", "numpy"), ("glfw", "glfw"), ("pygame", "pygame-ce"), ("OpenGL", "PyOpenGL"), ("imageio_ffmpeg", "imageio-ffmpeg")]
VENV = os.path.join(os.path.expanduser("~"), ".ncv", "venv")
_WIN = sys.platform == "win32"
_VPY = os.path.join(VENV, "Scripts", "python.exe") if _WIN else os.path.join(VENV, "bin", "python")

TXT = {
    "vi": dict(t="Đang hoàn tất thiết lập NCV", s="Đang hoàn tất thiết lập cho NCV. Vui lòng chờ",
               fail="Chưa thể hoàn tất thiết lập.\nHãy kiểm tra kết nối mạng rồi mở lại NCV.\n\nDebian/Ubuntu: sudo apt install python3-venv python3-pip\nFedora: sudo dnf install python3-pip",
               broken="Chưa thể hoàn tất thiết lập.\nHãy xoá thư mục ~/.ncv rồi mở lại NCV."),
    "en": dict(t="Finishing NCV setup", s="Finishing setup for NCV. Please wait.",
               fail="Setup could not be completed.\nCheck your internet connection and reopen NCV.\n\nDebian/Ubuntu: sudo apt install python3-venv python3-pip\nFedora: sudo dnf install python3-pip",
               broken="Setup could not be completed.\nDelete the ~/.ncv folder and reopen NCV."),
    "ja": dict(t="NCV のセットアップを完了しています", s="NCV のセットアップを完了しています。しばらくお待ちください。",
               fail="セットアップを完了できませんでした。\nネット接続を確認して NCV を開き直してください。\n\nDebian/Ubuntu: sudo apt install python3-venv python3-pip\nFedora: sudo dnf install python3-pip",
               broken="セットアップを完了できませんでした。\n~/.ncv フォルダを削除して NCV を開き直してください。"),
}


def _lang():
    try:
        from .firstrun import _load, _system_lang
        v = os.environ.get("NCV_LANG") or _load().get("lang") or ""
        v = _system_lang() if v == "auto" else v
        return v if v in TXT else "vi"
    except Exception:
        return "vi"


def _missing():
    importlib.invalidate_caches()
    return [p for m, p in REQS if iu.find_spec(m) is None]


def _log(line):
    print(line, file=sys.stderr)


def _pip(py, pkgs):
    kw = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if _WIN:
        kw["creationflags"] = 0x08000000
    p = subprocess.Popen([py, "-m", "pip", "install", "--disable-pip-version-check"] + list(pkgs), **kw)
    for line in p.stdout:
        if line.strip():
            _log(line.strip())
    return p.wait() == 0


def _run_with_window(task, t):
    """Chạy task() ở luồng nền + cửa sổ cùng kích thước/bố cục với wizard (icon + tiêu đề + mô tả + thanh chờ). Không có màn hình thì chạy thẳng."""
    try:
        import tkinter as tk
        from tkinter import ttk
        w = tk.Tk(className="NCV")
    except Exception:
        return task()
    w.title("NCV")
    w.resizable(False, False)
    img = None
    try:
        img = tk.PhotoImage(file=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ncv_256.png"))
        w._ico = img
        w.iconphoto(True, img)
    except Exception:
        pass
    body = tk.Frame(w, padx=26, pady=20, width=520, height=330)  # y hệt khung của wizard
    body.pack(fill="both", expand=True)
    body.pack_propagate(False)
    bar = tk.Frame(w, padx=26, pady=12)
    bar.pack(fill="x")
    b = tk.Button(bar, text=" ", width=11)  # thanh nút trống nhưng cao bằng wizard -> cùng kích thước cửa sổ
    bar.config(height=b.winfo_reqheight())
    b.destroy()
    bar.pack_propagate(False)
    top = tk.Frame(body)
    top.pack(fill="x")
    if img is not None:
        small = img.subsample(4, 4)
        w._small = small
        tk.Label(top, image=small).pack(side="left", padx=(0, 14))
    tk.Label(top, text=t["t"], font=("TkDefaultFont", 16, "bold")).pack(side="left")
    tk.Label(body, text=t["s"], anchor="w", fg="#666").pack(fill="x", pady=(18, 6))
    pb = ttk.Progressbar(body, mode="indeterminate", length=300)
    pb.pack(anchor="w", padx=10, pady=(14, 0))
    pb.start(14)
    w.update_idletasks()
    w.geometry("+%d+%d" % (max((w.winfo_screenwidth() - w.winfo_reqwidth()) // 2, 0), max((w.winfo_screenheight() - w.winfo_reqheight()) // 3, 0)))
    st = {"done": False, "ok": False}

    def run():
        try:
            st["ok"] = task()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        st["done"] = True
    threading.Thread(target=run, daemon=True).start()

    def poll():
        w.after(120, poll) if not st["done"] else w.destroy()
    w.protocol("WM_DELETE_WINDOW", lambda: None)
    poll()
    w.mainloop()
    return st["ok"]


def _fatal(msg):
    print(msg, file=sys.stderr)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("NCV", msg)
        r.destroy()
    except Exception:
        pass
    sys.exit(1)


def _reexec(pending_shortcut=False):
    """Chạy lại NCV bằng Python của venv (giữ nguyên tham số)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py = _VPY
    if _WIN and os.path.basename(sys.executable).lower().startswith("pythonw"):
        pw = os.path.join(VENV, "Scripts", "pythonw.exe")  # đang chạy không console -> giữ không console
        py = pw if os.path.isfile(pw) else py
    script = os.path.join(root, "ncs_visualizer.py")
    args = [py, script] + sys.argv[1:] if os.path.isfile(script) else [py, "-m", "ncv"] + sys.argv[1:]
    env = dict(os.environ)
    if pending_shortcut:
        env["NCV_MK_SHORTCUT"] = "1"  # lối tắt cần thư viện mới tạo được -> tiến trình sau tạo nốt
    if not os.path.isfile(script):
        env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    if _WIN:
        sys.exit(subprocess.call(args, env=env))
    os.execve(py, args, env)


def in_venv():
    return os.path.abspath(sys.prefix) == os.path.abspath(VENV)


def supported():
    return not (getattr(sys, "frozen", False) or os.environ.get("NCV_NO_AUTOINSTALL")) and (_WIN or sys.platform.startswith("linux"))


def needs_install():
    """True khi thiếu thư viện và chưa có venv để chuyển sang -> cần chạy thiết lập từ đầu (wizard)."""
    return supported() and not os.path.exists(_VPY) and bool(_missing())


def _make_shortcut(py):
    """Tạo lối tắt bằng python đã có thư viện (tiến trình con; lối tắt cần numpy/pygame để dựng icon)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, NCV_NO_WIZARD="1", NCV_NO_AUTOINSTALL="1")
    kw = {"creationflags": 0x08000000} if _WIN else {}
    try:
        subprocess.run([py, "-c", "from ncv.appicon import create_shortcut; create_shortcut()"], cwd=root, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120, **kw)
    except Exception:
        traceback.print_exc(file=sys.stderr)


def ensure(pending_shortcut=False):
    """Gọi trước khi import deps. Thiếu thư viện thì cài (và tạo lối tắt nếu được chọn) trong cùng một cửa sổ chờ.
    Trả về True nếu lối tắt đã được tạo ở đây; có thể chạy lại tiến trình bằng venv."""
    if not supported():
        return False
    miss = _missing()
    if not miss:
        return False
    venv = in_venv()
    if not venv and os.path.exists(_VPY):
        _reexec(pending_shortcut)  # venv đã có từ lần trước -> chạy bằng venv
    t = TXT[_lang()]
    used = {"py": sys.executable}

    def task():
        ok = _pip(sys.executable, miss)
        if not ok:
            if venv:
                return False
            # vd. Ubuntu/Fedora chặn pip toàn hệ thống -> dùng môi trường riêng
            if not os.path.exists(_VPY):
                if subprocess.run([sys.executable, "-m", "venv", VENV], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  **({"creationflags": 0x08000000} if _WIN else {})).returncode:
                    return False
            used["py"] = _VPY
            ok = _pip(_VPY, [p for _, p in REQS])
        if ok and pending_shortcut:
            _make_shortcut(used["py"])
        return ok

    if not _run_with_window(task, t):
        _fatal(t["fail"])
    if used["py"] != sys.executable or _missing():
        if venv:
            _fatal(t["broken"])
        if used["py"] != sys.executable:
            _reexec()  # vừa cài vào venv -> chạy lại bằng venv
        _fatal(t["broken"])
    return pending_shortcut
