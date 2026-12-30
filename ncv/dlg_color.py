from .i18n import T
from .deps import np, tk
import colorsys
import re
from .uiutil import _hsv_arr, _photo, hexcol
from .widgets import QuietTop


class ColorDialog:
    """Bảng chọn màu riêng (thay hộp thoại màu của Windows): chọn là đổi ngay, Hủy thì trả lại màu cũ."""
    BASIC = ["#ff0000", "#ff8000", "#ffcc00", "#ffff00", "#80ff00", "#00ff00", "#00ff80", "#00ffff",
             "#0080ff", "#0000ff", "#8000ff", "#ff00ff", "#ff0080", "#ffffff", "#c0c0c0", "#808080",
             "#404040", "#000000", "#803000", "#005030", "#003080", "#300060", "#600030", "#ffb0c0"]
    W = H = 180

    def __init__(s, parent, rgb, on_change, on_close, title=T("Chọn màu")):
        s.rgb0, s.on_change, s.on_close, s.lock = tuple(rgb), on_change, on_close, False
        s._job, s._sv_hue, s._last = None, None, tuple(rgb)
        s.h, s.sat, s.val = colorsys.rgb_to_hsv(*s.rgb0)
        s.top = t = QuietTop(parent)
        t.geometry("+%d+%d" % (parent.winfo_rootx() + 40, parent.winfo_rooty() + 60))  # lệch khỏi mép trên-trái cho dễ thấy
        t.title(title)
        t.resizable(False, False)
        t.transient(parent)
        t.protocol("WM_DELETE_WINDOW", s.cancel)
        body = tk.Frame(t, padx=8, pady=8)
        body.pack()
        left = tk.Frame(body)
        left.grid(row=0, column=0)
        s.cv = tk.Canvas(left, width=s.W, height=s.H, highlightthickness=1, highlightbackground="#888", cursor="crosshair")
        s.cv.grid(row=0, column=0)
        s.hb = tk.Canvas(left, width=22, height=s.H, highlightthickness=1, highlightbackground="#888", cursor="sb_v_double_arrow")
        s.hb.grid(row=0, column=1, padx=(6, 0))
        yy = np.linspace(0, 1, s.H, endpoint=False)[:, None] * np.ones((1, 22))
        s.hue_img = _photo(_hsv_arr(yy, np.ones_like(yy), np.ones_like(yy)))
        s.hb.create_image(0, 0, image=s.hue_img, anchor="nw")
        s.hmark = s.hb.create_rectangle(0, 0, 22, 3, outline="white")
        s.sv_item = s.cv.create_image(0, 0, anchor="nw")
        s.smark = s.cv.create_oval(0, 0, 9, 9, outline="white")
        s.cv.bind("<Button-1>", s._sv_ev)
        s.cv.bind("<B1-Motion>", s._sv_ev)
        s.hb.bind("<Button-1>", s._h_ev)
        s.hb.bind("<B1-Motion>", s._h_ev)

        right = tk.Frame(body)
        right.grid(row=0, column=1, padx=(12, 0), sticky="n")
        pv = tk.Frame(right)
        pv.pack(fill="x")
        s.new = tk.Label(pv, width=10, height=2, relief="sunken")
        s.new.pack(side="left")
        s.old = tk.Label(pv, width=10, height=2, relief="sunken", bg=hexcol(s.rgb0))
        s.old.pack(side="left", padx=(4, 0))
        cap = tk.Frame(right)
        cap.pack(fill="x")
        tk.Label(cap, text=T("Mới"), fg="#666", width=10).pack(side="left")
        tk.Label(cap, text=T("Cũ"), fg="#666", width=10).pack(side="left", padx=(4, 0))
        s.sl = []
        for i, nm in enumerate("RGB"):
            row = tk.Frame(right)
            row.pack(fill="x")
            tk.Label(row, text=nm, width=2).pack(side="left")
            sc = tk.Scale(row, from_=0, to=255, orient="horizontal", showvalue=1, length=150,
                          command=lambda v, k=i: s._rgb_ev())
            sc.pack(side="left")
            s.sl.append(sc)
        hx = tk.Frame(right)
        hx.pack(fill="x", pady=(4, 0))
        tk.Label(hx, text="Hex").pack(side="left")
        s.hexv = tk.StringVar()
        e = tk.Entry(hx, textvariable=s.hexv, width=9)
        e.pack(side="left", padx=4)
        e.bind("<Return>", s._hex_ev)
        e.bind("<FocusOut>", s._hex_ev)
        tk.Label(hx, text="RGB").pack(side="left", padx=(6, 0))
        s.rgbv = tk.StringVar()
        e2 = tk.Entry(hx, textvariable=s.rgbv, width=12)
        e2.pack(side="left", padx=4)
        e2.bind("<Return>", s._rgbtxt_ev)
        e2.bind("<FocusOut>", s._rgbtxt_ev)

        sw = tk.Frame(body)
        sw.grid(row=1, column=0, columnspan=2, pady=(8, 0), sticky="w")
        for i, c in enumerate(s.BASIC):
            b = tk.Label(sw, bg=c, width=2, height=1, relief="raised", bd=1)
            b.grid(row=i // 12, column=i % 12, padx=1, pady=1)
            b.bind("<Button-1>", lambda ev, c=c: s._set_rgb(tuple(int(c[j:j + 2], 16) / 255.0 for j in (1, 3, 5))))
        bt = tk.Frame(body)
        bt.grid(row=2, column=0, columnspan=2, pady=(8, 0), sticky="e")
        tk.Button(bt, text=T("Hủy"), width=8, command=s.cancel).pack(side="right", padx=(6, 0))
        tk.Button(bt, text="OK", width=8, command=s.ok).pack(side="right")
        s._flush(call=False)

    # --- cập nhật giao diện từ (h, s, v)
    def _rgb(s):
        return tuple(float(x) for x in colorsys.hsv_to_rgb(s.h, s.sat, s.val))

    def _refresh(s):
        """Kéo/bấm liên tục chỉ ghi nhận (h, s, v); vẽ lại tối đa 1 lần mỗi 40ms."""
        if s._job is None:
            s._job = s.top.after(40, s._flush)

    def _flush(s, call=True):
        s._job = None
        s.lock = True
        r, g, b = s._rgb()
        if s.h != s._sv_hue:  # ô S/V chỉ phụ thuộc hue
            s._sv_hue = s.h
            xs = np.linspace(0, 1, s.W)[None, :] * np.ones((s.H, 1))
            vs = np.linspace(1, 0, s.H)[:, None] * np.ones((1, s.W))
            s.sv_img = _photo(_hsv_arr(np.full_like(xs, s.h), xs, vs))
            s.cv.itemconfig(s.sv_item, image=s.sv_img)
        x, y = s.sat * (s.W - 1), (1 - s.val) * (s.H - 1)
        s.cv.coords(s.smark, x - 5, y - 5, x + 5, y + 5)
        hy = s.h * (s.H - 1)
        s.hb.coords(s.hmark, 0, hy - 1, 22, hy + 2)
        for sc, v in zip(s.sl, (r, g, b)):
            sc.set(int(round(v * 255)))
        s.hexv.set(hexcol((r, g, b)))
        s.rgbv.set("%d, %d, %d" % tuple(int(round(v * 255)) for v in (r, g, b)))
        s.new.config(bg=hexcol((r, g, b)))
        s.lock = False
        if call and (r, g, b) != s._last:
            s._last = (r, g, b)
            s.on_change((r, g, b))

    def _sv_ev(s, e):
        s.sat = min(max(e.x / (s.W - 1), 0.0), 1.0)
        s.val = 1.0 - min(max(e.y / (s.H - 1), 0.0), 1.0)
        s._refresh()

    def _h_ev(s, e):
        s.h = min(max(e.y / (s.H - 1), 0.0), 0.999)
        s._refresh()

    def _rgb_ev(s):
        if s.lock:
            return
        r, g, b = (sc.get() / 255.0 for sc in s.sl)
        s.h, s.sat, s.val = colorsys.rgb_to_hsv(r, g, b)
        s._refresh()

    def _hex_ev(s, e=None):
        t = s.hexv.get().strip().lstrip("#")
        if len(t) == 6:
            try:
                s._set_rgb(tuple(int(t[j:j + 2], 16) / 255.0 for j in (0, 2, 4)))
            except ValueError:
                pass

    def _rgbtxt_ev(s, e=None):
        """Nhập RGB dạng '255, 128, 0' / '255 128 0' / 'rgb(255,128,0)' (0-255)."""
        nums = re.findall(r"-?\d+(?:\.\d+)?", s.rgbv.get())
        if len(nums) == 3:
            s._set_rgb(tuple(min(max(float(n), 0.0), 255.0) / 255.0 for n in nums))

    def _set_rgb(s, rgb):
        s.h, s.sat, s.val = colorsys.rgb_to_hsv(*rgb)
        s._refresh()

    def ok(s):
        if s._job is not None:  # còn thay đổi chưa áp dụng
            s.top.after_cancel(s._job)
            s._flush()
        s.top.destroy()
        s.on_close()

    def cancel(s):
        if s._job is not None:
            s.top.after_cancel(s._job)
            s._job = None
        s.on_change(s.rgb0)
        s.top.destroy()
        s.on_close()


def draw_ring(cv, cx, cy, r, color, tag="ring"):
    """Vòng sáng giống visualizer lúc yên: vành đặc có quầng glow mờ, bên trong rỗng."""
    t = max(2.0, r * 0.16)
    cv.create_oval(cx - r - t * 0.6, cy - r - t * 0.6, cx + r + t * 0.6, cy + r + t * 0.6, outline=color, width=t * 1.2,
                   outlinestipple="gray25", tags=tag)
    cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=t, tags=tag)


