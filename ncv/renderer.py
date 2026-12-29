from . import lyrics
from .layout import row_edges
from OpenGL.GL.shaders import compileProgram, compileShader
from .i18n import T
from .deps import np, pygame, glsh
import os
from OpenGL.GL import (
    GL_BLEND,
    GL_CLAMP_TO_EDGE,
    GL_COLOR_ATTACHMENT0,
    GL_COLOR_BUFFER_BIT,
    GL_DEPTH_TEST,
    GL_DRAW_FRAMEBUFFER,
    GL_FALSE,
    GL_FLOAT,
    GL_FRAGMENT_SHADER,
    GL_FRAMEBUFFER,
    GL_FRAMEBUFFER_COMPLETE,
    GL_LINEAR,
    GL_LINEAR_MIPMAP_LINEAR,
    GL_NEAREST,
    GL_ONE,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_PACK_ALIGNMENT,
    GL_R32UI,
    GL_R8,
    GL_READ_FRAMEBUFFER,
    GL_READ_WRITE,
    GL_RED,
    GL_RED_INTEGER,
    GL_RGB,
    GL_RGBA,
    GL_RGBA16F,
    GL_RGBA32F,
    GL_RGBA8,
    GL_SCISSOR_TEST,
    GL_SHADER_IMAGE_ACCESS_BARRIER_BIT,
    GL_TEXTURE0,
    GL_TEXTURE1,
    GL_TEXTURE3,
    GL_TEXTURE_2D,
    GL_TEXTURE_FETCH_BARRIER_BIT,
    GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_MIN_FILTER,
    GL_TEXTURE_WRAP_S,
    GL_TEXTURE_WRAP_T,
    GL_TRIANGLES,
    GL_TRUE,
    GL_UNPACK_ALIGNMENT,
    GL_UNSIGNED_BYTE,
    GL_UNSIGNED_INT,
    GL_VERTEX_SHADER,
    glActiveTexture,
    glBindFramebuffer,
    glBindImageTexture,
    glBindTexture,
    glBindVertexArray,
    glBlendFunc,
    glBlitFramebuffer,
    glCheckFramebufferStatus,
    glClear,
    glClearColor,
    glColorMask,
    glDeleteFramebuffers,
    glDeleteTextures,
    glDisable,
    glDrawArrays,
    glEnable,
    glFramebufferTexture2D,
    glGenFramebuffers,
    glGenTextures,
    glGenVertexArrays,
    glGenerateMipmap,
    glGetUniformLocation,
    glMemoryBarrier,
    glPixelStorei,
    glReadPixels,
    glScissor,
    glTexImage2D,
    glTexParameteri,
    glTexSubImage2D,
    glUniform1f,
    glUniform1i,
    glUniform2f,
    glUniform2i,
    glUniform3f,
    glUniform4f,
    glUseProgram,
    glViewport)
from .animbg import AnimBG
from .assets import _rgba
from .core import log, log_error, log_exc, log_warn
from .media import ANIM_EXTS, find_ffmpeg
from .params import ASPECTS, MIN_SPHERE
from .shaders import P1, P2, P3, P4, PB, PF, PG, PL, VS


_ULOC = {}


def setu(prog, **kw):
    for k, v in kw.items():
        loc = _ULOC.get((prog, k))
        if loc is None:  # glGetUniformLocation là lệnh đồng bộ driver: chỉ hỏi 1 lần cho mỗi (shader, tên)
            loc = _ULOC[(prog, k)] = glGetUniformLocation(prog, k)
        if loc < 0:
            continue
        if isinstance(v, (tuple, list)):
            if isinstance(v[0], int):
                glUniform2i(loc, *v)
            elif len(v) == 2:
                glUniform2f(loc, *v)
            elif len(v) == 4:
                glUniform4f(loc, *v)
            else:
                glUniform3f(loc, *v)
        elif isinstance(v, (bool, int)):
            glUniform1i(loc, int(v))
        else:
            glUniform1f(loc, float(v))


def mktex(w, h, internal, fmt, typ, data, filt):
    t = glGenTextures(1)
    glBindTexture(GL_TEXTURE_2D, t)
    glTexImage2D(GL_TEXTURE_2D, 0, internal, w, h, 0, fmt, typ, data)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filt)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filt)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
    return t


