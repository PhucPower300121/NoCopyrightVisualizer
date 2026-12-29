from .core import log_exc
import sys
from .i18n import T
from .deps import np, tk
import tkinter.font as _tkfont
import base64
import time
from .ffenc import CONT_AUDIO


FLAT_INK, FLAT_OFF, FLAT_TRACK = "#000000", "#9a9a9a", "#b9b9b9"


PRIMARY_TEXTS = frozenset({"OK", T("Đóng"), T("Lưu"), "Start encode", T("Tiếp tục")})  # the encouraged action of a dialog: always a black pill


def _tint(w, color, amount):
    """`color` darkened by `amount` (0..1); works with named system colors too."""
    try:
        r, g, b = [v >> 8 for v in w.winfo_rgb(color)]
    except tk.TclError:
        r = g = b = 217
    f = 1.0 - amount
    return "#%02x%02x%02x" % (int(r * f), int(g * f), int(b * f))


_IMG_CACHE = {}


def _capsule_image(w, h, fill, line, bw=1.25):
    """Anti-aliased pill (fully round ends; a circle when w == h) as a Tk image. Coverage per pixel comes from the signed distance to
    the shape, so edges are smooth and crisp. fill/line are (r, g, b); bw = border width in px (0 = no border)."""
    from .about import _png_bytes
    key = (w, h, fill, line, bw)
    img = _IMG_CACHE.get(key)
    if img is None:
        ys, xs = np.mgrid[0:h, 0:w]
        px, py = xs + 0.5, ys + 0.5
        r = (min(w, h) - 2) / 2.0  # 1px margin around the shape
        cx = np.clip(px, 1 + r, w - 1 - r)
        sdf = np.hypot(px - cx, py - h / 2.0) - r  # < 0 inside
        a_out = np.clip(0.5 - sdf, 0.0, 1.0)
        a_in = np.clip(0.5 - (sdf + bw), 0.0, 1.0) if bw > 0 else a_out
        ring = (a_out - a_in)[..., None]
        rgb = (np.array(line, np.float32) * ring + np.array(fill, np.float32) * a_in[..., None]) / np.maximum(a_out, 1e-6)[..., None]
        arr = np.empty((h, w, 4), np.uint8)
        arr[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
        arr[..., 3] = np.clip(a_out * 255.0 + 0.5, 0, 255).astype(np.uint8)
        img = tk.PhotoImage(data=base64.b64encode(_png_bytes(arr)).decode("ascii"))
        if len(_IMG_CACHE) > 300:
            _IMG_CACHE.clear()  # widgets keep their own reference to the image they show
        _IMG_CACHE[key] = img
    return img


# tk::MenuUnpost {} không đóng được menu thả từ thanh menu trên X11, nên tự duyệt và gỡ mọi menu đang hiện
_MENU_TCL = r"""
proc ::ncv_close_menus {} {
    catch {tk::MenuUnpost $::tk::Priv(menuBar)}
    set stack [list .]
    while {[llength $stack]} {
        set w [lindex $stack end]
        set stack [lreplace $stack end end]
        lappend stack {*}[winfo children $w]
        if {[winfo class $w] ne "Menu"} continue
        if {[$w cget -type] eq "menubar"} {
            catch {$w postcascade none}
            catch {$w activate none}
        } elseif {[winfo ismapped $w]} {
            catch {$w unpost}
        }
    }
    foreach g [grab current] {
        if {[winfo class $g] eq "Menu"} {grab release $g}
    }
    set ::tk::Priv(popup) {}
    set ::tk::Priv(menuBar) {}
    set ::tk::Priv(postedMb) {}
}
# Nhấp lại đúng mục đang mở trên thanh menu thì đóng (Tk trên Linux không có sẵn)
if {[tk windowingsystem] eq "x11" && [info commands ::tk::ncv_down] eq ""} {
    auto_load ::tk::MenuButtonDown
    auto_load ::tk::MenuInvoke
    set ::ncv_swallow 0
    rename ::tk::MenuButtonDown ::tk::ncv_down
    rename ::tk::MenuInvoke ::tk::ncv_invoke
    proc ::tk::MenuButtonDown menu {
        set ::ncv_swallow 0
        if {[$menu cget -type] eq "menubar"} {
            # sau khi đóng, mục trên thanh không còn "active" nếu chuột chưa di chuyển: chọn lại theo vị trí chuột
            $menu activate @[expr {[winfo pointerx $menu] - [winfo rootx $menu]}],[expr {[winfo pointery $menu] - [winfo rooty $menu]}]
            set i [$menu index active]
            if {$i ne "none" && $i ne "" && [$menu type $i] eq "cascade"} {
                set sub [$menu entrycget $i -menu]
                if {[winfo exists $sub] && [winfo ismapped $sub]} {
                    set ::ncv_swallow 1
                    ::ncv_close_menus
                    return
                }
            }
        }
        ::tk::ncv_down $menu
    }
    proc ::tk::MenuInvoke {w buttonRelease} {
        if {$buttonRelease && $::ncv_swallow} {
            set ::ncv_swallow 0
            return
        }
        ::tk::ncv_invoke $w $buttonRelease
    }
}
"""


def close_menus(widget):
    """Đóng mọi menu đang mở (thanh menu và menu ngữ cảnh)."""
    try:
        if sys.platform == "win32":
            widget.tk.eval("tk::MenuUnpost {}")
        else:
            widget.tk.eval("::ncv_close_menus")
    except tk.TclError:
        log_exc("Could not close menus")


def install_menu_fixes(widget):
    widget.tk.eval(_MENU_TCL)


class QuietTop(tk.Toplevel):
    """Toplevel ẩn trong lúc dựng widget, chỉ hiện khi đã đo xong kích thước -> không nhấp nháy cửa sổ to rồi co lại."""

    def __init__(s, *a, **kw):
        super().__init__(*a, **kw)
        close_menus(s)
        s.withdraw()
        s.after_idle(s._reveal)

    def _reveal(s):
        try:
            s.update_idletasks()
            s.deiconify()
        except tk.TclError:
            pass


class FlatBase(tk.Canvas):
    """Canvas widget with the parent's background, no border and a shared enable/disable + hover model."""
    _OWN = frozenset()

    def __init__(s, master, state="normal", **kw):
        bg = kw.pop("bg", None) or kw.pop("background", None)
        if not bg:
            try:
                bg = master.cget("bg")
            except tk.TclError:
                bg = "#d9d9d9"
        s._bgc, s._state, s._hover = bg, state, False
        kw.setdefault("cursor", "hand2" if state != "disabled" else "")
        super().__init__(master, bg=bg, highlightthickness=0, bd=0, takefocus=0, **kw)
        s.bind("<Enter>", s._enter, add="+")
        s.bind("<Leave>", s._leave, add="+")
        s.bind("<Configure>", s._draw, add="+")
        s.bind("<Destroy>", s._gone, add="+")

    # --- tk-style option handling
    def configure(s, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        own = {k: kw.pop(k) for k in list(kw) if k in s._OWN}
        if kw:
            tk.Canvas.configure(s, **kw)
        if own:
            if "state" in own:
                s._state = own["state"]
                tk.Canvas.configure(s, cursor="" if s._state == "disabled" else s._cursor())
                s._hover = s._hover and s._state != "disabled"
            s._apply(own)
        s._draw()
    config = configure

    def cget(s, key):
        if key == "state":
            return s._state
        if key in s._OWN:
            return s._get(key)
        return tk.Canvas.cget(s, key)

    def __setitem__(s, key, value):
        s.configure(**{key: value})

    def _cursor(s):
        return "hand2"

    def _apply(s, own):
        pass

    def _get(s, key):
        return None

    @property
    def enabled(s):
        return s._state != "disabled"

    def _rgb(s, color):
        try:
            return tuple(v >> 8 for v in s.winfo_rgb(color))
        except tk.TclError:
            return (217, 217, 217)

    def _enter(s, e=None):
        if s.enabled:
            s._hover = True
            s._draw()

    def _leave(s, e=None):
        s._hover = False
        s._draw()

    def _gone(s, e=None):
        pass

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        pass

    def _px(s, name, default):
        try:
            return int(float(tk.Canvas.cget(s, name)))
        except (tk.TclError, ValueError):
            return default


class PillButton(FlatBase):
    """Pill-shaped button. Normal: black border and text on the app background. Hover: the background darkens slightly.
    Pressed: black fill, white text. A primary button (OK, Đóng, Lưu... the encouraged action) is black with white text at all times."""
    _OWN = frozenset({"text", "state", "command", "width"})

    def __init__(s, master, text="", command=None, width=None, height=None, state="normal", font=None, primary=None, **kw):
        for k in ("padx", "pady", "relief", "bd", "borderwidth", "anchor", "justify", "default", "overrelief", "activebackground",
                  "activeforeground", "fg", "foreground", "highlightbackground", "image", "compound"):
            kw.pop(k, None)
        s._font = _tkfont.Font(root=master, font=font) if font else _tkfont.nametofont("TkDefaultFont")
        s._text, s._cmd, s._wch, s._hh, s._down = text, command, width, height, False
        s._primary = (text in PRIMARY_TEXTS) if primary is None else bool(primary)
        super().__init__(master, state=state, **kw)
        s._fit()
        s.bind("<ButtonPress-1>", s._press, add="+")
        s.bind("<ButtonRelease-1>", s._release, add="+")

    def _fit(s):
        f = s._font
        w = f.measure("0") * int(s._wch) + 22 if s._wch else f.measure(s._text) + 34
        h = s._hh or max(26, f.metrics("linespace") + 12)
        tk.Canvas.configure(s, width=w, height=h)

    def _apply(s, own):
        if "text" in own:
            s._text = own["text"]
        if "command" in own:
            s._cmd = own["command"]
        if "width" in own:
            s._wch = own["width"]
        s._fit()

    def _get(s, key):
        return {"text": s._text, "command": s._cmd, "width": s._wch}.get(key)

    def _press(s, e=None):
        if s.enabled:
            s._down = True
            s._draw()

    def _release(s, e=None):
        was, s._down = s._down, False
        inside = was and s.enabled and e is not None and 0 <= e.x < s.winfo_width() and 0 <= e.y < s.winfo_height()
        s._draw()  # redraw first: the command may close the dialog this button lives in
        if inside:
            s.invoke()

    def invoke(s):
        if s.enabled and s._cmd:
            return s._cmd()

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        w, h = s.winfo_width(), s.winfo_height()
        if w < 4 or h < 4:
            w, h = s._px("width", 60), s._px("height", 26)
        dis = not s.enabled
        hover = s._hover and not dis
        down = s._down and hover  # pressed look only while the pointer is still over the button
        if dis:
            fill, line, ink = s._bgc, FLAT_OFF, FLAT_OFF
        elif s._primary:  # black; a touch lighter on hover, lighter still while pressed
            fill = "#555555" if down else ("#333333" if hover else FLAT_INK)
            line, ink = FLAT_INK, "#ffffff"
        elif down:
            fill, line, ink = FLAT_INK, FLAT_INK, "#ffffff"
        else:
            fill, line, ink = (_tint(s, s._bgc, 0.09) if hover else s._bgc), FLAT_INK, FLAT_INK
        s.delete("all")
        s._img = _capsule_image(w, h, s._rgb(fill), s._rgb(line), 1.3)
        s.create_image(0, 0, image=s._img, anchor="nw")
        s.create_text(w / 2.0, h / 2.0, text=s._text, font=s._font, fill=ink)


class SlideBar(tk.Canvas):
    """Thanh chờ không xác định: khối xanh dài trượt từ mép trái sang mép phải, ra khỏi mép rồi lại trượt từ trái. API giống ttk.Progressbar: start() / stop()."""
    BLOCK, PERIOD = 0.42, 1.5  # chiều dài khối (tỉ lệ bề rộng thanh), giây cho một lượt

    def __init__(s, parent, height=14, **kw):
        super().__init__(parent, height=height, highlightthickness=1, highlightbackground="#bcbcbc", bg="#e6e6e6", bd=0, **kw)
        s._blk = s.create_rectangle(0, 0, 0, height, fill="#06b025", width=0)
        s._job = None
        s._t0 = 0.0

    def start(s, *_):
        s._t0 = time.perf_counter()
        if s._job is None:
            s._step()

    def stop(s):
        if s._job is not None:
            try:
                s.after_cancel(s._job)
            except tk.TclError:
                pass
            s._job = None

    def _step(s):
        try:
            w, h = max(s.winfo_width(), 1), max(s.winfo_height(), 1)
            bw = w * s.BLOCK
            p = ((time.perf_counter() - s._t0) % s.PERIOD) / s.PERIOD
            x = -bw + p * (w + bw)
            s.coords(s._blk, max(x, 0), 0, min(x + bw, w), h)  # kẹp trong thanh: vào từ mép trái, biến mất ở mép phải
            s._job = s.after(16, s._step)
        except tk.TclError:
            s._job = None


class IconButton(FlatBase):
    """Flat button with a vector icon (prev / next / play / pause) drawn from polygons, so it scales cleanly and has no text glyph."""
    _OWN = frozenset({"state", "command", "icon"})

    def __init__(s, master, icon="play", command=None, width=38, height=30, state="normal", **kw):
        s._icon, s._cmd, s._down = icon, command, False
        super().__init__(master, state=state, width=width, height=height, **kw)
        s.bind("<ButtonPress-1>", lambda e: (setattr(s, "_down", s.enabled), s._draw()), add="+")
        s.bind("<ButtonRelease-1>", s._release, add="+")

    def set_icon(s, icon):
        if icon != s._icon:
            s._icon = icon
            s._draw()

    def _apply(s, own):
        s._icon = own.get("icon", s._icon)
        s._cmd = own.get("command", s._cmd)

    def _release(s, e=None):
        was, s._down = s._down, False
        inside = was and s.enabled and e is not None and 0 <= e.x < s.winfo_width() and 0 <= e.y < s.winfo_height()
        s._draw()
        if inside and s._cmd:
            s._cmd()

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        w, h = s.winfo_width(), s.winfo_height()
        if w < 4 or h < 4:
            w, h = s._px("width", 38), s._px("height", 30)
        dis = not s.enabled
        hover = s._hover and not dis
        down = s._down and hover  # pressed look only while the pointer is still over the button
        ink = "#ffffff" if down else (FLAT_OFF if dis else FLAT_INK)
        s.delete("all")
        if down or hover:
            col = s._rgb(FLAT_INK if down else _tint(s, s._bgc, 0.09))
            s._img = _capsule_image(w, h, col, col, 0)
            s.create_image(0, 0, image=s._img, anchor="nw")
        cx, cy, u = w / 2.0, h / 2.0, min(w, h) * 0.26
        k, shapes = s._icon, []
        if k.startswith("repeat"):  # 0 = không lặp (mờ, gạch chéo), 1 = cả danh sách, 2 = một bài
            c = "#9a9a9a" if k == "repeat0" and not down else ink
            a, b = u * 1.35, u * .85
            s.create_line(cx - a, cy + b * .2, cx - a, cy - b, cx + a * .85, cy - b, fill=c, width=2, arrow="last", arrowshape=(5, 6, 3))
            s.create_line(cx + a, cy - b * .2, cx + a, cy + b, cx - a * .85, cy + b, fill=c, width=2, arrow="last", arrowshape=(5, 6, 3))
            if k == "repeat2":
                s.create_text(cx, cy, text="1", fill=c, font=("TkDefaultFont", -int(u * 1.5), "bold"))
            elif k == "repeat0":
                s.create_line(cx - u, cy + u * 1.2, cx + u, cy - u * 1.2, fill=c, width=2)
        if k == "add":  # nốt nhạc kèm dấu cộng
            s.create_oval(cx - u * 1.3, cy + u * .25, cx - u * .2, cy + u * 1.1, fill=ink, outline=ink)
            s.create_line(cx - u * .3, cy + u * .6, cx - u * .3, cy - u * 1.1, cx + u * .4, cy - u * .8, fill=ink, width=2)
            s.create_line(cx + u * .4, cy + u * .45, cx + u * 1.6, cy + u * .45, fill=ink, width=2)
            s.create_line(cx + u, cy - u * .15, cx + u, cy + u * 1.05, fill=ink, width=2)
        if k == "play":
            shapes = [[cx - u * 0.6, cy - u, cx - u * 0.6, cy + u, cx + u, cy]]
        elif k == "pause":
            shapes = [[cx - u * 0.85, cy - u, cx - u * 0.25, cy - u, cx - u * 0.25, cy + u, cx - u * 0.85, cy + u],
                      [cx + u * 0.25, cy - u, cx + u * 0.85, cy - u, cx + u * 0.85, cy + u, cx + u * 0.25, cy + u]]
        elif k == "prev":
            shapes = [[cx - u, cy - u, cx - u * 0.6, cy - u, cx - u * 0.6, cy + u, cx - u, cy + u],
                      [cx + u, cy - u, cx + u, cy + u, cx - u * 0.35, cy]]
        elif k == "next":
            shapes = [[cx + u, cy - u, cx + u * 0.6, cy - u, cx + u * 0.6, cy + u, cx + u, cy + u],
                      [cx - u, cy - u, cx - u, cy + u, cx + u * 0.35, cy]]
        for pts in shapes:
            s.create_polygon(pts, fill=ink, outline=ink)


class ColorDot(FlatBase):
    """Round colour preview (anti-aliased circle with a black outline). config(bg=...) changes the colour, like the Label it replaces."""
    _OWN = frozenset({"bg", "background", "color", "state"})

    def __init__(s, master, color="#000000", size=24, **kw):
        s._color = color
        kw.setdefault("cursor", "")
        super().__init__(master, width=size, height=size, **kw)

    def _apply(s, own):
        c = own.get("bg") or own.get("background") or own.get("color")
        if c:
            s._color = c

    def _get(s, key):
        return s._color

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        w, h = s.winfo_width(), s.winfo_height()
        if w < 4 or h < 4:
            w, h = s._px("width", 24), s._px("height", 24)
        s.delete("all")
        s._img = _capsule_image(w, h, s._rgb(s._color), (0, 0, 0), 1.3)
        s.create_image(0, 0, image=s._img, anchor="nw")


class _Toggle(FlatBase):
    """Shared by the flat tick box and radio: indicator on the left, wrapped text on the right, bound to a Tk variable."""
    _OWN = frozenset({"text", "state", "command", "variable", "wraplength"})
    BOX = 14

    def __init__(s, master, text="", variable=None, command=None, state="normal", wraplength=0, font=None, **kw):
        for k in ("anchor", "justify", "padx", "pady", "relief", "bd", "borderwidth", "indicatoron", "selectcolor", "fg", "foreground",
                  "activebackground", "activeforeground", "highlightbackground", "onvalue", "offvalue", "image", "compound"):
            kw.pop(k, None)
        s._font = _tkfont.Font(root=master, font=font) if font else _tkfont.nametofont("TkDefaultFont")
        s._text, s._cmd, s._wrap = text, command, int(wraplength or 0)
        s._var, s._tid = variable if variable is not None else tk.BooleanVar(master=master), None
        kw.setdefault("width", 1)
        kw.setdefault("height", 1)
        super().__init__(master, state=state, **kw)
        s._trace()
        s._redraw_safe()  # đo + đặt đúng kích thước ngay, không chờ <Configure>
        s.bind("<ButtonRelease-1>", s._release, add="+")

    def _trace(s):
        try:
            s._tid = s._var.trace_add("write", lambda *a: s._redraw_safe())
        except tk.TclError:
            s._tid = None

    def _gone(s, e=None):
        if e is not None and e.widget is not s:
            return
        try:
            if s._tid:
                s._var.trace_remove("write", s._tid)
        except tk.TclError:
            pass
        s._tid = None

    def _redraw_safe(s):
        try:
            s._draw()
        except tk.TclError:
            pass

    def _apply(s, own):
        if "text" in own:
            s._text = own["text"]
        if "command" in own:
            s._cmd = own["command"]
        if "wraplength" in own:
            s._wrap = int(own["wraplength"] or 0)
        if "variable" in own:
            s._gone()
            s._var = own["variable"]
            s._trace()

    def _get(s, key):
        return {"text": s._text, "command": s._cmd, "variable": s._var, "wraplength": s._wrap}.get(key)

    def _release(s, e=None):
        if s.enabled and e is not None and 0 <= e.x < s.winfo_width() and 0 <= e.y < s.winfo_height():
            s.invoke()

    def invoke(s):
        if not s.enabled:
            return
        s._toggle()
        if s._cmd:
            return s._cmd()

    def _on(s):
        return False

    def _toggle(s):
        pass

    def _glyph(s, x, y, size, ink, on, hot):
        pass

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        dis = not s.enabled
        ink = FLAT_OFF if dis else FLAT_INK
        s.delete("all")
        b = s.BOX
        tid = s.create_text(b + 8, 1, text=s._text, anchor="nw", font=s._font, fill=ink, width=s._wrap or 0)
        x0, y0, x1, y1 = s.bbox(tid) or (b + 8, 1, b + 8, 1)
        first = s._font.metrics("linespace")
        s._glyph(1, 1 + max(0, (first - b) // 2), b, ink, s._on(), s._hover and not dis)
        w, h = max(x1 + 2, b + 4), max(y1 + 2, b + 4)
        if (w, h) != (s._px("width", 0), s._px("height", 0)):
            tk.Canvas.configure(s, width=w, height=h)


class FlatCheck(_Toggle):
    def _on(s):
        try:
            return bool(s._var.get())
        except (tk.TclError, ValueError):
            return False

    def _toggle(s):
        v = not s._on()
        s._var.set(v if isinstance(s._var, tk.BooleanVar) else int(v))

    def _glyph(s, x, y, b, ink, on, hot):
        s.create_rectangle(x, y, x + b - 1, y + b - 1, outline=ink, width=2 if hot else 1, fill=ink if on else s._bgc)
        if on:
            s.create_line(x + 3, y + b * 0.52, x + b * 0.42, y + b - 4, x + b - 3, y + 3, fill="#ffffff", width=2)


class FlatRadio(_Toggle):
    def __init__(s, master, value=None, **kw):
        s._value = value
        super().__init__(master, **kw)

    def _on(s):
        try:
            return str(s._var.get()) == str(s._value)
        except tk.TclError:
            return False

    def _toggle(s):
        s._var.set(s._value)

    def _glyph(s, x, y, b, ink, on, hot):
        s.create_oval(x, y, x + b - 1, y + b - 1, outline=ink, width=2 if hot else 1, fill=s._bgc)
        if on:
            s.create_oval(x + 4, y + 4, x + b - 5, y + b - 5, outline=ink, fill=ink)


class FlatScale(FlatBase):
    """Flat slider: thin track, black knob, value shown above (horizontal) or at the left (vertical). Click or drag anywhere on it.
    Like tk.Scale, set() calls `command` when the value changes. M is the margin the knob keeps from both ends."""
    _OWN = frozenset({"state", "command", "from_", "to", "resolution", "length", "showvalue"})
    M = 10

    def __init__(s, master, from_=0, to=100, resolution=1, orient="horizontal", length=100, showvalue=1, command=None, state="normal", **kw):
        for k in ("width", "sliderlength", "tickinterval", "troughcolor", "relief", "bd", "borderwidth", "label", "digits", "bigincrement",
                  "repeatdelay", "repeatinterval", "activebackground", "highlightbackground", "sliderrelief", "variable", "fg", "foreground"):
            kw.pop(k, None)
        s._from, s._to, s._res = float(from_), float(to), float(resolution) or 1.0
        s._vert, s._len, s._show, s._cmd = str(orient).startswith("v"), int(length), bool(showvalue), command
        s._val = s._from
        s._font = _tkfont.nametofont("TkDefaultFont")
        s.center, s.curve = False, None  # center: rãnh dọc ở giữa; curve(canvas, w, h): vẽ thêm lớp nền (đường nối các núm của EQ)
        s.hover_knob, s._dragging = False, False  # hover_knob=True: chỉ hiện nút tròn khi rê chuột vào / đang kéo
        super().__init__(master, state=state, **kw)
        s._size()
        s.bind("<ButtonPress-1>", lambda e: s._set_drag(True), add="+")
        s.bind("<ButtonRelease-1>", lambda e: s._set_drag(False), add="+")
        s.bind("<ButtonPress-1>", s._mouse, add="+")
        s.bind("<B1-Motion>", s._mouse, add="+")

    def knob_xy(s):
        """Toạ độ tâm núm (trong canvas này)."""
        w, h, m = s.winfo_width(), s.winfo_height(), s.M
        if w < 4 or h < 4:
            w, h = s._px("width", 18), s._px("height", s._len)
        span = (s._to - s._from) or 1.0
        frac = min(max((s._val - s._from) / span, 0.0), 1.0)
        if s._vert:
            return (w / 2.0 if s.center else w - 12), m + frac * (h - 2 * m)
        return m + frac * (w - 2 * m), h - 10

    def _set_drag(s, v):
        s._dragging = v
        s._draw()

    def _size(s):
        t = s._font.metrics("linespace")
        if s._vert:
            tk.Canvas.configure(s, width=18 + (s._font.measure("-00.0") + 6 if s._show else 0), height=s._len)
        else:
            tk.Canvas.configure(s, width=s._len, height=22 + (t if s._show else 0))

    def _apply(s, own):
        s._from = float(own.get("from_", s._from))
        s._to = float(own.get("to", s._to))
        s._res = float(own.get("resolution", s._res)) or s._res
        s._len = int(own.get("length", s._len))
        s._show = bool(own.get("showvalue", s._show))
        s._cmd = own.get("command", s._cmd)
        s._val = min(max(s._val, min(s._from, s._to)), max(s._from, s._to))
        s._size()

    def _get(s, key):
        return {"from_": s._from, "to": s._to, "resolution": s._res, "length": s._len, "showvalue": int(s._show), "command": s._cmd}.get(key)

    def _decimals(s):
        r = s._res
        if r >= 1 and float(r).is_integer():
            return 0
        n = 0
        while n < 6 and abs(round(r, n) - r) > 1e-9:
            n += 1
        return max(n, 1) if r < 1 else n

    def _fmt(s, v):
        d = s._decimals()
        return ("%d" % round(v)) if d == 0 else ("%.*f" % (d, v))

    def get(s):
        v = s._val
        return int(round(v)) if (s._res >= 1 and float(s._res).is_integer()) else v

    def set(s, v):
        lo, hi = min(s._from, s._to), max(s._from, s._to)
        v = min(max(float(v), lo), hi)
        v = s._from + round((v - s._from) / s._res) * s._res  # snap to the resolution
        v = round(min(max(v, lo), hi), 6)
        changed, s._val = v != s._val, v
        s._draw()
        if changed and s._cmd:
            s._cmd(s._fmt(v))

    def _mouse(s, e):
        if not s.enabled:
            return
        w, h, m = s.winfo_width(), s.winfo_height(), s.M
        if s._vert:
            frac = (e.y - m) / float(max(1, h - 2 * m))
        else:
            frac = (e.x - m) / float(max(1, w - 2 * m))
        frac = min(max(frac, 0.0), 1.0)
        s.set(s._from + frac * (s._to - s._from))

    def _draw(s, e=None):
        if not s.winfo_exists():  # the widget (or its dialog) was destroyed, e.g. by its own command
            return
        w, h, m = s.winfo_width(), s.winfo_height(), s.M
        if w < 4 or h < 4:
            w, h = s._px("width", 100), s._px("height", 22)
        dis = not s.enabled
        ink = FLAT_OFF if dis else FLAT_INK
        span = (s._to - s._from) or 1.0
        frac = min(max((s._val - s._from) / span, 0.0), 1.0)
        r = 8 if (s._hover and not dis) else 7
        s.delete("all")
        if s._vert:
            tx = w / 2.0 if s.center else w - 12
            ky = m + frac * (h - 2 * m)
            top = s.curve(s, w, h) if s.curve is not None else None  # lớp nền (vùng tối) nằm dưới rãnh
            s.create_line(tx, m, tx, h - m, fill="#6e6e6e" if top else FLAT_TRACK, width=2)
            if top:
                top()  # đường nối nằm trên rãnh, dưới núm
            s.create_oval(tx - r, ky - r, tx + r, ky + r, fill=ink, outline=ink)
            if s._show:
                s.create_text(tx - r - 4, ky, text=s._fmt(s._val), anchor="e", font=s._font, fill=ink)
        else:
            ty = h - 10
            kx = m + frac * (w - 2 * m)
            s.create_line(m, ty, w - m, ty, fill=FLAT_TRACK, width=2)
            s.create_line(m, ty, kx, ty, fill=ink, width=2)
            if not s.hover_knob or s._dragging or (s._hover and not dis):
                s.create_oval(kx - r, ty - r, kx + r, ty + r, fill=ink, outline=ink)
            if s._show:
                s.create_text(kx, 2, text=s._fmt(s._val), anchor="n", font=s._font, fill=ink)


tk.Button, tk.Checkbutton, tk.Radiobutton, tk.Scale = PillButton, FlatCheck, FlatRadio, FlatScale  # flat look for every dialog


CODEC_DESC = {
    "H.264": T("H.264: nhanh, tương thích gần như mọi nơi (khuyên dùng)."),
    "AV1": T("AV1: nhỏ hơn ở cùng chất lượng nhưng dựng chậm hơn; vài trình phát cũ không mở được."),
    "MP3": T("MP3 (192 kbps): nhỏ, phổ biến."),
    "WAV": T("WAV (PCM): không nén, đúng chất lượng gốc nhưng dung lượng lớn nhất."),
    "OGG": T("OGG Vorbis: chất lượng tốt, dung lượng nhỏ."),
}


def engine_tip(key, extend_available=True):
    """Tooltip of the encoder dropdown: every option, plus what the current choice does to the other boxes."""
    t = T("Native FFmpeg: dùng FFmpeg đi kèm app (imageio-ffmpeg).\n")
    if extend_available:
        t += T("Extend FFmpeg: dùng FFmpeg cài trên máy (Windows: nếu không có trong PATH sẽ hỏi vị trí ffmpeg.exe; nút ... để chọn lại).\n")
    t += T("Native MJPEG: tự ghi AVI, không cần FFmpeg nhưng dung lượng lớn.")
    if not extend_available:
        t += T("\nExtend FFmpeg cần đường dẫn riêng nên chỉ chọn trong bảng Tạo video.")
    now = {"native": T("Đang chọn Native FFmpeg: chọn được H.264/AV1 và MP4/MKV, âm thanh tùy định dạng."),
           "extend": T("Đang chọn Extend FFmpeg: app đọc bản FFmpeg trên máy và chỉ hiện codec mà bản đó mã hóa được."),
           "mjpeg": T("Đang chọn Native MJPEG: ba ô Video, Audio, Định dạng bị khóa thành MJPEG, PCM (WAV), AVI.")}[key]
    return t + "\n" + now


def codec_tip(kind, mjpeg, container="MP4", vc_avail=None, ac_ok=None):
    """Tooltip of the video / audio / container dropdowns. It follows the state of the dropdowns: MJPEG locks them, the container
    decides the audio codecs, and (in the video dialog) the FFmpeg in use decides what is offered at all."""
    ct = (container or "MP4").upper()
    if kind == "video":
        if mjpeg:
            return (T("Video: MJPEG (cố định).\nNative MJPEG chỉ ghi hình dạng MJPEG nên không có lựa chọn khác, dung lượng lớn hơn H.264/AV1 nhiều.\n"
                    "Đổi sang Native FFmpeg để chọn H.264 hoặc AV1."))
        t = CODEC_DESC["H.264"] + "\n" + CODEC_DESC["AV1"]
        if vc_avail is not None:
            t += T("\nFFmpeg đang dùng mã hóa được: %s.") % (" / ".join(vc_avail) or T("không codec nào"))
            for n in ("H.264", "AV1"):
                if n not in vc_avail:
                    t += T("\n%s đang bị ẩn vì FFmpeg này không có bộ mã hóa %s.") % (n, n)
        else:
            t += T("\nNếu FFmpeg đang dùng không có bộ mã hóa đã chọn, bảng Tạo video tự chọn codec còn lại.")
        return t
    if kind == "audio":
        if mjpeg:
            return (T("Âm thanh: PCM (WAV) (cố định).\nNative MJPEG ghi âm thanh không nén vào AVI nên không có lựa chọn khác.\n"
                    "Đổi sang Native FFmpeg để chọn MP3, OGG hoặc WAV."))
        allowed = CONT_AUDIO[ct.lower()]
        t = T("MP4 chỉ nhận MP3. Chọn MKV để dùng thêm WAV và OGG.") if ct == "MP4" else T("MKV nhận MP3, WAV và OGG.")
        for a in allowed:
            t += "\n" + CODEC_DESC[a]
            if ac_ok is not None and not ac_ok(a):
                t += T(" (đang bị ẩn vì FFmpeg này không có bộ mã hóa)")
        return t
    if mjpeg:
        return T("Định dạng: AVI (cố định).\nMJPEG chỉ ghi được AVI.\nĐổi sang Native FFmpeg để chọn MP4 hoặc MKV.")
    return (T("MP4: tương thích rộng nhất (điện thoại, YouTube, trình duyệt); âm thanh chỉ MP3.\n"
            "MKV: linh hoạt hơn, cho chọn MP3/WAV/OGG, nhưng một số trình phát hoặc phần mềm cũ không mở được.\nĐang chọn: %s.") % ct)


def ell_text(text, font, width):
    """Cắt text cho vừa `width` pixel, thêm dấu … nếu bị cắt."""
    if width <= 8 or font.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid].rstrip() + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


class HoverTip:
    """Tooltip theo vị trí con trỏ. get(event) -> (khóa, nội dung) hoặc None; đổi khóa thì ẩn/hiện lại (dùng cho từng dòng listbox)."""

    def __init__(s, w, get, delay=450):
        s.w, s.get, s.delay, s.tw, s.job, s.key = w, get, delay, None, None, None
        w.bind("<Motion>", s._move, add="+")
        w.bind("<Leave>", s._hide, add="+")
        w.bind("<ButtonPress>", s._hide, add="+")
        w.bind("<MouseWheel>", s._hide, add="+")

    def _move(s, e):
        r = s.get(e)
        k = r[0] if r else None
        if k == s.key:
            return
        s._hide()
        s.key = k
        if r and r[1]:
            s.job = s.w.after(s.delay, lambda: s._show(r[1], e.x_root, e.y_root))

    def _show(s, text, x, y):
        s.job = None
        try:
            s.tw = tk.Toplevel(s.w)
            s.tw.wm_overrideredirect(True)
            s.tw.geometry("+%d+%d" % (x + 14, y + 18))
            tk.Label(s.tw, text=text, justify="left", bg="#ffffe0", fg="#222", relief="solid", bd=1,
                     wraplength=520, padx=6, pady=3).pack()
        except tk.TclError:
            s.tw = None

    def _hide(s, e=None):
        s.key = None
        if s.job:
            try:
                s.w.after_cancel(s.job)
            except tk.TclError:
                pass
            s.job = None
        if s.tw:
            try:
                s.tw.destroy()
            except tk.TclError:
                pass
            s.tw = None


def _lb_fill(lb):
    f = getattr(lb, "_efont", None)
    if f is None:
        f = lb._efont = _tkfont.Font(root=lb, font=lb.cget("font"))
    w = lb.winfo_width()
    if w < 30:
        w = lb.winfo_reqwidth()
    w -= 14
    names = lb._full
    keep = lb.size() == len(names)
    sel = lb.curselection()
    bgs = [lb.itemcget(i, "bg") for i in range(lb.size())] if keep else []
    lb.delete(0, "end")
    for t in names:
        lb.insert("end", ell_text(t, f, w))
    for i in sel:
        if i < len(names):
            lb.selection_set(i)
    for i, b in enumerate(bgs):
        if b:
            lb.itemconfig(i, bg=b)
    lb._fitw = w


def lb_set(lb, names):
    """Nạp tên vào Listbox: tên dài bị cắt bằng …, rê chuột vào dòng bị cắt sẽ hiện tooltip đầy đủ; tự cắt lại khi đổi cỡ cửa sổ."""
    lb._full = list(names)
    if not getattr(lb, "_ell_init", False):
        lb._ell_init = True
        lb._fitw = None

        def conf(e):
            if abs(lb.winfo_width() - 14 - (lb._fitw or 0)) > 3:
                _lb_fill(lb)
        lb.bind("<Configure>", conf, add="+")

        def get(e):
            if not lb.size():
                return None
            i = lb.nearest(e.y)
            bb = lb.bbox(i)
            if not bb or not (bb[1] <= e.y < bb[1] + bb[3]) or i >= len(lb._full):
                return None
            full = lb._full[i]
            return (i, full if lb.get(i) != full else "")
        HoverTip(lb, get)
    _lb_fill(lb)


class EllLabel(tk.Label):
    """Label cỡ cố định: text dài bị cắt bằng …, rê chuột vào hiện tooltip đầy đủ."""

    def __init__(s, master, **kw):
        super().__init__(master, **kw)
        s.full = ""
        s._f = _tkfont.Font(root=master, font=s.cget("font"))
        s.bind("<Configure>", lambda e: s._fit(), add="+")
        HoverTip(s, lambda e: (s.full, s.full if s.cget("text") != s.full else "") if s.full else None)

    def set_full(s, text):
        s.full = text
        s._fit()

    def _fit(s):
        w = s.winfo_width()
        if w < 30:
            w = s.winfo_reqwidth()
        t = ell_text(s.full, s._f, w - 6)
        if s.cget("text") != t:
            s.config(text=t)


class MarqueeLabel(tk.Canvas):
    """Tên bài đang phát: dài quá thì cắt bằng …; rê chuột vào thì trượt chậm qua lại (lặp lại khi còn rê chuột) để đọc hết.
    Khi đang trượt, đầu/đuôi còn bị cắt thì hiện … ở mép tương ứng. Rời chuột thì chạy về đầu và hiện lại dạng cắt bằng …."""

    def __init__(s, master, text="", fg="#000000", speed=0.9, hold=1500, **kw):
        s.font = _tkfont.nametofont("TkDefaultFont")
        kw.setdefault("height", s.font.metrics("linespace") + 4)
        kw.setdefault("width", s.font.measure("0") * 40)
        super().__init__(master, bg=master.cget("bg"), highlightthickness=0, **kw)
        s.text, s.fg, s.speed, s.hold = text, fg, speed, hold
        s.offset, s.max_offset, s.direction, s.hovering, s.sliding = 0.0, 0, 1, False, False
        s._job = s._pause = None
        s.bind("<Configure>", lambda e: s.redraw())
        s.bind("<Destroy>", lambda e: s._cancel())
        s.bind("<Enter>", s._enter)
        s.bind("<Leave>", s._leave)

    def set_text(s, text):
        s.text, s.offset, s.direction, s.sliding = text, 0.0, 1, False
        s._cancel()
        s.redraw()
        if s.hovering:
            s._enter()

    def _cancel(s):
        for a in ("_job", "_pause"):
            j = getattr(s, a)
            if j:
                try:
                    s.after_cancel(j)
                except tk.TclError:
                    pass
                setattr(s, a, None)

    def _wd(s):
        return s.winfo_width() if s.winfo_width() > 1 else int(s.cget("width"))

    def _enter(s, e=None):
        s.hovering = True
        s._cancel()
        if s.font.measure(s.text) > s._wd():
            s.sliding, s.direction = True, 1
            s.redraw()
            s._pause = s.after(500 if s.offset <= 0 else 0, s._go)

    def _leave(s, e=None):
        s.hovering = False
        s._cancel()
        if s.sliding:
            s.direction = -1
            s._job = s.after(16, s._step)

    def _go(s):
        s._pause = None
        s._job = s.after(16, s._step)

    def redraw(s):
        s.delete("all")
        w, h = s._wd(), s.winfo_height() if s.winfo_height() > 1 else int(s.cget("height"))
        s.max_offset = max(0, s.font.measure(s.text) - w)
        if not s.sliding:
            s.create_text(0, h // 2, text=ell_text(s.text, s.font, w), font=s.font, fill=s.fg, anchor="w")
            return
        s.create_text(-s.offset, h // 2, text=s.text, font=s.font, fill=s.fg, anchor="w")
        ew = s.font.measure("…") + 3
        bg = s.cget("bg")
        if s.offset > 0.5:  # đầu chữ đã bị cắt
            s.create_rectangle(0, 0, ew, h, fill=bg, outline="")
            s.create_text(0, h // 2, text="…", font=s.font, fill=s.fg, anchor="w")
        if s.offset < s.max_offset - 0.5:  # đuôi chữ còn bị cắt
            s.create_rectangle(w - ew, 0, w, h, fill=bg, outline="")
            s.create_text(w, h // 2, text="…", font=s.font, fill=s.fg, anchor="e")

    def _step(s):
        s._job = None
        if s.max_offset <= 0:
            s.sliding, s.offset = False, 0.0
            s.redraw()
            return
        tgt = s.max_offset if s.direction == 1 else 0
        spd = s.speed if s.hovering else s.speed * 4  # rời chuột: về đầu nhanh hơn
        s.offset += spd * s.direction
        reached = (s.direction == 1 and s.offset >= tgt) or (s.direction == -1 and s.offset <= tgt)
        if reached:
            s.offset = tgt
        s.redraw()
        if reached:
            if not s.hovering:  # về tới đầu sau khi rời chuột -> quay lại dạng cắt bằng …
                s.sliding = False
                s.redraw()
                return
            s._pause = s.after(s.hold, s._flip)  # nghỉ ở mỗi đầu mút rồi trượt ngược lại, lặp mãi khi còn rê chuột
            return
        s._job = s.after(16, s._step)

    def _flip(s):
        s._pause = None
        s.direction = -s.direction
        s._job = s.after(16, s._step)


class Tip:
    """Chú thích nổi khi rê chuột lên widget."""

    def __init__(s, w, text, delay=550):
        s.w, s.text, s.delay, s.tw, s.job = w, text, delay, None, None
        w.bind("<Enter>", s._enter, add="+")
        w.bind("<Leave>", s._leave, add="+")
        w.bind("<ButtonPress>", s._leave, add="+")

    def _enter(s, e=None):
        s._leave()
        s.job = s.w.after(s.delay, s._show)

    def _show(s):
        s.job = None
        try:
            x, y = s.w.winfo_rootx() + 14, s.w.winfo_rooty() + s.w.winfo_height() + 4
            s.tw = tk.Toplevel(s.w)
            s.tw.wm_overrideredirect(True)
            s.tw.geometry("+%d+%d" % (x, y))
            txt = s.text() if callable(s.text) else s.text  # a function lets the tooltip describe the current state
            tk.Label(s.tw, text=txt, justify="left", bg="#ffffe0", fg="#222", relief="solid", bd=1,
                     wraplength=330, padx=6, pady=3).pack()
        except tk.TclError:
            s.tw = None

    def _leave(s, e=None):
        if s.job:
            try:
                s.w.after_cancel(s.job)
            except tk.TclError:
                pass
            s.job = None
        if s.tw:
            try:
                s.tw.destroy()
            except tk.TclError:
                pass
            s.tw = None


# tên: (màu hạt, màu nền)
BLACK, WHITE = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
