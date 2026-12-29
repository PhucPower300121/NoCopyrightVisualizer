from . import dialogs
from .i18n import T
from .deps import np, glfw, pygame, tk, filedialog, messagebox
import os
import queue
import sys
import threading
import time
from OpenGL.GL import (
    GL_RENDERER,
    GL_SHADING_LANGUAGE_VERSION,
    GL_VENDOR,
    GL_VERSION,
    glGetString)
from .analyzer import Analyzer
from .appicon import apply_icons, ensure_desktop_entry, set_app_id
from .core import POLL_GLFW, SETTINGS, _txt, install_hooks, log, log_error, log_exc, log_warn
from .encode import EncodeJob
from . import lyrics
from .layout import DEFAULTS, LayoutModel
from .media import ANIM_EXTS, AUDIO_EXTS, FF_AUDIO_EXTS, MEDIA_EXTS, VIDEO_EXTS, _glob
from .panel import Panel
from .params import ASPECTS, Params, env, spring
from .player import Player
from .renderer import Renderer
from .system import SAVER_FPS, SAVER_RES, boost_priority, on_battery, power_status


_FEATURE_UNAVAILABLE = 0x0001000C  # GLFW_FEATURE_UNAVAILABLE (e.g. Wayland: set window icon / position)


def _glfw_error(code, desc):
    d = _txt(desc)
    if code == _FEATURE_UNAVAILABLE:
        log("GLFW: %s (ignored, not supported on this platform)" % d)
    else:
        log_warn("GLFW error %s: %s" % (code, d))


def save_frame(path, w, h):
    """Lưu khung hình vừa vẽ (gọi trên luồng render, trước swap_buffers)."""
    try:
        from OpenGL.GL import GL_PACK_ALIGNMENT, GL_RGB, GL_UNSIGNED_BYTE, glPixelStorei, glReadPixels
        glPixelStorei(GL_PACK_ALIGNMENT, 1)
        data = bytes(glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE))
        pygame.image.save(pygame.transform.flip(pygame.image.frombuffer(data, (w, h), "RGB"), False, True), path)
        log("Screenshot saved: %s" % path)
    except Exception:
        log_exc("Screenshot failed: %s" % path)


