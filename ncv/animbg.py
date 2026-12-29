import collections
import hashlib
import os
import re
import subprocess
import threading
import time
from .core import SETTINGS, _NOWIN, app_data_dir, log, log_exc, log_warn


class AnimBG:
    """Nền động từ GIF/video qua FFmpeg (pipe rawvideo RGBA, đã lật dọc cho OpenGL, không âm thanh, lặp vô hạn).
    Luồng nền giải mã trước vài khung vào hàng đợi (có đánh số thời điểm); luồng render chọn khung theo ĐỒNG HỒ phát
    (vị trí nhạc, hoặc đồng hồ riêng) nên nhịp khung đều, không phụ thuộc độ trễ của luồng giải mã. Render không bao giờ bị chặn.
    Chế độ dựng video (sync): đọc tuần tự theo đúng thời điểm khung."""
    NBUF, EXPORT_MAXD = 6, 1280

    def __init__(s, path, ff, maxd=540, fps=30.0):
        s.path, s.ff, s.proc, s.th = path, ff, None, None
        s.cfg_maxd, s.cfg_fps, s._pend, s._pjob = maxd, fps, None, 0  # theo ô Độ phân giải / FPS tối đa của bảng điều khiển
        s.lock, s.stop_ev = threading.Lock(), threading.Event()
        s.q, s.gen, s.next_idx, s.m0, s.base = collections.deque(), 0, 0, 0.0, 0.0
        s.cur, s.cur_t, s.clock = (None, 0), 0.0, 0.0
        s.sync, s.frame, s.seq, s.n_read = False, None, 0, 0
        s.seek_req, s.last_seek, s.req_t, s.dead, s.fails = None, 0.0, 0.0, False, 0
        s.proxy, s.proxy_started, s.closed, s._pp = None, False, False, None  # bản nháp nhẹ (độ phân giải/fps xem trước) cho clip nặng
        s.room, s.hw_ok = threading.Event(), os.path.splitext(path)[1].lower() != ".gif"  # hw_ok: clip này có thể dùng giải mã phần cứng
        s._hw_cfg = s.hw_on()
        r = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, timeout=30, creationflags=_NOWIN)
        txt = r.stderr.decode("utf-8", "ignore")
        m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", txt)
        if not m:
            raise RuntimeError("no video stream")
        w, h = int(m.group(1)), int(m.group(2))
        if re.search(r"rotat\w*\s*(?:of|:)\s*-?(?:90|270)\b", txt):
            w, h = h, w
        md = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
        s.dur = (int(md.group(1)) * 3600 + int(md.group(2)) * 60 + float(md.group(3))) if md else 0.0
        vl = re.search(r"Video:.*", txt).group(0)
        mf = re.search(r"([\d.]+)\s*fps", vl) or re.search(r"([\d.]+)\s*tbr", vl)
        fps = float(mf.group(1)) if mf else 30.0
        s.fps_src, s.w0, s.h0 = min(max(fps, 5.0), 60.0), w, h  # fps gốc của clip (không nhân khung vô ích)
        s.set_quality(False)

    def hw_on(s):
        return bool(SETTINGS.get("anim_hwaccel", True)) and s.hw_ok

    def _calc(s, maxd, fps):
        k = min(1.0, min(max(maxd, 240), 1920) / float(max(s.w0, s.h0)))
        return max(2, int(s.w0 * k) // 2 * 2), max(2, int(s.h0 * k) // 2 * 2), min(s.fps_src, min(max(float(fps), 10.0), 60.0))  # chẵn để x264 yuv420p nhận

    def set_quality(s, export):
        """Xem trước: cạnh dài = Độ phân giải, fps = FPS tối đa của bảng điều khiển (nhẹ CPU). Dựng video: độ phân giải/fps cao."""
        s.w, s.h, s.FPS = s._calc(s.EXPORT_MAXD, 60.0) if export else s._calc(s.cfg_maxd, s.cfg_fps)
        s.fsize = s.w * s.h * 4

    def retune(s, R, fps):
        """Gọi mỗi vòng render: nếu Độ phân giải/FPS tối đa đổi và ổn định > 1s thì dựng lại luồng giải mã theo thông số mới."""
        if s.sync or s.dead:
            return
        want = s._calc(R, fps) + (s.hw_on(),)
        if want == (s.w, s.h, s.FPS, s._hw_cfg):
            s._pend = None
            return
        now = time.perf_counter()
        if s._pend is None or s._pend[0] != want:
            s._pend = (want, now)
            return
        if now - s._pend[1] < 1.0:
            return
        s._pend = None
        t = s.clock
        s._stop_thread()
        s.cfg_maxd, s.cfg_fps, s._hw_cfg = R, fps, want[3]
        s.set_quality(False)
        s._pjob += 1  # hủy việc nén bản nháp đang chạy (thông số cũ) rồi nén lại theo thông số mới
        try:
            if s._pp:
                s._pp.kill()
        except Exception:
            pass
        s.proxy, s.proxy_started = None, False
        with s.lock:
            s.gen += 1
            s.q.clear()
            s.cur = (None, 0)
            s.seek_req = (t % s.dur if s.dur > 0.05 else t, t)
        s.req_t = now
        s.start()
        s.build_proxy_async()

    def _spawn(s, ss=0.0, m0=0.0):
        s._kill()
        with s.lock:
            s.gen += 1
            s.q.clear()
            s.next_idx, s.m0, s.base, s.cur_t = 0, m0, ss, m0
        src = s.path if (s.sync or not s.proxy) else s.proxy  # dựng video luôn dùng file gốc
        cmd = [s.ff, "-v", "error", "-threads", "1", "-filter_threads", "1"] + (["-hwaccel", "auto"] if (s.hw_on() and src == s.path) else []) + [
               "-stream_loop", "-1"] + (["-ss", "%.3f" % ss] if ss > 0.01 else []) + [
               "-i", src, "-an", "-sn",
               "-vf", "fps=%g,scale=%d:%d:flags=fast_bilinear,vflip,format=rgba" % (s.FPS, s.w, s.h),
               "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = _NOWIN | 0x00004000  # BELOW_NORMAL: giải mã không giành CPU của render/âm thanh
        else:
            kw["preexec_fn"] = lambda: os.nice(10)
        s.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw)

    def _kill(s):
        p, s.proc = s.proc, None
        if p:
            try:
                p.kill()
                p.stdout.close()
                p.wait(timeout=2)
            except Exception:
                pass

    def _read(s):
        try:
            b = s.proc.stdout.read(s.fsize)
        except Exception:
            return None
        return b if b and len(b) == s.fsize else None

    def first_frame(s):
        s._spawn()
        b = s._read()
        if b is None and s.hw_on():  # giải mã phần cứng lỗi -> thử lại bằng CPU
            s.hw_ok = False
            s._hw_cfg = s.hw_on()
            s._spawn()
            b = s._read()
        if b is not None:
            with s.lock:
                s.next_idx, s.cur, s.cur_t = 1, (b, s.gen * 1000000), 0.0
            s.frame, s.seq, s.n_read = b, s.cur[1], 1
        return b

    def build_proxy_async(s):
        """Clip nặng (độ phân giải/fps cao hơn mức xem trước): nén 1 lần một bản nhẹ ở nền (ưu tiên thấp nhất, lưu cache) rồi chuyển sang phát bản đó
        -> giải mã rẻ hơn nhiều lần. Lỗi/không có x264 thì cứ phát file gốc."""
        if s.proxy_started or os.path.splitext(s.path)[1].lower() == ".gif":
            return
        if not (s.w0 * s.h0 > 1.5 * s.w * s.h or s.fps_src > s.FPS * 1.4) or s.dur > 900:
            return
        s.proxy_started = True
        threading.Thread(target=s._proxy_job, daemon=True).start()

    def _proxy_job(s):
        jid = s._pjob
        try:
            st = os.stat(s.path)
            key = hashlib.sha1(("%s|%d|%d|%dx%d|%g" % (os.path.abspath(s.path), st.st_size, int(st.st_mtime), s.w, s.h, s.FPS)).encode("utf-8")).hexdigest()[:16]
            d = os.path.join(app_data_dir(), "animcache")
            os.makedirs(d, exist_ok=True)
            out = os.path.join(d, key + ".mp4")
            if not os.path.isfile(out):
                tmp = out + ".part"
                cmd = [s.ff, "-v", "error", "-y", "-threads", "1", "-i", s.path, "-an", "-sn",
                       "-vf", "fps=%g,scale=%d:%d:flags=bicubic" % (s.FPS, s.w, s.h),
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-g", str(max(int(round(s.FPS)), 1)),
                       "-pix_fmt", "yuv420p", "-f", "mp4", tmp]
                kw = {}
                if os.name == "nt":
                    kw["creationflags"] = _NOWIN | 0x00000040  # IDLE_PRIORITY_CLASS
                else:
                    kw["preexec_fn"] = lambda: os.nice(19)
                t0 = time.perf_counter()
                s._pp = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
                rc = s._pp.wait()
                if jid != s._pjob:  # thông số đã đổi giữa chừng
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    return
                if s.closed or rc != 0 or not os.path.isfile(tmp):
                    log_warn("Animated background proxy not built (rc=%s): %s" % (rc, s.path))
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    return
                os.replace(tmp, out)
                log("Animated background proxy built in %.1fs: %dx%d@%g" % (time.perf_counter() - t0, s.w, s.h, s.FPS))
                try:  # giữ tối đa 6 file cache, xóa cũ nhất
                    fs = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".mp4")), key=os.path.getmtime)
                    for f in fs[:-6]:
                        os.remove(f)
                except OSError:
                    pass
            if s.closed or jid != s._pjob:
                return
            s.proxy = out
            t = s.clock
            with s.lock:
                s.seek_req = (t % s.dur if s.dur > 0.05 else t, t)  # chuyển sang bản nhẹ tại đúng vị trí hiện tại
            s.req_t = time.perf_counter()
            s.room.set()
        except Exception:
            log_exc("Animated background proxy failed")

    def start(s):
        s.stop_ev.clear()
        s.th = threading.Thread(target=s._run, daemon=True)
        s.th.start()

    def _stop_thread(s):
        s.stop_ev.set()
        s.room.set()
        s._kill()  # mở khóa read() đang chặn
        if s.th and s.th is not threading.current_thread():
            s.th.join(timeout=3)
        s.th = None

    def _push(s, gen, b):
        with s.lock:
            if gen == s.gen:
                s.q.append((s.next_idx, b))
                s.next_idx += 1

    def _do_seek(s, tgt, m0):
        s._spawn(tgt, m0)
        b = s._read()
        if b is None and (s.stop_ev.is_set() or s.seek_req is not None):
            return  # bị huỷ do lag (watchdog giết ffmpeg) hoặc đã có yêu cầu seek mới hơn: KHÔNG về khung đầu, giữ khung hiện tại rồi xử lý yêu cầu mới
        if b is None and tgt > 0:  # seek lỗi thật (vượt cuối clip...) -> về đầu
            s._spawn(0.0, m0)
            b = s._read()
        if b is not None:
            s._push(s.gen, b)

    def _run(s):
        while not s.stop_ev.is_set():
            try:
                s.room.clear()
                with s.lock:
                    req, s.seek_req = s.seek_req, None
                    full = len(s.q) >= s.NBUF
                    gen = s.gen
                if req is not None:
                    s._do_seek(*req)
                    continue
                if full:  # hàng đợi đầy: ngủ tới khi render lấy bớt khung / có yêu cầu seek (không bắt CPU thức liên tục)
                    s.room.wait(0.25)
                    continue
                b = s._read()
                if b is None:
                    if s.stop_ev.is_set() or s.seek_req is not None:
                        continue
                    # ffmpeg tự thoát/chết giữa chừng -> dựng lại từ vị trí đồng hồ hiện tại (tối đa vài lần liên tiếp)
                    s.fails += 1
                    if s.fails >= 2:
                        s.hw_ok = False  # nghi do giải mã phần cứng -> chuyển sang CPU
                        s._hw_cfg = s.hw_on()
                    if s.fails > 5:
                        s.dead = True
                        log_warn("Animated background stopped (ffmpeg keeps failing): %s" % s.path)
                        return
                    t = s.clock
                    with s.lock:
                        s.seek_req = (t % s.dur if s.dur > 0.05 else t, t)
                    s.stop_ev.wait(0.2)
                    continue
                s.fails = 0
                s._push(gen, b)
            except Exception:
                log_exc("Animated background worker error")
                s.fails += 1
                if s.fails > 5:
                    s.dead = True
                    return
                s.stop_ev.wait(0.2)

    def tick(s, pos, playing, dt):
        """Gọi mỗi vòng render. pos = vị trí nhạc (chế độ đồng bộ) hoặc None (đồng hồ riêng chạy khi đang phát)."""
        if s.sync:
            return
        if pos is None:
            if playing:
                s.clock += dt
        else:
            s.clock = max(pos, 0.0)
        t = s.clock
        now = time.perf_counter()
        if not s.dead and (s.th is None or not s.th.is_alive()):  # luồng nền chết -> dựng lại
            log_warn("Animated background worker restarted")
            s.fails = 0
            with s.lock:
                s.seek_req = (t % s.dur if s.dur > 0.05 else t, t)
            s.req_t = now
            s.start()
            return
        with s.lock:
            pend = s.seek_req is not None
            newest = s.m0 + (s.next_idx - 1) / s.FPS
            ahead = s.cur_t - t
            behind = t - newest
        if pend:
            if now - s.req_t > 1.0:  # yêu cầu seek nằm quá lâu: luồng nền đang kẹt chờ ffmpeg -> giết tiến trình để nó nhận yêu cầu
                s.req_t = now
                try:
                    s.proc.kill()
                except Exception:
                    pass
            return
        if pos is None:
            if behind > 0.6:  # giải mã không kịp: bỏ qua đoạn trễ, chạy tiếp từ khung mới nhất
                with s.lock:
                    s.m0 += behind
                    s.cur_t += behind
            return
        if ahead > 0.4 or behind > 3.0 or (behind > 0.6 and now - s.last_seek > 2.0):  # tua/đổi bài -> seek ngay; trôi nhẹ -> tối đa 1 lần/2s
            s.last_seek = now
            tgt = t % s.dur if s.dur > 0.05 else t
            s.req_t = now
            with s.lock:
                s.seek_req = (tgt, t)
            s.room.set()

    def eta(s):
        """Số giây (đồng hồ phát) tới khi khung kế tiếp đến hạn; dùng để vòng render ngủ đúng lúc thay vì quay vòng liên tục."""
        with s.lock:
            if not s.q:
                return 0.008
            return max(s.m0 + s.q[0][0] / s.FPS - s.clock, 0.0)

    def pending(s):
        """Có khung nền động đến hạn mà chưa vẽ?"""
        with s.lock:
            return bool(s.q) and s.m0 + s.q[0][0] / s.FPS <= s.clock + 0.0005

    def current(s):
        """(bytes, seq) của khung cần hiển thị lúc này."""
        if s.sync:
            return s.frame, s.seq
        t = s.clock + 0.0005
        with s.lock:
            best = None
            while s.q and s.m0 + s.q[0][0] / s.FPS <= t:
                best = s.q.popleft()
            if best is not None:
                s.cur, s.cur_t = (best[1], s.gen * 1000000 + best[0]), s.m0 + best[0] / s.FPS
                s.room.set()
            return s.cur

    def begin_sync(s):
        """Dựng video: dừng luồng nền, chạy lại từ đầu và đọc tuần tự theo advance(t)."""
        s._stop_thread()
        s.set_quality(True)
        s.sync, s.frame, s.n_read = True, None, 0
        s._spawn()

    def advance(s, t, restart=False):
        want = int(t * s.FPS) + 1
        if restart and want < s.n_read - 1:  # sang bài mới: nền động bắt đầu lại từ khung đầu
            s._spawn(0.0)
            s.n_read = 0
        while s.n_read < want:
            b = s._read()
            if b is None:
                break
            s.frame, s.n_read = b, s.n_read + 1
            s.seq += 1

    def end_sync(s):
        s.sync, s.clock = False, 0.0
        s.set_quality(False)
        s._spawn()
        s.cur = (None, 0)
        s.start()

    def close(s):
        s.closed = True
        try:
            if s._pp:
                s._pp.kill()
        except Exception:
            pass
        s._stop_thread()
