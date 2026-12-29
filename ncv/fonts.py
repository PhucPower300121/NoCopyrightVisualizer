"""Sửa font đơn cách mặc định của Tk (chỉ dùng tkinter: chạy được cả trước khi cài thư viện)."""
import tkinter.font as tkfont


def fix_fixed_font(root):
    """Gọi ngay sau tk.Tk(). Bản đóng gói trên Linux có thể rơi vào font có ký tự rộng gấp đôi,
    khi đó Tk (Xft) giãn mọi chữ. Sửa chính TkFixedFont thì mọi widget (kể cả tk.Text) đều hết lỗi."""
    fixed = tkfont.nametofont("TkFixedFont", root=root)

    def ok():  # bình thường mỗi ký tự rộng ~0.5 chiều cao dòng
        return fixed.measure("0" * 10) <= fixed.metrics("linespace") * 7.5

    if ok():
        return
    have = set(tkfont.families(root))
    for name in ("DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono", "Consolas", "Menlo"):
        if name in have:
            fixed.configure(family=name)
            if ok():
                return
    fixed.configure(family=tkfont.nametofont("TkDefaultFont", root=root).actual("family"))
