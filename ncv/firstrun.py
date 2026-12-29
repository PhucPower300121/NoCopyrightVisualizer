"""First-run welcome window (language -> shortcut). Runs before the rest of NCV is imported, so it only uses tkinter + the standard
library and carries its own small translation table. The chosen language is stored in settings.json (read by i18n at import time)."""
import json
import os
import sys

TXT = {
    "vi": dict(title="Chào mừng đến với NCV", sub="Chọn ngôn ngữ giao diện của bạn.", hint="Bạn có thể đổi lại sau trong Edit > Cài đặt.",
               next="Tiếp theo", back="Quay lại", start="Bắt đầu", lic="Giấy phép sử dụng",
               licsub="Vui lòng đọc và đồng ý với giấy phép để tiếp tục.", accept="Tôi đã đọc và đồng ý với giấy phép AGPL-3.0",
               sc="Tạo lối tắt", scdesc="Thêm NCV vào %s để mở như mọi ứng dụng khác.", sccheck="Tạo lối tắt trong %s",
               win="menu Start", lin="menu ứng dụng", ready="Đã sẵn sàng", readysub="Thiết lập hoàn tất. Nhấn Bắt đầu để mở NCV."),
    "en": dict(title="Welcome to NCV", sub="Choose your interface language.", hint="You can change it later in Edit > Settings.",
               next="Next", back="Back", start="Start", lic="License agreement",
               licsub="Please read and accept the license to continue.", accept="I have read and accept the AGPL-3.0 license",
               sc="Create a shortcut", scdesc="Add NCV to the %s so you can launch it like any other app.", sccheck="Create a shortcut in the %s",
               win="Start menu", lin="applications menu", ready="You're all set", readysub="Setup is complete. Click Start to open NCV."),
    "ja": dict(title="NCV へようこそ", sub="表示言語を選択してください。", hint="後から 編集 > 設定 で変更できます。",
               next="次へ", back="戻る", start="開始", lic="ライセンス契約",
               licsub="続行するには、ライセンスをお読みのうえ同意してください。", accept="AGPL-3.0 ライセンスを読み、同意します",
               sc="ショートカットを作成", scdesc="他のアプリと同じように起動できるよう、NCV を%sに追加します。", sccheck="%sにショートカットを作成する",
               win="スタートメニュー", lin="アプリケーションメニュー", ready="準備が整いました", readysub="セットアップが完了しました。「開始」を押して NCV を開きます。"),
}
NAMES = (("vi", "Tiếng Việt"), ("en", "English"), ("ja", "日本語"))


def _settings_path():  # same location as i18n/core; i18n must NOT be imported here (it fixes the language at import time)
    if sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "NCV", "settings.json")


def _system_lang():
    import locale
    try:
        loc = (locale.getlocale()[0] or os.environ.get("LANG", "") or "").lower()
    except Exception:
        loc = ""
    return "vi" if loc.startswith("vi") else "ja" if loc.startswith("ja") else "en"


def _load():
    try:
        with open(_settings_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    p = _settings_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def supports_shortcut():
    return sys.platform == "win32" or sys.platform.startswith("linux")


def _license_text():
    try:
        import re
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "agpl3.txt"), "r", encoding="utf-8") as f:
            return "\n\n".join(" ".join(l.strip() for l in p.split("\n")) for p in re.split(r"\n\s*\n", f.read().strip("\n")))
    except OSError:
        return "GNU Affero General Public License v3: https://www.gnu.org/licenses/agpl-3.0.html"


def run(force=False):
    """Show the wizard when needed (force=True: even if it was completed before, e.g. the runtime libraries are missing). Returns None (not needed / no display / error), {"cancel": True} (closed without accepting the
    license: the app must not start) or {"done": True}."""
    if os.environ.get("NCV_NO_WIZARD") or (_load().get("first_run_done") is True and not force):
        return None
    try:
        return _wizard()
    except Exception:
        return None  # never block the app because of the wizard (e.g. no display, tkinter missing)


