from . import lyrics
from .i18n import T
from .deps import np, glfw
import time
from OpenGL.GL import (
    GL_FRAMEBUFFER,
    glBindFramebuffer,
    glDeleteFramebuffers,
    glDeleteTextures)
from .core import log, log_exc
from .ffenc import Encoder, audio_args, ff_encoders, video_args
from .player import decode_track


class EncodeJob:
    """Dựng video trong luồng render: mỗi khung được render theo ĐÚNG thời điểm của file nhạc (không phụ thuộc tốc độ máy)."""

    def __init__(s, app, st):
        log("Encode started: output=%s | engine=%s | %dx%d @%dfps | video/audio/container=%s/%s/%s | tracks=%d" % (
            st["out"], st["engine"], st["size"][0], st["size"][1], st["fps"], st["vcodec"], st["acodec"], st["container"], len(st["paths"])))
        s.app, s.st, s.state, s.msg = app, st, "running", ""
        s.fps, (s.vw, s.vh), s.paths, s.out = st["fps"], st["size"], st["paths"], st["out"]
        s.k, s.gf, s.cum, s.fe, s.dur, s.t_in = -1, 0, 0.0, 0, 0.0, 0.0
        s.mono, s.skipped, s.t0, s.restore_idx = None, 0, time.time(), st.get("restore", 0)
        rd = app.rd
        s.prev_R = rd.R
        rd.set_size(st.get("internal", 760))  # render nội bộ lớn hơn cho nét khi xuất video
        s.fbo, s.tex = rd.make_output(s.vw, s.vh)
        rd.out_fbo = s.fbo
        s.enc = None
        try:
            if st["engine"] == "mjpeg":
                ffpath, vargs, aargs = None, None, None
            else:
                ffpath = st["ffpath"]
                caps = ff_encoders(ffpath)
                vargs, aargs = video_args(st["vcodec"], st["qidx"], caps), audio_args(st["acodec"], caps)
            s.enc = Encoder(s.out, s.vw, s.vh, s.fps, app.player.sr, ffpath, vargs, aargs, st["container"])
        except Exception as e:
            s.finish(False, str(e))
            return
        app.an.spec[:] = 0
        app.sm[:] = [0.0, 0.0, 0.0]
        app.P["rotAngle"] = 0.0
        if rd.anim:
            try:
                rd.anim.begin_sync()
                rd.anim_realloc()
            except Exception:
                log_exc("Encode: animated background sync failed")
        if not s.next_track():
            s.finish(False, T("Không đọc được bài nào"))

    def next_track(s):
        """Nạp bài kế tiếp (bỏ qua bài lỗi). False nếu hết bài."""
        while s.k + 1 < len(s.paths):
            s.k += 1
            try:
                pcm, mono = decode_track(s.paths[s.k], s.app.player.eq_state())
            except Exception:
                log_exc("Encode: skipped unreadable track %s" % s.paths[s.k])
                s.skipped += 1
                continue
            s.mono, s.dur = mono, len(pcm) / float(s.app.player.sr)
            s.cum_before = s.cum
            s.cum += s.dur
            s.fe = int(round(s.cum * s.fps))
            s.enc.add_audio(pcm)
            pl = s.app.player  # chỉ để giao diện hiển thị đúng bài/tiến độ
            pl.cur, pl.length, pl.base, pl.err = s.k + s.st["first"], s.dur, 0.0, ""
            return True
        return False

    @property
    def active(s):
        return s.state in ("running", "paused", "finishing")

    @property
    def progress(s):
        n = len(s.paths)
        frac = (s.k + (min(s.t_in / s.dur, 1.0) if s.dur else 0.0)) / max(n, 1)
        return min(max(frac, 0.0), 1.0)

    def step(s):
        app, P, rd = s.app, s.app.P, s.app.rd
        try:
            if s.gf >= s.fe and not s.next_track():
                s.finish(True)
                return
            dt = 1.0 / s.fps
            s.t_in = s.gf / float(s.fps) - s.cum_before
            app.an.update(s.mono, s.t_in, dt, P["gainDb"], True)
            ar, fa = app.smooth_fx(*app.an.values(P), dt=dt)
            P["rotAngle"] = (P["rotAngle"] + P["rotDir"] * P["rotSpeed"] * dt) % (2 * np.pi)
            if rd.anim and rd.anim.sync:
                rd.anim.advance(s.t_in if P["bgSync"] else s.gf / float(s.fps), restart=bool(P["bgSync"]))
            rd.lyr = (lyrics.get_lines(s.paths[s.k], s.dur, wait=True), s.t_in)
            rd.draw(P, s.gf / float(s.fps), ar, fa, s.vw, s.vh)
            s.enc.add_frame(rd.read_output(s.fbo, s.vw, s.vh))
            ww, wh = app.fb
            if ww > 0 and wh > 0:
                rd.blit_preview(s.fbo, s.vw, s.vh, ww, wh)
                glfw.swap_buffers(app.win)
            app.player.base = max(s.t_in, 0.0)
            s.gf += 1
        except Exception as e:
            s.finish(False, str(e))

    def pause(s):
        if s.state == "running":
            s.state = "paused"

    def resume(s):
        if s.state == "paused":
            s.state = "running"

    def stop(s):
        s.finish(s.gf > 0, "" if s.gf > 0 else T("Đã hủy"))

    def finish(s, ok, msg=""):
        if not s.active and s.state != "running":
            return
        s.state = "finishing"
        rd = s.app.rd
        if ok and s.enc is not None:
            ok, m2 = s.enc.finish()
            msg = msg or m2
        elif s.enc is not None:
            s.enc.cleanup()
        try:
            if rd.anim and rd.anim.sync:
                rd.anim.end_sync()
                rd.anim_realloc()
            rd.out_fbo = 0
            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glDeleteFramebuffers(1, [s.fbo])
            glDeleteTextures(1, [s.tex])
            rd.set_size(s.prev_R)
        except Exception:
            pass
        s.state = "done" if ok else ("cancel" if msg == T("Đã hủy") else "error")
        s.msg = msg
        log("Encode finished: state=%s | message=%s | frames=%d" % (s.state, msg, s.gf), "INFO" if s.state == "done" else "WARN")
        s.app.dirty = True
