from .i18n import T
from .deps import tk
import re
from .core import log_path
from .widgets import QuietTop


class HelpWindow:
    """Help > Trợ giúp: document-style window (white page, bold headings, Close button), laid out like VLC's help."""
    BOLD_RE = re.compile(r"\*\*(.+?)\*\*")

    def __init__(s, panel):
        from .dlg_color import HELP_DOC
        import tkinter.font as tkfont
        s.panel = panel
        s.top = t = QuietTop(panel.root)
        t.title(T("Trợ giúp"))
        t.geometry("560x560+%d+%d" % (panel.root.winfo_rootx() + 60, panel.root.winfo_rooty() + 30))
        t.minsize(440, 360)
        t.protocol("WM_DELETE_WINDOW", s.close)
        t.bind("<Escape>", lambda e: s.close())
        bar = tk.Frame(t, pady=10)
        bar.pack(side="bottom", fill="x")
        tk.Button(bar, text=T("Đóng"), width=11, command=s.close).pack(side="right", padx=14)
        body = tk.Frame(t, bd=1, relief="sunken")
        body.pack(side="top", fill="both", expand=True, padx=12, pady=(12, 0))
        sb = tk.Scrollbar(body)
        sb.pack(side="right", fill="y")
        fam, size = tkfont.nametofont("TkDefaultFont").actual("family"), tkfont.nametofont("TkDefaultFont").actual("size")
        size = abs(size) if size else 10
        tx = tk.Text(body, wrap="word", yscrollcommand=sb.set, padx=16, pady=12, relief="flat", bg="white", cursor="arrow",
                     highlightthickness=0, spacing2=2, font=(fam, size))  # Text defaults to a monospace font: use the UI font
        tx.pack(side="left", fill="both", expand=True)
        sb.config(command=tx.yview)
        tx.tag_config("h1", font=(fam, size + 6, "bold"), spacing1=2, spacing3=10)
        tx.tag_config("h2", font=(fam, size + 2, "bold"), spacing1=16, spacing3=5, foreground="#1a1a1a")
        tx.tag_config("p", spacing3=6)
        tx.tag_config("li", lmargin1=14, lmargin2=34, spacing3=4)
        tx.tag_config("tip", background="#eef4ff", lmargin1=12, lmargin2=12, rmargin=12, spacing1=6, spacing3=8)
        tx.tag_config("b", font=(fam, size, "bold"))
        for style, text in HELP_DOC:
            text = text.replace("%APPDATA%/NCV/logs/ncv.log", log_path() or "ncv.log")  # show the real path of this OS
            pos = 0
            for m in s.BOLD_RE.finditer(text):
                tx.insert("end", text[pos:m.start()], style)
                tx.insert("end", m.group(1), (style, "b") if style not in ("h1", "h2") else style)
                pos = m.end()
            tx.insert("end", text[pos:] + "\n", style)
        tx.config(state="disabled")
        tx.focus_set()

    def close(s):
        s.top.destroy()
        s.panel._hw = None