def mkfbo(tex):
    f = glGenFramebuffers(1)
    glBindFramebuffer(GL_FRAMEBUFFER, f)
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0)
    if glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE:
        raise RuntimeError(T("Framebuffer không hoàn chỉnh"))
    return f


class Renderer:
    def __init__(s, R=512):
        s.vao = glGenVertexArrays(1)
        glBindVertexArray(s.vao)
        def mk(name, fs):
            try:
                return glsh.compileProgram(glsh.compileShader(VS, GL_VERTEX_SHADER),
                                           glsh.compileShader(fs, GL_FRAGMENT_SHADER), validate=False)
            except Exception as e:
                log_error("Shader program '%s' failed to compile/link: %s" % (name, str(e)[:3000]))
                raise
        s.pf, s.p1, s.p2, s.pg, s.p3, s.p4, s.pb, s.pl = (mk("PF", PF), mk("P1", P1), mk("P2", P2), mk("PG", PG),
                                                           mk("P3", P3), mk("P4", P4), mk("PB", PB), mk("PL", PL))
        log("All 8 shader programs compiled and linked")
        s.t_img, s.img_aspect, s.img_lum, s.logo_tex, s.out_fbo = 0, 1.0, None, {}, 0
        s.anim, s.anim_seq, s.anim_tw, s.anim_th, s.fps_hint = None, -1, 0, 0, 60.0
        s.img_src_max, s.img_cap = 0, 0
        s.R = 0
        s.set_size(R)

    def load_image(s, path):
        """Nạp ảnh nền thành texture (gọi ở luồng render). Trả về True nếu thành công. GIF/video -> nền động (FFmpeg, không tiếng)."""
        if os.path.splitext(path)[1].lower() in ANIM_EXTS:
            if s.load_anim(path):
                return True
            if os.path.splitext(path)[1].lower() != ".gif":
                return False  # video không có FFmpeg/đọc lỗi; GIF thì rơi xuống nạp khung đầu như ảnh tĩnh
        s._anim_close()
        try:
            src = pygame.image.load(path)
            w, h = src.get_size()
            tmp = pygame.Surface((w, h), pygame.SRCALPHA, 32)
            tmp.fill((0, 0, 0, 255))
            tmp.blit(src, (0, 0))
            lum = _rgba(pygame.transform.smoothscale(tmp, (16, 16)))[..., :3].astype(np.float32)
            lum = (0.2126 * lum[..., 0] + 0.7152 * lum[..., 1] + 0.0722 * lum[..., 2]) / 255.0  # hàng 0 = trên cùng
            m = max(w, h)
            cap = min(max(s.R, 240), 2048)  # cạnh dài tối đa của nền tĩnh = Độ phân giải (không phóng to ảnh nhỏ)
            if m > cap:
                k = float(cap) / m
                w, h = max(1, int(w * k)), max(1, int(h * k))
                tmp = pygame.transform.smoothscale(tmp, (w, h))
            raw = pygame.image.tobytes(tmp, "RGBA", True) if hasattr(pygame.image, "tobytes") else pygame.image.tostring(tmp, "RGBA", True)
            tex = glGenTextures(1)
            glBindTexture(GL_TEXTURE_2D, tex)
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, raw)
            glGenerateMipmap(GL_TEXTURE_2D)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        except Exception:
            return False
        if s.t_img:
            glDeleteTextures(1, [s.t_img])
        s.t_img, s.img_aspect, s.img_lum = tex, w / float(h), lum
        s.img_src_max, s.img_cap = m, cap
        return True

    def static_stale(s):
        """Nền tĩnh đang nạp ở cỡ khác với cỡ mà Độ phân giải hiện tại yêu cầu?"""
        if not s.t_img or s.anim:
            return False
        return min(s.img_src_max, min(max(s.R, 240), 2048)) != min(s.img_src_max, s.img_cap)

    def _anim_close(s):
        if s.anim:
            s.anim.close()
        s.anim, s.anim_seq = None, -1

    def load_anim(s, path):
        """Nền động: GIF/video giải mã bằng FFmpeg (bỏ âm thanh), lặp vô hạn. Texture được cập nhật mỗi khung mới."""
        ff = find_ffmpeg()
        if not ff:
            log_warn("Animated background needs FFmpeg: %s" % path)
            return False
        a = None
        try:
            a = AnimBG(path, ff, s.R, s.fps_hint)
            first = a.first_frame()
            if first is None:
                raise RuntimeError("no frames")
            w, h = a.w, a.h
            lum = np.frombuffer(first, np.uint8).reshape(h, w, 4)[::-1, :, :3]  # first_frame bị lật dọc cho GL -> lật lại: hàng 0 = trên cùng
            sm = lum[np.linspace(0, h - 1, 16).astype(int)][:, np.linspace(0, w - 1, 16).astype(int)].astype(np.float32)
            sm = (0.2126 * sm[..., 0] + 0.7152 * sm[..., 1] + 0.0722 * sm[..., 2]) / 255.0
            tex = glGenTextures(1)
            glBindTexture(GL_TEXTURE_2D, tex)
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, first)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        except Exception:
            log_exc("Animated background failed: %s" % path)
            if a:
                a.close()
            return False
        if s.t_img:
            glDeleteTextures(1, [s.t_img])
        s._anim_close()
        s.anim, s.anim_seq, s.anim_tw, s.anim_th = a, a.cur[1], a.w, a.h
        a.start()
        a.build_proxy_async()
        s.t_img, s.img_aspect, s.img_lum = tex, w / float(h), sm
        return True

    def anim_realloc(s):
        """Đổi kích thước texture nền động (xem trước <-> dựng video độ phân giải cao)."""
        a = s.anim
        if not a or not s.t_img:
            return
        glBindTexture(GL_TEXTURE_2D, s.t_img)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, a.w, a.h, 0, GL_RGBA, GL_UNSIGNED_BYTE, None)
        s.anim_seq, s.anim_tw, s.anim_th = -1, a.w, a.h

    def anim_pending(s, P):
        """True nếu có khung nền động đến hạn mà chưa vẽ (để vòng lặp render không bỏ qua khi nhạc im)."""
        a = s.anim
        return bool(a and P["bgImg"] and not a.sync and a.pending())

    def _anim_upload(s):
        a = s.anim
        buf, seq = a.current()
        if buf is not None and seq != s.anim_seq:
            if (a.w, a.h) != (s.anim_tw, s.anim_th):  # khung mới có kích thước mới (đổi Độ phân giải) -> cấp lại texture
                s.anim_realloc()
            glActiveTexture(GL_TEXTURE0)
            glBindTexture(GL_TEXTURE_2D, s.t_img)
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
            glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, a.w, a.h, GL_RGBA, GL_UNSIGNED_BYTE, buf)
            s.anim_seq = seq

    def _bg_lum(s, P, u0, v0, u1, v1, wa):
        """Độ sáng nền (0-1) tại vùng (u0,v0)-(u1,v1) của khung nội dung, v tính từ dưới lên. Không tính hiệu ứng nền đập."""
        bg = P["bg"]
        lc = 0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]
        if not (P["bgImg"] and s.t_img and s.img_lum is not None):
            return lc
        ia = s.img_aspect
        sx, sy = (1.0, ia / wa) if wa > ia else (wa / ia, 1.0)  # cùng phép "cover" như shader nền
        a0, a1 = (u0 - 0.5) * sx + 0.5, (u1 - 0.5) * sx + 0.5
        b0, b1 = (v0 - 0.5) * sy + 0.5, (v1 - 0.5) * sy + 0.5
        n = s.img_lum.shape[0]
        x0, x1 = int(np.clip(np.floor(a0 * n), 0, n - 1)), int(np.clip(np.ceil(a1 * n), 1, n))
        y0, y1 = int(np.clip(np.floor((1 - b1) * n), 0, n - 1)), int(np.clip(np.ceil((1 - b0) * n), 1, n))
        li = float(s.img_lum[y0:max(y1, y0 + 1), x0:max(x1, x0 + 1)].mean())
        oc = P["bgOpacity"] if P["bgUseColor"] else 0.0
        return li * (1.0 - oc) + lc * oc

    def _logo_texture(s, it):
        ent = s.logo_tex.get(it["id"])
        if ent and ent[0] == it["mver"]:
            return ent
        m = it["mask"]
        h, w = m.shape
        tex = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, tex)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, w, h, 0, GL_RED, GL_UNSIGNED_BYTE, np.ascontiguousarray(m[::-1]))
        glGenerateMipmap(GL_TEXTURE_2D)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        if ent:
            glDeleteTextures(1, [ent[1]])
        s.logo_tex[it["id"]] = ent = (it["mver"], tex, w, h)
        return ent

    def make_output(s, w, h):
        """FBO ngoài màn hình (RGBA8, w x h) để render video ở độ phân giải bất kỳ."""
        tex = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, tex)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, None)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        fbo = mkfbo(tex)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        return fbo, tex

    def read_output(s, fbo, w, h):
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo)
        glPixelStorei(GL_PACK_ALIGNMENT, 1)
        data = glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE)
        glBindFramebuffer(GL_READ_FRAMEBUFFER, 0)
        return bytes(data)  # RGB, hàng dưới cùng trước (ffmpeg lật bằng vflip)

    def blit_preview(s, fbo, vw, vh, ww, wh):
        k = min(ww / float(vw), wh / float(vh))
        dw, dh = max(1, int(vw * k)), max(1, int(vh * k))
        x0, y0 = (ww - dw) // 2, (wh - dh) // 2
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo)
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0)
        glViewport(0, 0, ww, wh)
        glClearColor(0.0, 0.0, 0.0, 1.0)
        glClear(GL_COLOR_BUFFER_BIT)
        glBlitFramebuffer(0, 0, vw, vh, x0, y0, x0 + dw, y0 + dh, GL_COLOR_BUFFER_BIT, GL_LINEAR)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)

    def set_size(s, R):
        if s.R:
            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glDeleteFramebuffers(5, [s.f_a, s.f_b, s.f_field, s.f_h, s.f_v])
            glDeleteTextures(6, [s.t_depth, s.t_a, s.t_b, s.t_field, s.t_h, s.t_v])
        s.R = R
        s._mip_a = None
        s.t_depth = mktex(R, R, GL_R32UI, GL_RED_INTEGER, GL_UNSIGNED_INT, np.zeros((R, R), np.uint32), GL_NEAREST)
        glBindImageTexture(5, s.t_depth, 0, GL_FALSE, 0, GL_READ_WRITE, GL_R32UI)
        s.t_a = mktex(R, R, GL_RGBA16F, GL_RGBA, GL_FLOAT, None, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)  # glow dùng mipmap
        s.t_b = mktex(R, R, GL_RGBA16F, GL_RGBA, GL_FLOAT, None, GL_LINEAR)
        s.f_a, s.f_b = mkfbo(s.t_a), mkfbo(s.t_b)
        s.G = max(32, R // 3)
        s.t_field = mktex(s.G, s.G, GL_RGBA32F, GL_RGBA, GL_FLOAT, None, GL_LINEAR)
        s.f_field = mkfbo(s.t_field)
        s.H = max(32, R // 2)  # độ phân giải của 2 texture blur
        s.t_h = mktex(s.H, s.H, GL_RGBA16F, GL_RGBA, GL_FLOAT, None, GL_LINEAR)
        s.t_v = mktex(s.H, s.H, GL_RGBA16F, GL_RGBA, GL_FLOAT, None, GL_LINEAR)
        s.f_h, s.f_v = mkfbo(s.t_h), mkfbo(s.t_v)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)

    lyr = ((), 0.0)  # (các dòng lời, vị trí phát) do luồng chính gán trước mỗi lần vẽ
    _lyr_key, _lyr_tex, _lyr_prog = None, None, None

    def _draw_lyrics(s, P, it, x, y, w, h, light):
        lines, pos = s.lyr
        if not lines or w < 8 or h < 8:
            return
        idx, scroll = lyrics.state(lines, pos, it["mode"])
        key = (lines, idx, round(scroll, 3), w, h, it["mode"], it["scale"], it["align"], it["note"], tuple(P["color"]), light)
        if s._lyr_prog is None:
            s._lyr_prog = compileProgram(
                compileShader(VS, GL_VERTEX_SHADER),
                compileShader("""#version 430 core
uniform sampler2D tex; uniform vec2 org; uniform vec2 size; out vec4 frag;
uniform vec3 shCol; uniform float shadowAmt; uniform float glowAmt; uniform float outlineAmt; uniform float px;
float al(vec2 u){ return (u.x>=0.0&&u.x<=1.0&&u.y>=0.0&&u.y<=1.0) ? texture(tex,vec2(u.x,1.0-u.y)).a : 0.0; }
void main(){
  vec2 uv=(gl_FragCoord.xy-org)/size; vec4 c=texture(tex,vec2(uv.x,1.0-uv.y)); float sh=0.0;
  if(shadowAmt>0.0){ vec2 u=uv-vec2(px,-px)/size; vec2 d=vec2(px)*0.7/size;
    sh=(al(u)*2.0+al(u+vec2(d.x,0.0))+al(u-vec2(d.x,0.0))+al(u+vec2(0.0,d.y))+al(u-vec2(0.0,d.y)))/6.0*shadowAmt; }
  if(glowAmt>0.0){ float g=0.0;
    for(int k=1;k<=3;k++) for(int j=0;j<12;j++){ float a=6.2831853*float(j)/12.0+float(k)*0.5;
      g+=al(uv+vec2(cos(a),sin(a))*px*float(k)/size); }
    sh=clamp(g/36.0*2.0,0.0,1.0)*glowAmt; }
  if(outlineAmt>0.0){ float o=0.0;
    for(int j=0;j<8;j++){ float a=6.2831853*float(j)/8.0; o=max(o,al(uv+vec2(cos(a),sin(a))*1.3/size)); }
    float oa=clamp(o-c.a,0.0,1.0); sh=oa+sh*(1.0-oa); }
  frag=vec4(c.rgb*c.a+shCol*sh*(1.0-c.a), c.a+sh*(1.0-c.a));
}""", GL_FRAGMENT_SHADER))
            s._lyr_tex = glGenTextures(1)
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, s._lyr_tex)
        if key != s._lyr_key:
            img = lyrics.render(lines, idx, scroll, w, h, it["mode"], it["scale"], it["align"], P["color"], light, it["note"])
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, np.ascontiguousarray(img))
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            s._lyr_key = key
        glViewport(x, y, w, h)
        glUseProgram(s._lyr_prog)
        glow = it["shadow"] and it["shstyle"] == 2
        setu(s._lyr_prog, tex=0, org=(float(x), float(y)), size=(float(w), float(h)),
             shCol=(1.0, 1.0, 1.0) if light else (0.0, 0.0, 0.0), shadowAmt=0.55 if it["shadow"] and not glow else 0.0,
             glowAmt=0.5 if glow else 0.0, outlineAmt=1.0 if it["outline"] else 0.0,
             px=min(max(min(w / 16.0, h / (3.2 if it["mode"] == "sub" else 9.0)) * it["scale"] * 0.05, 1.2), 3.5))
        glDrawArrays(GL_TRIANGLES, 0, 3)

    def draw(s, P, t, a_radius, a_final, ww, wh):
        R = s.R
        glDisable(GL_BLEND)
        glDisable(GL_DEPTH_TEST)
        glBindVertexArray(s.vao)
        ps = int(P["particleSize"])
        u = R / 380.0  # các hằng số gốc tính cho 380px -> co giãn theo kích thước render
        fx, fy, fz = P["flow"]
        pad = int(P["padding"])
        if pad < 0:
            zoom = 1.0
        else:  # 0 = quả cầu to nhất vừa khít khung (tính cả hạt + glow), mỗi mức +3% cạnh
            half = R / 2.0
            zoom = max((half - (ps * 0.5 + P["glowSize"] * u + 3.5 + pad * 0.03 * R)) / (half * 1.15), 0.3)
        sph = max(P["sphereRadius"], MIN_SPHERE) * u
        # 0) trường dịch chuyển noise trên lưới thô
        glBindFramebuffer(GL_FRAMEBUFFER, s.f_field)
        glViewport(0, 0, s.G, s.G)
        glUseProgram(s.pf)
        setu(s.pf, screen=(R, R), gridScale=R / s.G, time=t, finalAudio=a_final,
             octaveMultiplier=P["octaveMultiplier"], octaveScale=P["octaveScale"], complexity=int(P["complexity"]),
             fScale=P["fScale"], gamma=P["gamma"], minVal=P["minVal"], maxVal=P["maxVal"],
             offsetVal=P["offset"], noiseMultiplier=P["noiseMultiplier"], isRadial=bool(P["radial"]),
             displace=tuple(d * u for d in P["displace"]), flow=(fx, fy, fz), flowEvolution=P["flowEvolution"],
             sphereRadius=sph, rotAngle=P["rotAngle"], rotAxis=int(P["rotAxis"]))
        glDrawArrays(GL_TRIANGLES, 0, 3)
        # 1) hạt -> depth image
        glViewport(0, 0, R, R)
        glBindFramebuffer(GL_FRAMEBUFFER, s.f_a)
        glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
        glActiveTexture(GL_TEXTURE1)
        glBindTexture(GL_TEXTURE_2D, s.t_field)
        glActiveTexture(GL_TEXTURE0)
        glUseProgram(s.p1)
        setu(s.p1, screen=(R, R), field=1, audioRadius=a_radius, spaces=int(P["spaces"]), particleSize=ps,
             radiusAudioMultiplier=P["radiusAudioMultiplier"] * u, isRadial=bool(P["radial"]),
             sphereRadius=sph, feather=P["feather"], antiAlias=P["antiAlias"], zoom=zoom, rimDent=P["rimDent"])
        glDrawArrays(GL_TRIANGLES, 0, 3)
        glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
        glMemoryBarrier(GL_SHADER_IMAGE_ACCESS_BARRIER_BIT)
        # 2) depth -> màu (tex_a)
        glUseProgram(s.p2)
        setu(s.p2, color=tuple(P["color"]), opacity=P["opacity"], colorAdd=P["colorAdd"], particleSize=ps,
             densityComp=zoom * zoom)
        glDrawArrays(GL_TRIANGLES, 0, 3)
        glMemoryBarrier(GL_SHADER_IMAGE_ACCESS_BARRIER_BIT | GL_TEXTURE_FETCH_BARRIER_BIT)
        # 3) glow: blur Gauss tách rời (R/2) rồi ghép (tex_a -> tex_b)
        gs = P["glowSize"] * u
        gc = P["color"] if P["glowSame"] else P["glowColor"]
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, s.t_a)
        if gs >= 0.75:  # chỉ tạo mipmap khi glow dùng tới; tắt glow thì đổi sang lọc tuyến tính (vẫn hoàn chỉnh, đỡ tốn GPU)
            if s._mip_a is not True:
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
                s._mip_a = True
            glGenerateMipmap(GL_TEXTURE_2D)
        elif s._mip_a is not False:
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            s._mip_a = False
        if gs >= 0.75:
            sigma = 0.55 * gs
            k = int(min(max(np.floor(np.log2(sigma / 1.2)), 0), 4))
            glViewport(0, 0, s.H, s.H)
            glUseProgram(s.pg)
            glBindFramebuffer(GL_FRAMEBUFFER, s.f_h)
            setu(s.pg, src=0, dir=(1.0, 0.0), lod=float(k), tapStep=float(2 ** k), sigma=sigma,
                 fullSize=float(R), outSize=float(s.H))
            glDrawArrays(GL_TRIANGLES, 0, 3)
            glBindFramebuffer(GL_FRAMEBUFFER, s.f_v)
            glBindTexture(GL_TEXTURE_2D, s.t_h)
            setu(s.pg, src=0, dir=(0.0, 1.0), lod=0.0, tapStep=float(2 ** k), sigma=sigma,
                 fullSize=float(R), outSize=float(s.H))
            glDrawArrays(GL_TRIANGLES, 0, 3)
            glViewport(0, 0, R, R)
            glActiveTexture(GL_TEXTURE3)
            glBindTexture(GL_TEXTURE_2D, s.t_v)
            glActiveTexture(GL_TEXTURE0)
            glBindTexture(GL_TEXTURE_2D, s.t_a)
        glBindFramebuffer(GL_FRAMEBUFFER, s.f_b)
        glUseProgram(s.p3)
        setu(s.p3, screen=(R, R), prev=0, blurTex=3, blurRes=float(s.H), glowSize=gs,
             glowIntensity=P["glowIntensity"], glowColor=tuple(gc))
        glDrawArrays(GL_TRIANGLES, 0, 3)
        # 4) ra cửa sổ (hoặc FBO video): vùng nội dung theo tỉ lệ đã khóa (nếu tràn thì letterbox), nền (màu đặc/ảnh) rồi blend quả cầu lên
        glBindFramebuffer(GL_FRAMEBUFFER, s.out_fbo)
        asp = ASPECTS.get(P["aspect"])
        cw, ch, ox, oy = ww, wh, 0, 0
        if asp:
            ratio = asp[0] / float(asp[1])
            if ww / float(wh) > ratio:
                cw = max(1, int(round(wh * ratio)))
            else:
                ch = max(1, int(round(ww / ratio)))
            ox, oy = (ww - cw) // 2, (wh - ch) // 2
        glViewport(0, 0, ww, wh)
        if ox or oy:  # phần thừa ngoài tỉ lệ: đen
            glClearColor(0.0, 0.0, 0.0, 1.0)
            glClear(GL_COLOR_BUFFER_BIT)
        bg0 = tuple(P["bg"])
        mode = int(P["bgPulse"])
        pulse = min(max(abs(a_radius) * 2.0, 0.0), 1.0) if mode else 0.0  # nền đập theo độ to của quả cầu (bass)
        st = 0.6 * P["bgStrength"]
        f = (1.0 - st) + st * pulse
        glViewport(ox, oy, cw, ch)
        if P["bgImg"] and s.t_img:
            if s.anim:
                s._anim_upload()
            use_c = bool(P["bgUseColor"])
            C, oc, W, wash, darkF = bg0, (P["bgOpacity"] if use_c else 0.0), (1.0, 1.0, 1.0), 0.0, 1.0
            if mode == 1:    # light: có lớp màu -> màu nền ám dần về trắng (trong suốt theo opacity); chỉ ảnh -> lớp ám trắng/màu nền trong suốt
                if use_c:
                    C = tuple(b + (1.0 - b) * pulse * st for b in bg0)
                else:
                    wash, W = pulse * st, (bg0 if P["bgTintSync"] else (1.0, 1.0, 1.0))
            elif mode == 2:  # dark: có lớp màu -> như cũ (tối rồi sáng dần); chỉ ảnh -> tối ảnh rồi sáng ảnh
                if use_c:
                    C = tuple(b * f for b in bg0)
                else:
                    darkF = f
            glDisable(GL_BLEND)
            glActiveTexture(GL_TEXTURE0)
            glBindTexture(GL_TEXTURE_2D, s.t_img)
            glUseProgram(s.pb)
            setu(s.pb, img=0, win=(float(cw), float(ch)), origin=(float(ox), float(oy)), imgAspect=s.img_aspect,
                 C=C, oc=oc, W=W, washA=wash, darkF=darkF)
            glDrawArrays(GL_TRIANGLES, 0, 3)
        else:
            if mode == 1:
                bg = tuple(b + (1.0 - b) * pulse * st for b in bg0)
            elif mode == 2:
                bg = tuple(b * f for b in bg0)
            else:
                bg = bg0
            glEnable(GL_SCISSOR_TEST)
            glScissor(ox, oy, cw, ch)
            glClearColor(bg[0], bg[1], bg[2], 1.0)
            glClear(GL_COLOR_BUFFER_BIT)
            glDisable(GL_SCISSOR_TEST)
        # bố cục lưới: mỗi ô chứa visualizer (hình vuông vừa ô) hoặc 1 logo
        snap = P["layout"]
        cols, rows = snap.cols, snap.rows
        cell_w = cw / float(cols)
        edges = row_edges(snap.rw)

        def crect(c, r):  # (x, y, rộng, cao) của ô (cột c, hàng r - hàng 0 ở trên) theo toạ độ cửa sổ
            return ox + c * cell_w, oy + (1.0 - edges[r + 1]) * ch, cell_w, (edges[r + 1] - edges[r]) * ch
        vz = [(c, r, it) for (c, r, it) in snap.cells if it["type"] == "viz"]
        vx, vy, vw, vh = crect(vz[0][0], vz[0][1]) if vz else (ox, oy, cw, ch)
        valign = vz[0][2].get("align", 1) if vz else 1
        side = max(1, int(min(vw, vh)))
        x0, y0 = int(vx + (vw - side) * valign / 2.0), int(vy + (vh - side) / 2)
        glViewport(x0, y0, side, side)
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, s.t_b)
        glUseProgram(s.p4)
        setu(s.p4, tex=0, geo=(float(x0), float(y0), float(side)))
        glEnable(GL_BLEND)
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
        glDrawArrays(GL_TRIANGLES, 0, 3)
        # logo: luôn trắng (đảo sang đen nếu nền sáng), không bị ảnh hưởng bởi màu nền hay hiệu ứng nền đập
        alive = set()
        logos = []
        for (c, r, it) in snap.cells:
            if it["type"] == "logo":
                logos.append((it, crect(c, r), it["scale"], it.get("align", 1)))
            elif it["type"] == "viz" and it.get("logo"):  # logo gộp: luôn ở tâm quả cầu
                logos.append((it["logo"], (x0, y0, side, side), it["logo"]["scale"] * 0.6, 1))
            elif it["type"] == "lyrics":
                lx, ly, lw, lh = crect(c, r)
                top = ly + lh
                ly = oy + (1.0 - edges[r + it["h"]]) * ch
                lw, lh = lw * it["w"], top - ly
                lum = s._bg_lum(P, (lx - ox) / cw, (ly - oy) / ch, (lx - ox + lw) / cw, (ly - oy + lh) / ch, cw / float(ch))
                s._draw_lyrics(P, it, int(lx), int(ly), int(lw), int(lh), it["auto"] and lum > 0.6)
        for it, box, scale, align in logos:
            alive.add(it["id"])
            ent = s._logo_texture(it)
            _, tex, mw, mh = ent
            lx, ly, lw, lh = box
            aw, ah = lw * scale, lh * scale
            mar = mw / float(mh)
            if aw / ah > mar:
                dw, dh = ah * mar, ah
            else:
                dw, dh = aw, aw / mar
            rx, ry = int(lx + (lw - dw) * align / 2.0), int(ly + (lh - dh) / 2)
            lum = s._bg_lum(P, (lx - ox) / cw, (ly - oy) / ch, (lx - ox + lw) / cw, (ly - oy + lh) / ch, cw / float(ch))
            dark = it["auto"] and lum > 0.6
            col, shc = ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)) if dark else ((1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
            glow = it["shadow"] and it.get("shstyle", 1) == 2
            gpx = max(4.0, 0.05 * max(dw, dh)) if glow else 0.0
            mg = (int(gpx * 1.1) + 2 if glow else 0) if not it.get("outline") else max(3, int(gpx * 1.1) + 2)
            glViewport(rx - mg, ry - mg, max(1, int(dw)) + 2 * mg, max(1, int(dh)) + 2 * mg)
            glBindTexture(GL_TEXTURE_2D, tex)
            glUseProgram(s.pl)
            setu(s.pl, mask=0, texSize=(float(mw) / it["up"], float(mh) / it["up"]), rect=(float(rx), float(ry), max(1.0, float(int(dw))), max(1.0, float(int(dh)))),
                 col=col, shCol=shc, shadowAmt=0.75 if (it["shadow"] and not glow) else 0.0, shOff=(0.014, -0.014),
                 shLod=float(max(0.0, np.log2(max(mw, mh) * 0.012))),
                 glowAmt=0.35 if glow else 0.0, outlineAmt=1.0 if it.get("outline") else 0.0, glowPx=float(gpx), glowLod=float(max(0.0, np.log2(max(mw, mh) * 0.015))))
            glDrawArrays(GL_TRIANGLES, 0, 3)
        for k in [k for k in s.logo_tex if k not in alive]:  # dọn texture của logo đã xóa
            glDeleteTextures(1, [s.logo_tex.pop(k)[1]])
        glDisable(GL_BLEND)