# Help content: (style, text). Styles: h1, h2, p, li (bullet), tip (highlighted note). **bold** marks key names and menu paths.
HELP_DOC = (
    ("h1", T("Chào mừng bạn đã đến với phần trợ giúp của NCV")),
    ("p", T("NCV biến âm thanh thành hiệu ứng trực quan theo phong cách NCS: bạn thêm nhạc, tinh chỉnh giao diện theo ý mình rồi xuất ra video để đăng tải. "
          "Phần này tóm tắt cách dùng từng khu vực của ứng dụng. Nhấn **F1** trên cửa sổ điều khiển để mở lại bất cứ lúc nào.")),

    ("h2", T("Bắt đầu nhanh")),
    ("li", T("1.  Nhấn **Thêm nhạc** (hoặc phím **O**) rồi chọn file âm thanh hoặc video.")),
    ("li", T("2.  Chỉnh quả cầu, màu sắc và nền ở bảng điều khiển; mở **Edit > Tùy chỉnh bố cục…** để đặt logo.")),
    ("li", T("3.  Nếu cần, cân chỉnh âm thanh trong **Edit > Equalizer…**.")),
    ("li", T("4.  Mở **File > Tạo video**, chọn phạm vi và chất lượng rồi nhấn **Start encode**.")),

    ("h2", T("Nguồn âm thanh")),
    ("p", T("NCV đọc trực tiếp MP3, WAV, OGG và FLAC. Các định dạng M4A, AAC, WMA, Opus, AC3 và file video (MP4, MKV, AVI, MOV, WebM…) được xử lý qua FFmpeg. "
          "Với video, NCV chỉ tách luồng âm thanh để phát, hoàn toàn không giải mã hình nên không tốn GPU. Video không có tiếng hoặc file hỏng sẽ báo lỗi ở đúng bài đó.")),

    ("h2", T("Danh sách phát")),
    ("li", T("•  Nhấp đúp một bài để phát.")),
    ("li", T("•  Nhấp chuột phải vào một bài để phát, chọn lời bài hát, di chuyển hoặc xóa. Phím **Delete** xóa bài đang chọn.")),
    ("li", T("•  Đổi thứ tự bằng kéo thả hoặc **Ctrl+↑ / Ctrl+↓**, ở cả danh sách chính lẫn **Edit > Quản lý danh sách phát…**.")),
    ("li", T("•  **File > Mở / Lưu danh sách chờ** hỗ trợ M3U8, M3U và WPL (**Ctrl+Shift+O**, **Ctrl+S**, **Ctrl+Shift+S**). Đường dẫn được lưu dạng tương đối.")),

    ("h2", T("Lời bài hát")),
    ("li", T("•  Trong **Tùy chỉnh bố cục**, kéo mục **Lời bài hát** vào ô trống rồi kéo góc vàng để mở rộng.")),
    ("li", T("•  Hai kiểu hiển thị: **Phụ đề** (từng câu) và **Cuộn lời** (câu đang hát mang màu quả cầu).")),
    ("li", T("•  Nguồn lời chọn riêng cho từng bài: tệp .lrc, .srt, .vtt cùng thư mục, lời nhúng trong tệp hoặc tệp tự chọn.")),
    ("li", T("•  Nếu lời bị lệch, dùng **Hiệu chỉnh thời gian** (phím **[** và **]**: 0,1 giây) hoặc **Đồng bộ theo giọng hát**.")),
    ("li", T("•  Đoạn không có lời được hiển thị bằng biểu tượng nốt nhạc. Lời được phân tích ngầm trước khi phát.")),

    ("li", T("•  Menu **Phát lại** chứa các lệnh điều khiển và ba chế độ lặp. Nút **Chọn nền** cho dùng mẫu có sẵn, hình nền đã mở gần đây hoặc file khác.")),
    ("h2", T("Phím tắt")),
    ("li", T("•  **F11** toàn màn hình visualizer (**Esc** để thoát) · **F12** chụp ảnh (lưu vào Pictures/NCV) · **F4** đóng góp · **F5** báo lỗi. Menu **Hiển thị** ẩn/hiện các nhóm điều khiển.")),
    ("li", T("•  Menu: **1 / 2** nghe nhạc / tạo video · **B** bố cục · **E** Equalizer · **Q** danh sách phát · **S** cài đặt · **Ctrl+E / Ctrl+I** xuất / nhập thiết lập · **↑ ↓** âm lượng · **F1–F3** trợ giúp, nhật ký, giới thiệu · **Alt+F4** thoát.")),
    ("li", T("•  Trên cửa sổ visualizer: **Space** phát/dừng · **←  →** tua 5 giây · **N / P** bài sau / trước · **L** đổi chế độ lặp · **O** thêm nhạc · **Esc** thoát.")),
    ("li", T("•  Trên cửa sổ điều khiển: **F1** trợ giúp · **Ctrl+S** lưu danh sách · **Ctrl+Shift+S** lưu thành · **Ctrl+Shift+O** mở danh sách.")),

    ("h2", T("Bố cục và logo")),
    ("li", T("•  **Tùy chỉnh bố cục** cho chọn tỉ lệ khung (Tự động, 1:1, 16:9, 9:16, 4:3), chia lưới (kể cả hàng thấp +0.2 cho phụ đề) và kéo thả visualizer, logo hoặc lời bài hát vào từng ô.")),
    ("li", T("•  Chọn visualizer để canh lề **Trái / Giữa / Phải** và đặt **Padding** quanh khung.")),
    ("li", T("•  Thả logo lên quả cầu để gộp: logo luôn nằm ở tâm quả cầu.")),
    ("li", T("•  Logo có 4 chế độ: Logo app · Chữ + hộp · Chữ tự do (font, đậm, nghiêng, gạch chân) · Logo riêng (ảnh đơn sắc: trắng = đặc, đen = trong suốt).")),
    ("li", T("•  Mỗi logo có kích thước, canh lề, **Đổ bóng** (Lệch phải hoặc Tỏa đều), **Viền 1px** màu nghịch đảo và **Tự đảo trắng/đen** khi nền sáng.")),

    ("h2", T("Màu sắc và nền")),
    ("li", T("•  Chọn preset màu, hoặc tự chỉnh để chuyển sang **Custom**. **Glow theo hạt** cho quầng sáng đi theo màu hạt.")),
    ("li", T("•  **Nền theo nhạc** (Light / Dark) làm nền sáng hoặc tối theo độ to của quả cầu.")),
    ("li", T("•  **Ảnh nền**: bật rồi chọn ảnh; **Phủ màu nền** phủ màu lên ảnh với độ phủ tùy chỉnh.")),

    ("h2", "Equalizer"),
    ("p", T("EQ 10 dải từ 31 Hz đến 16 kHz, mỗi dải ±12 dB, kèm các preset và **Custom** khi bạn tự chỉnh. EQ áp dụng cho cả lúc nghe lẫn video xuất ra, "
          "và visualizer phản ứng theo âm thanh sau EQ. Khi tăng một dải mạnh, NCV tự hạ âm lượng chung để hạn chế vỡ tiếng.")),

    ("h2", T("Tạo video")),
    ("li", T("•  Chọn phạm vi (bài hiện tại hoặc cả playlist), độ phân giải, FPS, chất lượng và nơi lưu, rồi nhấn **Start encode**.")),
    ("li", T("•  Mỗi khung hình được render đúng theo thời điểm của file nhạc nên video luôn khớp âm thanh, không phụ thuộc tốc độ máy. Khi dựng, app tự dùng độ phân giải render 760 cho nét.")),
    ("li", T("•  Trong lúc dựng, cửa sổ chính bị khóa; chỉ còn **Pause** và **Stop encode** trong bảng Tạo video. Stop sẽ lưu phần đã dựng.")),
    ("li", T("•  Bộ mã hóa: **Native FFmpeg** (đi kèm app) · **Extend FFmpeg** (FFmpeg cài trên máy, tìm trong PATH; Windows có nút \"...\" để chọn lại ffmpeg.exe) · **Native MJPEG** (tự ghi AVI, dung lượng lớn).")),
    ("li", T("•  Codec video H.264 hoặc AV1; âm thanh MP3, OGG hoặc WAV; định dạng MP4 hoặc MKV (MP4 chỉ dùng MP3, chọn MKV để dùng OGG / WAV).")),
    ("tip", T("**Mẹo:** đặt sẵn bộ mã hóa và định dạng bạn hay dùng trong **Edit > Cài đặt…** để bảng Tạo video luôn mở với lựa chọn đó.")),

    ("h2", T("Thiết lập (.ncvp)")),
    ("p", T("**Edit > Xuất thiết lập…** lưu toàn bộ diện mạo (bố cục, màu, tham số, ảnh nền, hiệu năng, EQ) vào một file .ncvp. "
          "**Nhập thiết lập…** và **Thiết lập gần đây** giúp áp dụng lại chỉ với một cú nhấp. Ảnh nền và logo riêng được nhúng trong file nên mang sang máy khác vẫn dùng được. "
          "Danh sách phát không nằm trong thiết lập.")),

    ("h2", T("Cài đặt ứng dụng")),
    ("p", T("**Edit > Cài đặt…** gom các lựa chọn dùng chung: FFmpeg (đi kèm, trên máy hoặc tự chọn đường dẫn), âm lượng mặc định, tự phát khi thêm nhạc, "
          "ghi nhớ phiên trước, ưu tiên cao, tiết kiệm khi pin yếu, bộ mã hóa video mặc định và dung lượng nhật ký. "
          "Cài đặt được lưu riêng nên không bị ảnh hưởng khi nhập hay xuất thiết lập.")),

    ("h2", T("Hiệu năng")),
    ("li", T("•  Khi chỉ nghe nhạc, giảm **Độ phân giải** và **FPS tối đa** để máy mát và đỡ tốn pin.")),
    ("li", T("•  Bật **ưu tiên cao** để hình mượt hơn khi máy đang chạy nhiều ứng dụng.")),
    ("li", T("•  Bật chế độ pin yếu để app tự khóa FPS và độ phân giải ở mức thấp nhất khi pin cạn, và tự trả lại khi cắm sạc.")),

    ("h2", T("Khắc phục sự cố")),
    ("p", T("Mở **Help > Nhật ký trình chạy…** để xem lịch sử hoạt động (ghi bằng tiếng Anh để dễ gửi cho nhà phát triển). Lọc **Chỉ cảnh báo/lỗi** để thấy ngay vấn đề, "
          "hoặc nhấn **Chẩn đoán** rồi chọn tình huống bạn gặp: app sẽ quét nhật ký và thử tái hiện lỗi giúp bạn. Nút **Sao chép** gửi nội dung nhật ký đi dễ dàng.")),
    ("li", T("•  File nhật ký: %APPDATA%/NCV/logs/ncv.log")),
    ("li", T("•  Không có tiếng: kiểm tra thiết bị phát mặc định của hệ thống và âm lượng trong app.")),
    ("li", T("•  Không mở được video hoặc xuất video lỗi: kiểm tra FFmpeg trong **Edit > Cài đặt…** (nhấn Kiểm tra).")),
    ("h2", T("Báo lỗi và đóng góp")),
    ("p", T("Gặp lỗi chưa tự khắc phục được, hoặc muốn góp một tay? Mọi phản hồi đều giúp NCV tốt hơn.")),
    ("li", T("•  **Help > Báo lỗi…**: ghi rõ hệ điều hành, các bước gặp lỗi và đính kèm nhật ký (**Help > Nhật ký trình chạy…**, nút **Sao chép**).")),
    ("li", T("•  **Help > Đóng góp**: đề xuất tính năng, cải thiện bản dịch hoặc gửi pull request. Mọi đóng góp của bạn đều giúp dự án này tốt hơn!")),
    ("li", T("•  Am hiểu lập trình? Bạn có thể **fork** dự án để tạo một NCV của riêng mình (theo giấy phép AGPLv3: khi phát hành hãy công khai mã nguồn và giữ ghi công).")),
)
