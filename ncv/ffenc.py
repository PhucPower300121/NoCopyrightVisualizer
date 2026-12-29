from .i18n import T
from .deps import pygame
import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from .core import _NOWIN


_CAPS = {}


QUALITY = ["Cao", "Cân bằng", "Nhẹ"]


H264_CRF, AV1_CRF, RAV1E_QP = [18, 23, 28], [26, 32, 38], [70, 100, 130]


CONT_AUDIO = {"mp4": ["MP3"], "mkv": ["MP3", "WAV", "OGG"]}  # codec âm thanh được container hỗ trợ


def ffmpeg_works(cmd):
    try:
        return subprocess.run([cmd, "-version"], capture_output=True, timeout=20, creationflags=_NOWIN).returncode == 0
    except Exception:
        return False


def ff_encoders(path):
    """Tập tên bộ mã hóa mà bản ffmpeg này có."""
    if path not in _CAPS:
        try:
            out = subprocess.run([path, "-hide_banner", "-encoders"], capture_output=True, timeout=20,
                                 creationflags=_NOWIN).stdout.decode("utf-8", "ignore")
            _CAPS[path] = set(re.findall(r"^\s[VAS][A-Z.]{5}\s+(\S+)", out, re.M))
        except Exception:
            _CAPS[path] = set()
    return _CAPS[path]


def video_args(vc, q, caps):
    if vc == "h264":
        if "libx264" not in caps:
            raise ValueError(T("FFmpeg này không có bộ mã hóa H.264 (libx264)."))
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(H264_CRF[q]), "-pix_fmt", "yuv420p"]
    if "libsvtav1" in caps:
        return ["-c:v", "libsvtav1", "-preset", "8", "-crf", str(AV1_CRF[q]), "-pix_fmt", "yuv420p"]
    if "librav1e" in caps:
        return ["-c:v", "librav1e", "-speed", "8", "-qp", str(RAV1E_QP[q]), "-pix_fmt", "yuv420p"]
    if "libaom-av1" in caps:
        return ["-c:v", "libaom-av1", "-cpu-used", "8", "-row-mt", "1", "-crf", str(AV1_CRF[q]), "-b:v", "0", "-pix_fmt", "yuv420p"]
    raise ValueError(T("FFmpeg này không có bộ mã hóa AV1."))


def audio_args(ac, caps):
    if ac == "mp3":
        if "libmp3lame" not in caps:
            raise ValueError(T("FFmpeg này không có bộ mã hóa MP3 (libmp3lame)."))
        return ["-c:a", "libmp3lame", "-b:a", "192k"]
    if ac == "ogg":
        if "libvorbis" not in caps:
            raise ValueError(T("FFmpeg này không có bộ mã hóa OGG (libvorbis)."))
        return ["-c:a", "libvorbis", "-q:a", "5"]
    return ["-c:a", "pcm_s16le"]


def _chunk(cc, data):
    return cc + struct.pack("<I", len(data)) + data + (b"\0" if len(data) & 1 else b"")


def write_avi(out, fpath, index, w, h, fps, wavp, sr):
    """AVI MJPEG + PCM (dự phòng khi không có ffmpeg). fpath/index: file chứa các khung JPEG và (offset, size) của từng khung."""
    n = len(index)
    wf = wave.open(wavp, "rb")
    total_a = min(wf.getnframes(), int(round(n * sr / float(fps))))
    avih = struct.pack("<14I", int(1e6 / fps), 0, 0, 0x110, n, 0, 2, 1 << 20, w, h, 0, 0, 0, 0)
    strh_v = (b"vids" + b"MJPG" + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, 1, fps, 0, n, 1 << 20, 0xFFFFFFFF, 0, 0, 0, w, h))
    strf_v = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)
    strh_a = (b"auds" + b"\0\0\0\0" + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, 1, sr, 0, total_a, 1 << 16, 0xFFFFFFFF, 4, 0, 0, 0, 0))
    strf_a = struct.pack("<HHIIHH", 1, 2, sr, sr * 4, 4, 16)

    def lst(kind, payload):
        return b"LIST" + struct.pack("<I", 4 + len(payload)) + kind + payload
    hdrl = lst(b"hdrl", _chunk(b"avih", avih)
               + lst(b"strl", _chunk(b"strh", strh_v) + _chunk(b"strf", strf_v))
               + lst(b"strl", _chunk(b"strh", strh_a) + _chunk(b"strf", strf_a)))
    with open(out, "wb") as f, open(fpath, "rb") as fr:
        f.write(b"RIFF\0\0\0\0AVI ")
        f.write(hdrl)
        movi_pos = f.tell()
        f.write(b"LIST\0\0\0\0movi")
        base = f.tell() - 4  # offset trong idx1 tính từ fourcc 'movi'
        idx = []
        for i, (off, size) in enumerate(index):
            fr.seek(off)
            data = fr.read(size)
            idx.append((b"00dc", 0x10, f.tell() - base, len(data)))
            f.write(_chunk(b"00dc", data))
            a0 = min(int(round(i * sr / float(fps))), total_a)
            a1 = min(int(round((i + 1) * sr / float(fps))), total_a)
            if a1 > a0:
                ad = wf.readframes(a1 - a0)
                idx.append((b"01wb", 0, f.tell() - base, len(ad)))
                f.write(_chunk(b"01wb", ad))
        end_movi = f.tell()
        f.write(b"idx1" + struct.pack("<I", 16 * len(idx)))
        for cc, fl, off, size in idx:
            f.write(cc + struct.pack("<III", fl, off, size))
        end = f.tell()
        f.seek(movi_pos + 4)
        f.write(struct.pack("<I", end_movi - movi_pos - 8))
        f.seek(4)
        f.write(struct.pack("<I", end - 8))
    wf.close()


