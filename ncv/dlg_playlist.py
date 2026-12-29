from .i18n import T
from .deps import tk
import os
import sys
from .widgets import QuietTop, lb_set


def make_reorderable(lb, move):
    """Listbox: kéo thả chuột và Ctrl+↑/↓ để đổi vị trí mục. move(i, j) -> bool (đã di chuyển)."""
    st = {"i": None}

    def press(e):
        st["i"] = lb.nearest(e.y) if lb.size() else None

    def motion(e):
        i = st["i"]
        if i is None or not lb.size():
            return "break"
        j = max(0, min(lb.size() - 1, lb.nearest(e.y)))
        if j != i and move(i, j):
            st["i"] = j
        return "break"

    def release(e):
        st["i"] = None

    def key(d):
        def h(e):
            sel = lb.curselection()
            if sel:
                move(sel[0], sel[0] + d)
            return "break"
        return h
    lb.bind("<ButtonPress-1>", press, add="+")
    lb.bind("<B1-Motion>", motion)
    lb.bind("<ButtonRelease-1>", release, add="+")
    lb.bind("<Control-Up>", key(-1))
    lb.bind("<Control-Down>", key(1))


class PlaylistDialog:
    """Trình quản lý danh sách phát: thêm nhạc, xóa hết, đổi thứ tự bằng nút ▲▼, Ctrl+↑/↓ hoặc kéo thả."""

    def __init__(s, panel):
        s.panel, s.app = panel, panel.app
        s._sig, s._cur = None, None
        s.top = t = QuietTop(panel.root)
        t.title(T("Quản lý danh sách phát"))
        t.transient(panel.root)
        t.minsize(360, 260)
        t.geometry("+%d+%d" % (panel.root.winfo_rootx() + 60, panel.root.winfo_rooty() + 40))
        t.protocol("WM_DELETE_WINDOW", s.close)
        body = tk.Frame(t, padx=10, pady=8)
        body.pack(fill="both", expand=True)
        mid = tk.Frame(body)
        mid.pack(fill="both", expand=True)
        s.lb = tk.Listbox(mid, width=56, height=16, exportselection=False, activestyle="none")
        sb = tk.Scrollbar(mid, command=s.lb.yview)
        s.lb.config(yscrollcommand=sb.set)
        s.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        ar = tk.Frame(mid)
        ar.pack(side="left", padx=(6, 0), anchor="n")
        tk.Button(ar, text="▲", width=3, command=lambda: s._step(-1)).pack(pady=(0, 4))
        tk.Button(ar, text="▼", width=3, command=lambda: s._step(1)).pack()
        row = tk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        tk.Button(row, text=T("Thêm nhạc"), width=12, command=s.app.open_dialog).pack(side="left")
        tk.Button(row, text=T("Mở danh sách"), width=12, command=s.panel.open_wpl).pack(side="left", padx=(6, 0))
        tk.Button(row, text=T("Lưu danh sách"), width=12, command=s.panel.save_wpl).pack(side="left", padx=(6, 0))
        tk.Button(row, text=T("Xóa hết"), width=10, command=s.panel.clear_list).pack(side="right")
        tk.Label(body, text=T("Kéo thả hoặc Ctrl+↑/↓ để sắp xếp · Nhấp đúp để phát · Nhấp chuột phải để xem thêm"), fg="#666").pack(anchor="w", pady=(6, 0))
        make_reorderable(s.lb, s._move)

        s.lb.bind("<Button-2>" if sys.platform == "darwin" else "<Button-3>", lambda e: s.panel.track_menu(s.lb, e))
        s.lb.bind("<Delete>", lambda e: s.lb.curselection() and s.panel.remove_track(s.lb.curselection()[0]))
        s.sync()

    def _move(s, i, j):
        if s.panel.apply_move(s.lb, i, j):
            s._sig = tuple(s.app.player.tracks)
            s._cur = s.app.player.cur
            s.mark()
            return True
        return False

    def _step(s, d):
        sel = s.lb.curselection()
        if sel:
            s._move(sel[0], sel[0] + d)
        s.lb.focus_set()

    def mark(s):
        cur = s.app.player.cur
        base = s.lb.cget("bg")
        for k in range(s.lb.size()):
            s.lb.itemconfig(k, bg="#cfe3ff" if k == cur else base)

    def sync(s):
        pl = s.app.player
        sig = tuple(pl.tracks)
        if sig != s._sig:
            sel = s.lb.curselection()
            lb_set(s.lb, [os.path.basename(p) for p in sig])
            s.lb.selection_clear(0, "end")
            if sel and sel[0] < len(sig):
                s.lb.selection_set(sel[0])
            s._sig, s._cur = sig, None
        if s._cur != pl.cur:
            s._cur = pl.cur
            s.mark()

    def close(s):
        s.top.destroy()
        s.panel._pd = None