class App:
    def __init__(s, files):
        s.P = Params(DEFAULTS)
        if SETTINGS["high_priority"]:
            boost_priority()
            log("High-priority option is on (platform=%s)" % sys.platform)
        s._pw_t, s._batt, s._ui_dt, s.dirty = -99.0, False, 1 / 30, True
        s._stall_t, s._pf_n, s._pf_t = -99.0, 0, 0.0
        s.saver, s._saver_prev, s._saver_t = False, None, 0.0
        s.gl_info = {}
        s.req_size, s.fb, s.render_err = None, (560, 560), ""
        s.img_err, s._img_path = "", ""
        s.sm = [0.0, 0.0, 0.0]  # trạng thái làm mượt: [bán kính, fractal, vận tốc bán kính]
        s.enc_cmds, s.enc, s.quit_pending = queue.Queue(), None, False
        s.running = True
        set_app_id()
        glfw.set_error_callback(_glfw_error)  # Wayland refuses window icon/position: log it quietly instead of warnings.warn()
        if not glfw.init():
            log_error("glfw.init() failed")
            raise RuntimeError(T("glfw.init thất bại"))
        for hint, val in (("X11_CLASS_NAME", "NCV"), ("X11_INSTANCE_NAME", "NCV"), ("WAYLAND_APP_ID", "ncv")):  # Linux: docks match the window to ncv.desktop
            try:
                glfw.window_hint_string(getattr(glfw, hint), val)
            except Exception:
                pass
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 4)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, glfw.TRUE)
        s.win = glfw.create_window(560, 560, "NCV", None, None)
        if not s.win:
            log_error("Failed to create OpenGL 4.3 core context (GPU/driver too old or OpenGL unavailable)")
            glfw.terminate()
            raise RuntimeError(T("Không tạo được context OpenGL 4.3+ (cập nhật driver GPU)"))
        glfw.make_context_current(s.win)
        glfw.swap_interval(1)
        try:
            gl = lambda n: _txt(glGetString(n) or b"")
            s.gl_info = {"vendor": gl(GL_VENDOR), "renderer": gl(GL_RENDERER), "version": gl(GL_VERSION)}
            mon = glfw.get_primary_monitor()
            vm0 = glfw.get_video_mode(mon)
            log("OpenGL: vendor=%s | renderer=%s | version=%s | GLSL=%s" % (gl(GL_VENDOR), gl(GL_RENDERER), gl(GL_VERSION), gl(GL_SHADING_LANGUAGE_VERSION)))
            log("GLFW %s | primary monitor: %s %dx%d @%dHz" % (_txt(glfw.get_version_string()), _txt(glfw.get_monitor_name(mon)),
                                                               vm0.size.width, vm0.size.height, vm0.refresh_rate))
        except Exception:
            log_exc("Could not query OpenGL/monitor info")
        s.rd = Renderer(512)
        s.player = Player()
        s.an = Analyzer(s.player.sr)
        s.layout = LayoutModel(s)
        s.panel = Panel(s)
        apply_icons(s.panel.root, s.win)
        ensure_desktop_entry()
        s.panel.restore_session()
        if s.player.no_audio:
            s.panel.root.after(700, lambda: messagebox.showwarning(
                "NCV", T("Không tìm thấy thiết bị âm thanh nên NCV đang phát im lặng.\nHiệu ứng hình ảnh, EQ và xuất video vẫn dùng được."), parent=s.panel.root))
        s._placed, s._sig, s._sig_t, s._t_start = False, None, 0.0, time.monotonic()
        s.place_windows()
        glfw.set_key_callback(s.win, s.on_key)
        if files:
            s.player.add(files)

    def place_windows(s):
        """Đưa control panel về góc trên-trái và visualizer sang ngay bên phải nó."""
        s.panel.root.geometry("+10+10")
        s.panel.root.update_idletasks()
        vm = glfw.get_video_mode(glfw.get_primary_monitor())
        gw = glfw.get_window_size(s.win)[0]
        glfw.set_window_pos(s.win, max(0, min(s.panel.root.winfo_reqwidth() + 30, vm.size.width - gw)), 40)

    def settle_windows(s):
        """Khi giao diện đã ổn định (kích thước panel + visualizer không đổi ~0.6s) thì đặt lại vị trí đúng 1 lần."""
        if s._placed:
            return
        now = time.monotonic()
        try:
            sig = (s.panel.root.winfo_reqwidth(), s.panel.root.winfo_reqheight(), glfw.get_window_size(s.win))
        except Exception:
            return
        if sig != s._sig:
            s._sig, s._sig_t = sig, now
        if now - s._sig_t >= 0.6 or now - s._t_start >= 5.0:
            s._placed = True
            s.place_windows()

    @property
    def encoding(s):
        j = s.enc
        return j is not None and j.state in ("running", "paused", "finishing")

    def quit(s):
        s.running = False

    def request_quit(s, reason=""):
        """Thoát; nếu đang dựng video thì hỏi, rồi dừng + lưu phần đã dựng trước khi đóng."""
        log("Quit requested: reason=%s | encoding=%s" % (reason or "?", s.encoding))
        if s.encoding:
            if s.quit_pending or getattr(s, "_asking_quit", False):  # đã hỏi rồi: không mở thêm hộp thoại
                return
            s._asking_quit = True
            try:
                ok = messagebox.askyesno("NCV", T("Đang dựng video. Thoát sẽ dừng và lưu phần đã dựng.\nThoát?"), parent=s.panel.root)
            finally:
                s._asking_quit = False
            if not ok:
                return
            if not s.encoding:  # video dựng xong trong lúc đang hỏi
                s.running = False
                return
            s.quit_pending = True
            s.enc_cmds.put(("stop",))
            return
        s.running = False

    def open_dialog(s):
        if s.encoding:
            return
        fs = dialogs.open_files("music", parent=s.panel.root, title=T("Thêm nhạc hoặc video"),
                                         filetypes=[(T("Nhạc và video"), _glob(MEDIA_EXTS)), (T("Âm thanh"), _glob(AUDIO_EXTS + FF_AUDIO_EXTS)),
                                                    (T("Video (chỉ lấy âm thanh)"), _glob(VIDEO_EXTS)), (T("Tất cả file"), "*.*")])
        if fs:
            s.player.add(list(fs))

    def on_key(s, w, key, sc, action, mods):
        if mods & (glfw.MOD_CONTROL | glfw.MOD_ALT | glfw.MOD_SUPER):
            quit_mod = glfw.MOD_SUPER if sys.platform == "darwin" else glfw.MOD_ALT
            quit_key = glfw.KEY_Q if sys.platform == "darwin" else glfw.KEY_F4
            if action == glfw.PRESS and key == quit_key and mods & quit_mod:
                s.request_quit("Quit shortcut")
            elif action == glfw.PRESS and mods & glfw.MOD_CONTROL and not s.encoding:
                s.panel.shortcut(key, ctrl=True, shift=bool(mods & glfw.MOD_SHIFT))
            return
        s.key_action(key, action)

    def key_action(s, key, action):
        if action == glfw.RELEASE:
            return
        pl = s.player
        if key == glfw.KEY_ESCAPE and s.panel.view.full.get():
            s.panel.view.fullscreen(True)  # đang toàn màn hình: Esc chỉ thoát toàn màn hình
        elif key == glfw.KEY_ESCAPE:
            s.request_quit("Esc key")
        elif s.encoding:
            return  # đang dựng video: khóa tua/chuyển bài/pause/lặp/mở thêm bài
        elif key == glfw.KEY_SPACE and action == glfw.PRESS:
            pl.toggle()
        elif key == glfw.KEY_RIGHT:
            pl.seek(pl.position() + 5)
        elif key == glfw.KEY_LEFT:
            pl.seek(pl.position() - 5)
        elif key == glfw.KEY_N and action == glfw.PRESS:
            pl.next()
        elif key == glfw.KEY_P and action == glfw.PRESS:
            pl.prev()
        elif key == glfw.KEY_L and action == glfw.PRESS:
            s.panel.cycle_repeat()
        elif key == glfw.KEY_O and action == glfw.PRESS:
            s.open_dialog()
        elif action == glfw.PRESS or key in (glfw.KEY_UP, glfw.KEY_DOWN):
            s.panel.shortcut(key)

    def update_saver(s):
        """Low battery -> lock FPS and render resolution at their minimum; restore them when plugged in or charged. (UI thread, every 5s)"""
        t = time.monotonic()
        if s.encoding or t - s._saver_t < 5.0:
            return
        s._saver_t = t
        want = False
        if SETTINGS["low_battery_saver"]:
            ac, pct = power_status()
            want = ac is False and pct is not None and pct <= SETTINGS["battery_low_pct"]
        if want and not s.saver:
            s.saver, s._saver_prev = True, int(s.rd.R)
            s.req_size, s.dirty = SAVER_RES, True
            log_warn("Battery saver ON: battery <= %d%% on battery power, FPS locked at %d and resolution at %d (was %d)" % (
                SETTINGS["battery_low_pct"], SAVER_FPS, SAVER_RES, s._saver_prev))
        elif not want and s.saver:
            s.saver = False
            if s._saver_prev:
                s.req_size, s.dirty = s._saver_prev, True
            log("Battery saver OFF: FPS and resolution restored (resolution %s)" % s._saver_prev)
        s.panel.apply_saver_lock(s.saver)

    def target_fps(s, now):
        if s.saver:
            return float(SAVER_FPS)
        v = int(s.P["fps"])
        if v > 0:
            return float(v)
        if now - s._pw_t >= 5.0:  # tự động: dùng pin -> 30, cắm điện -> 60
            s._pw_t, s._batt = now, on_battery()
        return 30.0 if s._batt else min(60.0, s.refresh)

    def smooth_fx(s, ar, fa, dt):
        """Làm mượt bán kính cầu (lò xo) và fractal (bao hình) - dùng chung cho xem trực tiếp và dựng video."""
        m = s.P["smooth"]
        if m > 0:
            # cầu: lò xo tới hạn, nhịp bass gần như tức thì (lên 90% ~80ms) nhưng đi theo đường cong mượt thay vì nhảy bậc.
            # fractal: lên từ từ, xuống ~0.5s để hiệu ứng nhăn chạy hết
            x, v = spring(s.sm[0], s.sm[2], ar, dt, (50.0 if ar > s.sm[0] else 20.0) / m)
            s.sm[0], s.sm[2] = max(x, 0.0), v
            s.sm[1] = env(s.sm[1], fa, dt, 0.05 * m, 0.22 * m)
            ar, fa = s.sm[0], s.sm[1]
            if ar < 1e-3 and abs(s.sm[2]) < 1e-2:
                ar = s.sm[0] = s.sm[2] = 0.0
            if fa < 1e-3:
                fa = s.sm[1] = 0.0
        return ar, fa

    def set_aspect(s, name):
        """Khóa/mở tỉ lệ khung hình của cửa sổ visualizer (gọi ở luồng chính)."""
        s.P["aspect"] = name
        log("Aspect ratio set to %s" % name)
        asp = ASPECTS.get(name)
        if not asp:
            glfw.set_window_aspect_ratio(s.win, glfw.DONT_CARE, glfw.DONT_CARE)
            return
        # X11/Wayland: gỡ khóa cũ trước, nếu không trình quản lý cửa sổ có thể từ chối co cửa sổ
        glfw.set_window_aspect_ratio(s.win, glfw.DONT_CARE, glfw.DONT_CARE)
        if glfw.get_window_attrib(s.win, glfw.MAXIMIZED):
            glfw.restore_window(s.win)
        w, h = glfw.get_window_size(s.win)
        nw = (w * h * asp[0] / float(asp[1])) ** 0.5  # giữ nguyên diện tích hiện tại
        nh = nw * asp[1] / asp[0]
        vm = glfw.get_video_mode(glfw.get_primary_monitor())
        k = min(1.0, 0.92 * vm.size.width / nw, 0.88 * vm.size.height / nh)  # không vượt màn hình
        size = max(200, int(round(nw * k))), max(200, int(round(nh * k)))
        glfw.set_window_size(s.win, *size)

        def lock():  # khóa tỉ lệ sau khi cửa sổ đã đổi kích thước, rồi đặt lại cỡ cho chắc
            if s.P["aspect"] == name:
                glfw.set_window_aspect_ratio(s.win, asp[0], asp[1])
                glfw.set_window_size(s.win, *size)
                s.dirty = True
        panel = getattr(s, "panel", None)
        if panel and sys.platform != "win32":
            panel.root.after(150, lock)
        else:
            lock()

    def on_fb(s, w, ww, wh):
        s.fb = (ww, wh)

    def render_loop(s):
        """Luồng render riêng: kéo/thả cửa sổ (vòng lặp modal của Windows) chỉ làm kẹt luồng chính, visualizer vẫn chạy."""
        try:
            glfw.make_context_current(s.win)
            P, pl = s.P, s.player
            t0 = time.perf_counter()
            last = next_f = last_draw = 0.0
            last_key, vsync = None, -1
            while s.running:
                while not s.enc_cmds.empty():  # lệnh từ giao diện: start / pause / resume / stop
                    cmd = s.enc_cmds.get()
                    if cmd[0] == "start" and not s.encoding:
                        s.enc = EncodeJob(s, cmd[1])
                        glfw.swap_interval(0)
                        vsync = -1
                    elif s.enc is not None:
                        if cmd[0] == "pause":
                            s.enc.pause()
                        elif cmd[0] == "resume":
                            s.enc.resume()
                        elif cmd[0] == "stop" and s.enc.active:
                            s.enc.stop()
                if s.enc is not None and s.enc.active:
                    if s.enc.state == "running":
                        s.enc.step()
                    else:
                        time.sleep(0.05)
                    if s.enc.state in ("done", "error", "cancel") and s.quit_pending:
                        s.running = False
                    continue
                if s.quit_pending:
                    s.running = False
                    continue
                now = time.perf_counter() - t0
                if now >= next_f:
                    if P["bgImgPath"] != s._img_path:  # nạp ảnh nền (cần context GL nên làm ở luồng này)
                        s._img_path = P["bgImgPath"]
                        if s._img_path:
                            ok = s.rd.load_image(s._img_path)
                            log("Background image %s: %s" % ("loaded" if ok else "FAILED to load", s._img_path), "INFO" if ok else "WARN")
                            s.img_err = "" if ok else (T("Video/GIF lỗi hoặc thiếu FFmpeg") if os.path.splitext(s._img_path)[1].lower() in ANIM_EXTS else T("Ảnh lỗi"))
                            if not ok:
                                P["bgImg"] = False
                        s.dirty = True
                    if s.req_size:
                        log("Render resolution changed to %d" % s.req_size)
                        s.rd.set_size(s.req_size)
                        s.req_size, s.dirty = None, True
                    if P["bgImg"] and s.rd.static_stale():  # nền tĩnh nạp lại theo Độ phân giải mới
                        s._img_path = ""
                    fps = s.target_fps(now)
                    want = 1 if fps >= s.refresh - 0.5 else 0  # >= tần số quét: vsync; thấp hơn: tự giới hạn bằng sleep
                    if want != vsync:
                        glfw.swap_interval(want)
                        vsync = want
                    if last > 0 and now - last > 0.5 and pl.playing and now - s._stall_t > 10.0:
                        s._stall_t = now
                        log_warn("Render stall: %.2fs between frames (R=%d, fb=%dx%d)" % (now - last, s.rd.R, s.fb[0], s.fb[1]))
                    dt, last = min(now - last, 0.2), now
                    animating = bool(s.rd.anim and P["bgImg"])
                    s.rd.fps_hint = fps
                    if animating:
                        s.rd.anim.retune(s.rd.R, fps)
                        s.rd.anim.tick(pl.position() if P["bgSync"] else None, pl.playing, dt)
                    pend = animating and s.rd.anim_pending(P)
                    P["rotAngle"] = (P["rotAngle"] + P["rotDir"] * P["rotSpeed"] * dt) % (2 * np.pi)
                    s.an.update(pl.mono, pl.position(), dt, P["gainDb"], pl.playing)
                    ar, fa = s.an.values(P)
                    ar, fa = s.smooth_fx(ar, fa, dt)
                    ww, wh = s.fb
                    busy = False
                    if ww > 0 and wh > 0:
                        # Im lặng/tạm dừng: ảnh tĩnh (xoay không thấy được khi chưa có âm) -> chỉ vẽ lại khi có thay đổi
                        still = ar < 2e-3 and fa < 2e-3
                        sig = ()
                        s.rd.lyr = ((), 0.0)
                        it = next((x[2] for x in P["layout"].cells if x[2]["type"] == "lyrics"), None)
                        if it and 0 <= pl.cur < len(pl.tracks):
                            s.rd.lyr = (lyrics.get_lines(pl.tracks[pl.cur], pl.length), pl.position())
                            if s.rd.lyr[0]:
                                st = lyrics.state(s.rd.lyr[0], s.rd.lyr[1], it["mode"])
                                sig = (pl.cur, st[0], round(st[1], 3), hash(s.rd.lyr[0]))
                        key = (round(ar, 3), round(fa, 3), ww, wh, P.ver, sig)
                        if not still or key != last_key or s.dirty or now - last_draw >= 1.0 or pend:
                            s.rd.draw(P, now, ar, fa, ww, wh)
                            if getattr(s, "shot", None):
                                save_frame(s.shot, ww, wh)
                                s.shot = None
                            glfw.swap_buffers(s.win)
                            last_key, last_draw, s.dirty = key, now, False
                            s._pf_n += 1
                        busy = not still or pend
                    if now - s._pf_t >= 60.0:
                        if s._pf_n and s._pf_t > 0:
                            log("Render stats: %d frames in %.0fs (%.1f fps) | R=%d | fb=%dx%d | target=%.0ffps | vsync=%s | playing=%s | tracks=%d" % (
                                s._pf_n, now - s._pf_t, s._pf_n / (now - s._pf_t), s.rd.R, ww, wh, fps, vsync, pl.playing, len(pl.tracks)))
                        s._pf_n, s._pf_t = 0, now
                    step = 0.0 if (busy and vsync) else (1.0 / fps if busy else (min(max(s.rd.anim.eta(), 0.001), 0.02) if (animating and pl.playing) else 0.05))
                    next_f = max(next_f + step, now)
                wait = next_f - (time.perf_counter() - t0)
                if wait > 0.0005:
                    time.sleep(min(wait, 0.05))  # ngủ thay vì quay vòng -> GPU/CPU được nghỉ, đỡ tốn pin
        except Exception:
            import traceback
            s.render_err = traceback.format_exc()
            log_error("Render thread crashed:\n" + s.render_err.rstrip())
            s.running = False
        finally:
            try:
                glfw.make_context_current(None)
            except Exception:
                pass

    def _nested_pump(s):
        """Hộp thoại mở/lưu chạy vòng lặp riêng làm vòng lặp chính đứng: bơm sự kiện thay cho nó."""
        if not s.running:
            return
        try:
            if not s._pumping and time.monotonic() - s._beat > 0.15:
                s._pumping = True
                try:
                    if POLL_GLFW:
                        glfw.poll_events()
                    s.player.tick()
                    s.panel.tick()
                    s.settle_windows()
                finally:
                    s._pumping = False
            s.panel.root.after(30, s._nested_pump)
        except tk.TclError:
            pass

    def run(s):
        vm = glfw.get_video_mode(glfw.get_primary_monitor())
        s.refresh = float(vm.refresh_rate or 60)
        s.fb = glfw.get_framebuffer_size(s.win)
        glfw.set_framebuffer_size_callback(s.win, s.on_fb)
        glfw.set_window_refresh_callback(s.win, lambda w: setattr(s, "dirty", True))
        glfw.make_context_current(None)  # nhường context cho luồng render
        th = threading.Thread(target=s.render_loop, daemon=True)
        th.start()
        ui_t, loop_dt = glfw.get_time(), 1 / 30
        s._beat, s._pumping = time.monotonic(), False
        s.panel.root.after(100, s._nested_pump)
        while s.running:
            # Windows: Tk và GLFW dùng chung 1 hàng đợi tin nhắn. Nếu gọi glfwPollEvents, nó sẽ bơm luôn tin nhắn của Tk
            # và Tcl chạy callback Python khi _tkinter đang "ngoài Tcl" -> Fatal Python error (PyEval_RestoreThread).
            # Nên trên Windows chỉ để Tk bơm (root.update) - cửa sổ GLFW vẫn nhận sự kiện qua cùng hàng đợi.
            if POLL_GLFW:
                glfw.poll_events()
            try:
                s.panel.root.update()
            except tk.TclError:
                break
            s._beat = time.monotonic()
            if glfw.window_should_close(s.win):
                glfw.set_window_should_close(s.win, False)
                s.request_quit("visualizer window close button")
            now = glfw.get_time()
            if now - ui_t >= s._ui_dt:  # cập nhật panel: 30Hz khi đang thao tác, 10Hz khi panel không focus
                ui_t = now
                s.panel.tick()
                try:
                    foc = s.panel.root.focus_displayof() is not None
                except (KeyError, tk.TclError):  # focus đang ở popdown của combobox (widget nội bộ)
                    foc = True
                s._ui_dt = 1 / 30 if foc else 0.1
                loop_dt = 1 / 60 if foc else 1 / 30
            s.settle_windows()
            s.player.tick()
            time.sleep(loop_dt)
        s.running = False
        log("Main loop ended, shutting down")
        try:
            s.panel.save_session()
        except Exception:
            pass
        th.join(timeout=120 if s.encoding else 3)
        glfw.terminate()
        pygame.mixer.quit()
        if s.render_err:
            print(s.render_err, file=sys.stderr)
        log("=== SESSION END ===")


def main():
    install_hooks()
    App([a for a in sys.argv[1:] if os.path.isfile(a)]).run()
