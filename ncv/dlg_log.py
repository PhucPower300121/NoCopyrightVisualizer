import tkinter.font as tkfont
from .i18n import T
from .deps import tk, messagebox
import os
import re
from .core import _LOGLOCK, log, log_exc, log_path, open_path
from .widgets import QuietTop


def read_log_entries(max_bytes=600000):
    """Tail of the log file grouped into entries (a traceback stays attached to its header line)."""
    from .dlg_layout import LOG_ENTRY_RE
    p = log_path()
    if not p or not os.path.isfile(p):
        return []
    with open(p, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read().decode("utf-8", "replace")
    if size > max_bytes:
        data = data.split("\n", 1)[-1]
    out = []
    for line in data.splitlines():
        if LOG_ENTRY_RE.match(line) or not out:
            out.append(line)
        else:
            out[-1] += "\n" + line
    return out


def log_level(entry):
    m = re.match(r"^\S+ \S+ \[(\w+)\]", entry)
    return m.group(1) if m else "INFO"


def current_session(entries):
    for i in range(len(entries) - 1, -1, -1):
        if "=== SESSION START ===" in entries[i]:
            return entries[i:]
    return entries


DIAG_RULES = (  # (text to look for in the log (lower-case), advice shown to the user)
    ("failed to create opengl", T("GPU/driver không hỗ trợ OpenGL 4.3. Cập nhật driver card đồ họa (hoặc chạy app bằng GPU rời).")),
    ("shader program", T("Shader biên dịch lỗi (thường do driver/GPU cũ). Gửi dòng lỗi shader trong nhật ký cho nhà phát triển.")),
    ("track load failed", T("Có file nhạc không đọc được (hỏng hoặc định dạng không hỗ trợ). Thử chuyển sang MP3/WAV/OGG/FLAC chuẩn.")),
    ("audio mixer init failed", T("Không mở được thiết bị âm thanh. Kiểm tra loa/tai nghe mặc định của hệ thống và app khác đang chiếm thiết bị.")),
    ("silent 'dummy' driver", T("Máy không có thiết bị âm thanh nên NCV đang phát im lặng. Kiểm tra card âm thanh/driver; hiệu ứng hình và xuất video vẫn dùng được.")),
    ("ffmpeg check result: ok=false", T("FFmpeg không dùng được. Kiểm tra đường dẫn FFmpeg trong bảng Tạo video.")),
    ("render thread crashed", T("Luồng render bị lỗi, xem traceback trong nhật ký.")),
    ("render stall", T("Có lúc hình bị đứng. Giảm Độ phân giải/FPS tối đa hoặc đóng bớt ứng dụng nặng.")),
    ("eq processing failed", T("Xử lý EQ lỗi (thường do thiếu RAM với bài rất dài). Thử tắt EQ hoặc dùng bài ngắn hơn.")),
    ("memoryerror", T("Thiếu RAM. Đóng bớt ứng dụng hoặc dùng file ngắn hơn.")),
    ("logo mask build failed", T("Không tạo được logo: kiểm tra file ảnh/font của logo đó.")),
    ("background image failed", T("Ảnh nền không đọc được. Thử ảnh PNG/JPG khác.")),
    ("could not save", T("Không ghi được file. Kiểm tra quyền ghi/dung lượng ổ đĩa.")),
    ("unhandled exception", T("Có lỗi chưa được xử lý. Gửi nhật ký (nút Sao chép) cho nhà phát triển.")),
)


LOG_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) \[(\w+)\] \[([^\]]*)\] (.*)$")


PUNCT_RE = re.compile(r"""([,:=|])|(['"()\[\]{}])|([\\/])|((?<![A-Za-z0-9_.])\d+(?:\.\d+)*(?![A-Za-z0-9_]|\.\d))""")


_PUNCT_TAGS = {1: "punct_join", 2: "punct_wrap", 3: "punct_sep", 4: "punct_num"}


def log_segs(text, base):
    """Split text into [chars, tags, chars, tags, ...]: , : = | / quotes and brackets / path separators / standalone numbers get colour tags.
    A number glued to letters (mp3, H264, 1080p) or to a dot after a letter is left alone."""
    out, pos = [], 0
    for m in PUNCT_RE.finditer(text):
        if m.start() > pos:
            out += [text[pos:m.start()], base]
        out += [m.group(0), (_PUNCT_TAGS[m.lastindex],) + base]
        pos = m.end()
    if pos < len(text):
        out += [text[pos:], base]
    return out


def _log_font(win):
    """Font đơn cách dùng được. Bản đóng gói trên Linux có thể rơi vào font có ký tự rộng gấp đôi,
    khi đó Tk (Xft) giãn mọi chữ theo độ rộng lớn nhất -> đo thử, hỏng thì dùng font giao diện."""
    have = set(tkfont.families(win))
    base = tkfont.nametofont("TkFixedFont")
    size = base.cget("size")
    names = ("DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Consolas", "Menlo")
    for f in [tkfont.Font(win, family=n, size=size) for n in names if n in have] + [base]:
        if f.measure("0" * 10) <= f.metrics("linespace") * 7.5:  # bình thường ~0.5 chiều cao dòng mỗi ký tự
            return f
    return tkfont.nametofont("TkDefaultFont")