class Encoder:
    """Nhận từng khung hình RGB + âm thanh PCM; ghi video bằng ffmpeg (codec/định dạng tùy chọn) hoặc AVI MJPEG nội bộ."""

    def __init__(s, out, w, h, fps, sr, ffpath=None, vargs=None, aargs=None, container="mp4"):
        s.out, s.w, s.h, s.fps, s.sr, s.n = out, w, h, fps, sr, 0
        s.container, s.aargs = container, aargs or []
        s.dir = tempfile.mkdtemp(prefix="ncv_")
        s.wavp = os.path.join(s.dir, "a.wav")
        s.wav = wave.open(s.wavp, "wb")
        s.wav.setnchannels(2)
        s.wav.setsampwidth(2)
        s.wav.setframerate(sr)
        s.ff = ffpath
        s.index, s.proc = [], None
        if ffpath:
            s.vp = os.path.join(s.dir, "v.mkv")  # video tạm: matroska nhận được mọi codec, ghép âm thanh + đóng gói ở bước cuối
            cmd = ([ffpath, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h),
                    "-r", str(fps), "-i", "-", "-vf", "vflip"] + list(vargs) + [s.vp])
            s.log = open(os.path.join(s.dir, "ff.log"), "wb")
            s.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=s.log, creationflags=_NOWIN)
        else:
            s.fp = os.path.join(s.dir, "frames.bin")
            s.ffile = open(s.fp, "wb")

    def add_frame(s, rgb):
        if s.proc is not None:
            try:
                s.proc.stdin.write(rgb)
            except (BrokenPipeError, OSError):
                raise RuntimeError(T("ffmpeg dừng bất ngờ: ") + s._ff_err())
        else:
            surf = pygame.transform.flip(pygame.image.frombuffer(rgb, (s.w, s.h), "RGB"), False, True)
            buf = io.BytesIO()
            pygame.image.save(surf, buf, "f.jpg")
            data = buf.getvalue()
            s.index.append((s.ffile.tell(), len(data)))
            s.ffile.write(data)
        s.n += 1

    def add_audio(s, pcm):
        s.wav.writeframes(pcm.tobytes())

    def _ff_err(s):
        try:
            s.log.flush()
            return open(os.path.join(s.dir, "ff.log"), "rb").read().decode("utf-8", "ignore").strip()[-300:]
        except Exception:
            return ""

    def finish(s):
        """Hoàn tất file. Trả về (ok, thông báo)."""
        try:
            s.wav.close()
            if s.proc is not None:
                s.proc.stdin.close()
                s.proc.wait()
                if s.proc.returncode != 0 or not os.path.isfile(s.vp):
                    return False, T("ffmpeg lỗi: ") + s._ff_err()
                cmd = ([s.ff, "-y", "-loglevel", "error", "-i", s.vp, "-i", s.wavp, "-c:v", "copy"] + s.aargs + ["-shortest"]
                       + (["-movflags", "+faststart"] if s.container == "mp4" else []) + [s.out])
                r = subprocess.run(cmd, capture_output=True, creationflags=_NOWIN)
                if r.returncode != 0:
                    return False, T("Ghép âm thanh lỗi: ") + r.stderr.decode("utf-8", "ignore")[-300:]
            else:
                s.ffile.close()
                write_avi(s.out, s.fp, s.index, s.w, s.h, s.fps, s.wavp, s.sr)
            return True, ""
        except Exception as e:
            return False, str(e)
        finally:
            s.cleanup()

    def cleanup(s):
        try:
            if s.proc is not None and s.proc.poll() is None:
                s.proc.kill()
            for f in (getattr(s, "log", None), getattr(s, "ffile", None)):
                if f:
                    f.close()
        except Exception:
            pass
        shutil.rmtree(s.dir, ignore_errors=True)


def video_size(ratio, short):
    """Kích thước video (chẵn) theo tỉ lệ w/h và cạnh ngắn."""
    if ratio >= 1:
        h, w = short, int(round(short * ratio / 2.0)) * 2
    else:
        w, h = short, int(round(short / ratio / 2.0)) * 2
    return w + (w & 1), h + (h & 1)