def _wizard():
    import tkinter as tk
    d0 = _load()
    root = tk.Tk(className="NCV")
    from .fonts import fix_fixed_font
    fix_fixed_font(root)  # ô giấy phép dùng font đơn cách mặc định
    root.title("NCV")
    root.resizable(False, False)
    try:
        png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ncv_256.png")
        img = tk.PhotoImage(file=png)
        root._ico = img
        root.iconphoto(True, img)
    except Exception:
        img = None
    lang = tk.StringVar(value=d0.get("lang") if d0.get("lang") in TXT else "auto")
    ok = tk.BooleanVar(value=False)
    mk = tk.BooleanVar(value=True)
    pages = [0, 1, 2, 3] if supports_shortcut() else [0, 1, 3]
    result = {"done": False}
    page = [0]
    body = tk.Frame(root, padx=26, pady=20, width=520, height=330)
    body.pack(fill="both", expand=True)
    body.pack_propagate(False)
    bar = tk.Frame(root, padx=26, pady=12)
    bar.pack(fill="x")

    def T():
        code = lang.get() if lang.get() != "auto" else _system_lang()
        return TXT.get(code, TXT["en"])

    def finish():
        d = _load()
        d.update({"lang": lang.get(), "first_run_done": True})
        try:
            _save(d)
        except OSError:
            pass
        result["done"], result["shortcut"] = True, bool(mk.get() and supports_shortcut())
        root.destroy()

    def go(step):
        page[0] = pages[pages.index(page[0]) + step]
        render()

    def render():
        t = T()
        for w in body.winfo_children() + bar.winfo_children():
            w.destroy()
        if page[0] == 0:
            top = tk.Frame(body)
            top.pack(fill="x")
            if img is not None:
                small = img.subsample(4, 4)
                root._small = small
                tk.Label(top, image=small).pack(side="left", padx=(0, 14))
            tk.Label(top, text=t["title"], font=("TkDefaultFont", 16, "bold")).pack(side="left")
            tk.Label(body, text=t["sub"], anchor="w").pack(fill="x", pady=(18, 6))
            for code, name in (("auto", "Tự động / Auto / 自動"),) + tuple(NAMES):
                tk.Radiobutton(body, text=name, value=code, variable=lang, command=render, anchor="w").pack(fill="x", padx=10)
            tk.Label(body, text=t["hint"], fg="#666", anchor="w").pack(fill="x", side="bottom")
            tk.Button(bar, text=t["next"], width=11, command=lambda: go(1)).pack(side="right")
        elif page[0] == 1:
            tk.Label(body, text=t["lic"], font=("TkDefaultFont", 14, "bold"), anchor="w").pack(fill="x")
            tk.Label(body, text=t["licsub"], anchor="w").pack(fill="x", pady=(6, 6))
            box = tk.Frame(body)
            box.pack(fill="both", expand=True)
            sb = tk.Scrollbar(box)
            sb.pack(side="right", fill="y")
            tx = tk.Text(box, wrap="word", height=8, width=60, yscrollcommand=sb.set, padx=6, pady=4)
            tx.insert("1.0", _license_text())
            tx.config(state="disabled")
            tx.pack(side="left", fill="both", expand=True)
            sb.config(command=tx.yview)
            tk.Checkbutton(body, text=t["accept"], variable=ok, anchor="w", command=render_start).pack(fill="x", pady=(8, 0))
            tk.Button(bar, text=t["back"], width=11, command=lambda: go(-1)).pack(side="left")
            root._next = tk.Button(bar, text=t["next"], width=11, command=lambda: go(1), state="normal" if ok.get() else "disabled")
            root._next.pack(side="right")
        elif page[0] == 2:
            menu = t["win"] if sys.platform == "win32" else t["lin"]
            tk.Label(body, text=t["sc"], font=("TkDefaultFont", 14, "bold"), anchor="w").pack(fill="x")
            tk.Label(body, text=t["scdesc"] % menu, anchor="w", justify="left", wraplength=450).pack(fill="x", pady=(14, 10))
            tk.Checkbutton(body, text=t["sccheck"] % menu, variable=mk, anchor="w").pack(fill="x")
            tk.Button(bar, text=t["back"], width=11, command=lambda: go(-1)).pack(side="left")
            tk.Button(bar, text=t["next"], width=11, command=lambda: go(1)).pack(side="right")
        else:
            tk.Label(body, text=t["ready"], font=("TkDefaultFont", 14, "bold"), anchor="w").pack(fill="x")
            tk.Label(body, text=t["readysub"], anchor="w", justify="left", wraplength=450).pack(fill="x", pady=(14, 0))
            tk.Button(bar, text=t["back"], width=11, command=lambda: go(-1)).pack(side="left")
            tk.Button(bar, text=t["start"], width=11, command=finish).pack(side="right")

    def render_start():
        root._next.config(state="normal" if ok.get() else "disabled")

    render()
    root.protocol("WM_DELETE_WINDOW", root.destroy)  # closing = not accepted
    root.update_idletasks()
    x, y = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2, (root.winfo_screenheight() - root.winfo_reqheight()) // 3
    root.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
    root.mainloop()
    return result if result["done"] else {"cancel": True}