class LogDialog:
    """Help > Nhật ký trình chạy: line numbers, word wrap, coloured fields, filters, copy, clear, guided diagnosis."""

    def __init__(s, panel):
        import tkinter.font as tkfont
        s.panel = panel
        s.top = t = QuietTop(panel.root)
        t.title(T("Nhật ký trình chạy"))
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 40, panel.root.winfo_rooty() + 30))
        t.protocol("WM_DELETE_WINDOW", s.close)
        bar = tk.Frame(t, padx=8, pady=6)
        bar.pack(fill="x")
        s.v_err, s.v_ses = tk.BooleanVar(value=False), tk.BooleanVar(value=True)
        tk.Checkbutton(bar, text=T("Chỉ cảnh báo/lỗi"), variable=s.v_err, command=s.refresh).pack(side="left")
        tk.Checkbutton(bar, text=T("Phiên hiện tại"), variable=s.v_ses, command=s.refresh).pack(side="left", padx=(8, 0))
        for txt, cmd in ((T("Xóa"), s.clear), (T("Mở thư mục"), s.open_folder), (T("Sao chép"), s.copy), (T("Làm mới"), s.refresh), (T("Chẩn đoán"), s.diagnose)):
            tk.Button(bar, text=txt, command=cmd).pack(side="right", padx=2)
        tf = tk.Frame(t)
        tf.pack(fill="both", expand=True, padx=8)
        fnt = _log_font(t)
        s.txt = tk.Text(tf, width=110, height=28, wrap="word", font=fnt, state="disabled", foreground="#000000", padx=4)
        ys = tk.Scrollbar(tf, command=s.txt.yview)
        s.txt.config(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        s.txt.pack(side="left", fill="both", expand=True)
        n_w, sp = fnt.measure("00000"), fnt.measure(" ")
        # wrapped lines align under the text, not under the line number
        s.txt.tag_config("hang", lmargin1=0, lmargin2=n_w + 2 * sp)
        # one continuous vertical rule between the line numbers and the text (a child of the Text, so it spans the whole height)
        s.rule = tk.Frame(s.txt, bg="#c8c8c8", width=1)
        s.rule.place(x=4 + n_w + sp, y=0, relheight=1.0, width=1)
        s.txt.tag_config("ln", foreground="#8a8a8a")
        s.txt.tag_config("ts", foreground="#000000")
        s.txt.tag_config("thr", foreground="#1a9a2a")
        s.txt.tag_config("lv_INFO", foreground="#1565c0")
        s.txt.tag_config("lv_WARN", foreground="#b86e00")
        s.txt.tag_config("lv_ERROR", foreground="#c00000")
        s.txt.tag_config("msg_WARN", foreground="#b86e00")
        s.txt.tag_config("msg_ERROR", foreground="#c00000")
        s.txt.tag_config("punct_join", foreground="#b8860b")  # , : = |   (dark yellow)
        s.txt.tag_config("punct_wrap", foreground="#6a1b9a")  # ' " ( ) [ ] { }   (dark purple)
        s.txt.tag_config("punct_sep", foreground="#d6336c")  # \ /   path separators (pink)
        s.txt.tag_config("punct_num", foreground="#00838f")  # standalone numbers (teal)
        s.txt.tag_config("mk_start", foreground="#006400")  # === SESSION START ===   (dark green)
        s.txt.tag_config("mk_end", foreground="#8b0000")  # === SESSION END ===   (dark red)
        s.menu = tk.Menu(t, tearoff=0)
        s.menu.add_command(label=T("Sao chép"), accelerator="Ctrl+C", command=s.copy_sel)
        s.menu.add_command(label=T("Sao chép dòng này"), command=s.copy_line)
        s.menu.add_separator()
        s.menu.add_command(label=T("Chọn tất cả"), accelerator="Ctrl+A", command=s.select_all)
        s.menu.add_command(label=T("Sao chép tất cả"), command=s.copy)
        s._ctx_idx = "1.0"
        for ev in ("<Button-3>", "<Button-2>"):
            s.txt.bind(ev, s._popup)
        s.txt.bind("<Control-a>", lambda e: (s.select_all(), "break")[1])
        s.txt.tag_config("sel", background="#1a4fa0", foreground="#ffffff")
        s.txt.tag_raise("sel")  # nằm trên mọi tag màu -> chữ nào được chọn cũng trắng
        tk.Label(t, text=log_path() or T("(không ghi được nhật ký)"), fg="#666", anchor="w").pack(fill="x", padx=8, pady=(2, 6))
        s.refresh()

    def _entries(s):
        ent = read_log_entries()
        if s.v_ses.get():
            ent = current_session(ent)
        if s.v_err.get():
            ent = [e for e in ent if log_level(e) in ("WARN", "ERROR")]
        return ent

    def refresh(s):
        ent = s._entries()
        t = s.txt
        t.config(state="normal")
        t.delete("1.0", "end")
        n = 0
        for e in ent:
            lv = log_level(e)
            base = ("msg_" + lv, "hang") if lv in ("WARN", "ERROR") else ("hang",)
            for k, line in enumerate(e.split("\n")):
                n += 1
                args = ["%5d  " % n, ("ln", "hang")]
                m = LOG_LINE_RE.match(line) if k == 0 else None
                if m:
                    ts, lvl, th, msg = m.groups()
                    args += [ts, ("ts", "hang"), " [", ("hang",), lvl, ("lv_" + lvl, "hang"), "] ", ("hang",),
                             "[%s]" % th, ("thr", "hang"), " ", ("hang",)]
                    if "=== SESSION START ===" in msg:
                        args += [msg, ("mk_start", "hang")]
                    elif "=== SESSION END ===" in msg:
                        args += [msg, ("mk_end", "hang")]
                    else:
                        args += log_segs(msg, base)
                else:
                    args += log_segs(line, base)
                args += ["\n", ("hang",)]
                t.insert("end", *args)
        if not ent:
            t.insert("end", T("(trống)\n"))
        t.config(state="disabled")
        t.see("end")

    def diagnose(s):
        from .diag import DiagDialog
        DiagDialog(s.panel, s.top)

    def _popup(s, e):
        s.txt.focus_set()
        s._ctx_idx = s.txt.index("@%d,%d" % (e.x, e.y))
        s.menu.entryconfig(0, state="normal" if s.txt.tag_ranges("sel") else "disabled")
        try:
            s.menu.tk_popup(e.x_root, e.y_root)
        finally:
            s.menu.grab_release()

    def _clip(s, text):
        s.top.clipboard_clear()
        s.top.clipboard_append(text)

    def copy_sel(s):
        r = s.txt.tag_ranges("sel")
        if r:
            s._clip(s.txt.get(r[0], r[1]))

    def copy_line(s):
        s._clip(s.txt.get(s._ctx_idx + " linestart", s._ctx_idx + " lineend"))

    def select_all(s):
        s.txt.tag_add("sel", "1.0", "end-1c")

    def copy(s):
        s.top.clipboard_clear()
        s.top.clipboard_append("\n".join(s._entries()))

    def open_folder(s):
        d = os.path.dirname(log_path() or "")
        if not open_path(d):
            messagebox.showinfo("NCV", T("Không mở được trình quản lý file. Thư mục nhật ký:\n%s") % d, parent=s.top)

    def clear(s):
        if not messagebox.askyesno("NCV", T("Xóa toàn bộ nhật ký?"), parent=s.top):
            return
        try:
            with _LOGLOCK:
                open(log_path(), "w", encoding="utf-8").close()
        except OSError:
            log_exc("Could not clear log file")
        log("Log cleared by user")
        s.refresh()

    def close(s):
        s.top.destroy()
        s.panel._lgd = None


# ---- guided diagnosis: situation database (what the user sees, which log patterns matter, which probe reproduces it)
DIAG_ISSUES = (
    ("audio", T("Không có tiếng / nhạc không phát"), T("Bấm phát nhưng im lặng, hoặc nhạc không chạy."),
     ("track load failed", "audio mixer init failed", "eq processing failed")),
    ("lag", T("Hình bị giật hoặc đứng"), T("Visualizer chạy không mượt, thỉnh thoảng đứng hình."),
     ("render stall", "render thread crashed", "shader program")),
    ("file", T("Không mở được file nhạc hoặc playlist"), T("File báo lỗi khi mở, hoặc danh sách phát không nạp được bài nào."),
     ("track load failed", "could not read playlist", "opened playlist")),
    ("video", T("Xuất video bị lỗi hoặc không ra file"), T("Dựng video dừng giữa chừng, báo lỗi hoặc không thấy file."),
     ("encode finished", "encode: skipped", "ffmpeg check result: ok=false")),
    ("visual", T("Logo hoặc ảnh nền không hiện"), T("Logo biến mất, bị trống hoặc ảnh nền không lên."),
     ("logo mask build failed", "background image failed")),
    ("crash", T("App tự đóng hoặc bị treo"), T("App thoát đột ngột, treo hoặc văng khi đang dùng."),
     ("unhandled exception", "render thread crashed", "fatal python error", "windows fatal exception")),
    ("eq", T("Âm thanh bị méo hoặc vỡ tiếng"), T("Tiếng rè, vỡ hoặc to nhỏ bất thường, nhất là khi bật EQ."),
     ("eq processing failed", "memoryerror")),
    ("other", T("Vấn đề khác"), T("Không nằm trong các mục trên: quét toàn bộ, kể cả lỗi nhỏ."), ()),
)
