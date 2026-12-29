from .i18n import T
from .deps import np, pygame, tk
import base64
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from .animbg import AnimBG
from .core import SETTINGS, _NOWIN, log, log_exc, log_path
from .ffenc import ff_encoders
from .media import ANIM_EXTS, ffmpeg_version, find_ffmpeg
from .player import decode_audio
from .system import SAVER_FPS, SAVER_RES
from .widgets import QuietTop, SlideBar


def _advice_for(text):
    from .dlg_log import DIAG_RULES
    low = text.lower()
    return [adv for key, adv in DIAG_RULES if key in low]


def _abnormal_sessions(entries):
    """Timestamps of earlier sessions that have no SESSION END marker (crash, kill, power loss...)."""
    starts = [i for i, e in enumerate(entries) if "=== SESSION START ===" in e]
    bad = []
    for a, b in zip(starts, starts[1:] + [len(entries)]):
        if b == len(entries):
            continue  # the running session
        if not any("=== SESSION END ===" in e for e in entries[a:b]):
            bad.append(entries[a][:23])
    return bad


# ----------------------------------------------------------------------------- deep diagnosis helpers (OS level, no extra libraries)
def _run_cmd(args, timeout=15):
    """-> (returncode | None, stdout, stderr). Never raises. Output is forced to English (LC_ALL=C) so it can be parsed."""
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=_NOWIN, env=dict(os.environ, LC_ALL="C"))
        return r.returncode, r.stdout.decode("utf-8", "ignore"), r.stderr.decode("utf-8", "ignore")
    except Exception as e:
        return None, "", str(e)


def _sys_times():
    import ctypes

    class FT(ctypes.Structure):
        _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]
    idle, kern, user = FT(), FT(), FT()
    ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
    f = lambda x: (x.hi << 32) | x.lo
    return f(idle), f(kern) + f(user)  # kernel time already includes idle time


def system_cpu_percent(sample=0.7):
    """Whole-machine CPU use over `sample` seconds (Windows / Linux), None if unknown."""
    try:
        if sys.platform == "win32":
            a = _sys_times()
            time.sleep(sample)
            b = _sys_times()
            tot = b[1] - a[1]
            return 100.0 * (1.0 - (b[0] - a[0]) / tot) if tot > 0 else None
        rd = lambda: [int(x) for x in open("/proc/stat").readline().split()[1:8]]
        a = rd()
        time.sleep(sample)
        b = rd()
        tot, idle = sum(b) - sum(a), b[3] - a[3]
        return 100.0 * (1.0 - idle / tot) if tot > 0 else None
    except Exception:
        return None


def system_memory():
    """(percent used, free GB, total GB) or None."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32), ("tp", ctypes.c_uint64), ("ap", ctypes.c_uint64),
                            ("tpf", ctypes.c_uint64), ("apf", ctypes.c_uint64), ("tv", ctypes.c_uint64), ("av", ctypes.c_uint64), ("ae", ctypes.c_uint64)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return float(ms.dwMemoryLoad), ms.ap / 1e9, ms.tp / 1e9
        info = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo") if ":" in l}
        tot, av = info["MemTotal"] / 1e6, info["MemAvailable"] / 1e6
        return 100.0 * (1 - av / tot), av, tot
    except Exception:
        return None


def drive_kind(path):
    """'network' / 'removable' / 'optical' / '' for the drive a path lives on (Windows)."""
    try:
        if sys.platform.startswith("linux"):
            best, fstype = "", ""
            ap = os.path.realpath(path)
            for line in open("/proc/mounts"):
                f = line.split()
                if len(f) >= 3 and (ap == f[1] or ap.startswith(f[1].rstrip("/") + "/")) and len(f[1]) >= len(best):
                    best, fstype = f[1], f[2]
            if fstype in ("nfs", "nfs4", "cifs", "smbfs", "smb3", "fuse.sshfs", "davfs", "9p"):
                return "network"
            return "removable" if best.startswith(("/media/", "/run/media/")) else ""
        if sys.platform != "win32":
            return ""
        if path.startswith("\\\\"):
            return "network"
        root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        import ctypes
        return {2: "removable", 4: "network", 5: "optical"}.get(ctypes.windll.kernel32.GetDriveTypeW(root), "")
    except Exception:
        return ""


WIN_AUDIO_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System; using System.Text; using System.Runtime.InteropServices; using System.Globalization;
[StructLayout(LayoutKind.Sequential)] public struct PropertyKey { public Guid fmtid; public int pid; }
[StructLayout(LayoutKind.Sequential)] public struct PropVariant { public ushort vt; public ushort r1; public ushort r2; public ushort r3; public IntPtr p; public IntPtr p2; }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] public class MMDeviceEnumeratorCom { }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator { int EnumAudioEndpoints(int flow, int mask, out IMMDeviceCollection c); int GetDefaultAudioEndpoint(int flow, int role, out IMMDevice d); }
[Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceCollection { int GetCount(out uint n); int Item(uint i, out IMMDevice d); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice { int Activate(ref Guid iid, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); int OpenPropertyStore(int access, out IPropertyStore ps); int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id); int GetState(out int st); }
[Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IPropertyStore { int GetCount(out uint c); int GetAt(uint i, out PropertyKey k); int GetValue(ref PropertyKey k, out PropVariant v); int SetValue(ref PropertyKey k, ref PropVariant v); int Commit(); }
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioEndpointVolume { int a(); int b(); int c(); int d(); int e(); int GetMasterVolumeLevel(out float l); int GetMasterVolumeLevelScalar(out float l); int f(); int g(); int h(); int i(); int j(); int GetMute(out bool m); }
public static class NcvAudio {
  static string Name(IMMDevice d) {
    try { IPropertyStore ps; d.OpenPropertyStore(0, out ps); PropertyKey k = new PropertyKey(); k.fmtid = new Guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"); k.pid = 14;
      PropVariant v; ps.GetValue(ref k, out v); return Marshal.PtrToStringUni(v.p); } catch { return "?"; } }
  static string Names(IMMDeviceEnumerator en, int mask, out uint n) {
    IMMDeviceCollection col; en.EnumAudioEndpoints(0, mask, out col); col.GetCount(out n); StringBuilder sb = new StringBuilder();
    for (uint i = 0; i < n; i++) { IMMDevice d; col.Item(i, out d); if (i > 0) sb.Append("|"); sb.Append(Name(d)); } return sb.ToString(); }
  public static string Probe() {
    StringBuilder sb = new StringBuilder();
    try {
      IMMDeviceEnumerator en = (IMMDeviceEnumerator)new MMDeviceEnumeratorCom();
      IMMDevice dev; int hr = 1;
      try { hr = en.GetDefaultAudioEndpoint(0, 1, out dev); } catch { dev = null; }
      if (hr != 0 || dev == null) { sb.AppendLine("default=NONE"); }
      else {
        sb.AppendLine("default=" + Name(dev));
        Guid iid = new Guid("5CDF2C82-841E-4546-9722-0CF74078229A"); object o; dev.Activate(ref iid, 23, IntPtr.Zero, out o);
        IAudioEndpointVolume vol = (IAudioEndpointVolume)o; bool m; float v; vol.GetMute(out m); vol.GetMasterVolumeLevelScalar(out v);
        sb.AppendLine("mute=" + (m ? 1 : 0)); sb.AppendLine("vol=" + v.ToString("0.00", CultureInfo.InvariantCulture));
      }
      uint n; string act = Names(en, 1, out n); sb.AppendLine("active=" + n); sb.AppendLine("active_names=" + act);
      uint k; string off = Names(en, 14, out k); sb.AppendLine("inactive=" + k); sb.AppendLine("inactive_names=" + off);
    } catch (Exception e) { sb.AppendLine("error=" + e.Message); }
    return sb.ToString();
  }
}
'@
[NcvAudio]::Probe()
try { Get-CimInstance Win32_SoundDevice | ForEach-Object { 'wmi=' + $_.Name + ':' + $_.Status } } catch { }
"""


def windows_audio_state():
    """Windows audio: services, default output device, mute, system volume, other outputs. Returns dict (may be partial) or None."""
    if sys.platform != "win32":
        return None
    out = {"services": {}}
    for svc in ("Audiosrv", "AudioEndpointBuilder"):
        rc, so, _ = _run_cmd(["sc", "query", svc], 10)
        if rc is not None:
            out["services"][svc] = "RUNNING" in so.upper()
    enc = base64.b64encode(WIN_AUDIO_PS.encode("utf-16-le")).decode("ascii")
    rc, so, se = _run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc], 40)
    if rc is None:
        out["ps_error"] = se
        return out
    wmi = []
    for line in so.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip() == "wmi":
                wmi.append(v.strip())
            else:
                out[k.strip()] = v.strip()
    out["wmi"] = wmi
    if rc != 0 and "default" not in out and "error" not in out:
        out["ps_error"] = (se or so)[:300]
    return out


# ---- probes: each returns [(level, text)], level in ok / info / warn / error. say(msg) reports progress to the dialog.
def _p_audio_app(app, panel, say):
    out, pl = [], app.player
    say(T("Kiểm tra bộ phát âm thanh của app…"))
    mi = pygame.mixer.get_init()
    if getattr(pl, "no_audio", False):
        out.append(("error", T("Máy không có thiết bị âm thanh, NCV đang dùng bộ phát im lặng nên sẽ không nghe thấy gì. Kiểm tra card âm thanh/driver rồi mở lại NCV.")))
    elif not mi:
        out.append(("error", T("Thiết bị âm thanh chưa được mở (mixer không chạy).")))
    else:
        try:
            pygame.mixer.Sound(buffer=bytes(4096))
            out.append(("ok", T("Bộ phát âm thanh của app đang hoạt động (%s Hz, %s kênh).") % (mi[0], mi[2])))
        except Exception as e:
            out.append(("error", T("Không tạo được âm thanh thử: %s") % e))
    if not pl.tracks:
        out.append(("warn", T("Danh sách phát đang trống.")))
    elif pl.pcm is None:
        out.append(("error" if pl.err else "warn", pl.err or T("Chưa có bài nào được nạp, thử nhấp đúp vào một bài.")))
    else:
        out.append(("ok", T("Bài hiện tại đã được nạp (%.0fs).") % pl.length))
        sub = pl.pcm[::16]
        peak = int(np.max(np.abs(sub.astype(np.int32)))) if len(sub) else 0
        if peak < 60:
            out.append(("error", T("Nội dung âm thanh của bài này gần như im lặng (đỉnh %d/32767). Video hoặc file có thể không chứa tiếng thật.") % peak))
        if pl.playing and not pygame.mixer.get_busy():
            out.append(("warn", T("App báo đang phát nhưng kênh âm thanh không hoạt động.")))
    if pl.vol <= 0.01:
        out.append(("error", T("Âm lượng trong app đang ở 0.")))
    elif pl.vol < 0.08:
        out.append(("warn", T("Âm lượng trong app rất thấp (%d%%).") % int(pl.vol * 100)))
    if not pl.playing and pl.pcm is not None:
        out.append(("info", T("Trình phát đang tạm dừng, nhấn Space hoặc nút Phát.")))
    g = pl.eq_state()
    if g and sum(g) / len(g) <= -7:
        out.append(("warn", T("EQ đang cắt mạnh nhiều dải (trung bình %.1f dB) nên tiếng rất nhỏ.") % (sum(g) / len(g))))
    return out


def _posix_audio_findings(app):
    """Linux (PulseAudio / PipeWire via pactl, ALSA via amixer) and macOS (osascript): server, default output, mute, volume, other outputs."""
    import shutil
    out = []
    if sys.platform == "darwin":
        rc, so, _ = _run_cmd(["osascript", "-e", "get volume settings"], 8)
        if rc == 0:
            if "output muted:true" in so:
                out.append(("error", T("Âm thanh hệ thống đang bị tắt tiếng (Mute).")))
            m = re.search(r"output volume:(\d+)", so)
            if m:
                out.append(("warn" if int(m.group(1)) < 3 else "ok", T("Âm lượng hệ thống: %s%%.") % m.group(1)))
        return out or [("info", T("Không đọc được trạng thái âm thanh của macOS."))]
    if shutil.which("pactl"):
        rc, so, se = _run_cmd(["pactl", "info"], 8)
        if rc != 0:
            return [("error", T("Không kết nối được máy chủ âm thanh (PulseAudio/PipeWire): %s. Kiểm tra dịch vụ pipewire-pulse / pulseaudio đang chạy.") % (se or so).strip()[:120])]
        srv = re.search(r"Server Name:\s*(.+)", so)
        out.append(("ok", T("Máy chủ âm thanh: %s.") % (srv.group(1).strip() if srv else "pactl")))
        m = re.search(r"Default Sink:\s*(\S+)", so)
        sink = m.group(1) if m else None
        rc, lst, _ = _run_cmd(["pactl", "list", "short", "sinks"], 8)
        names = [l.split("\t")[1] for l in lst.splitlines() if "\t" in l]
        if not sink or not names:
            out.append(("error", T("Không có thiết bị phát âm thanh mặc định (loa/tai nghe bị rút hoặc card âm thanh chưa nhận).")))
        else:
            out.append(("ok", T("Đầu ra mặc định: %s.") % sink))
            rc, so, _ = _run_cmd(["pactl", "get-sink-mute", sink], 8)
            if rc == 0 and "yes" in so.lower():
                out.append(("error", T("Thiết bị đầu ra \"%s\" đang bị TẮT TIẾNG (Mute).") % sink))
            rc, so, _ = _run_cmd(["pactl", "get-sink-volume", sink], 8)
            m = re.search(r"(\d+)%", so)
            if m:
                v = int(m.group(1))
                out.append(("warn" if v < 3 else "ok", T("Âm lượng hệ thống: %d%%%s.") % (v, T(" (gần như bằng 0)") if v < 3 else "")))
            if len(names) > 1:
                out.append(("warn", T("Có %d đầu ra âm thanh: %s. Hãy chắc chắn bạn đang nghe đúng thiết bị mặc định; nếu vừa đổi đầu ra khi NCV đang chạy, hãy khởi động lại NCV.") % (len(names), ", ".join(names))))
        return out
    if shutil.which("amixer"):
        rc, so, _ = _run_cmd(["amixer", "get", "Master"], 8)
        if rc == 0:
            if "[off]" in so:
                out.append(("error", T("Kênh Master của ALSA đang bị tắt tiếng (Mute).")))
            m = re.search(r"\[(\d+)%\]", so)
            if m:
                out.append(("warn" if int(m.group(1)) < 3 else "ok", T("Âm lượng Master: %s%%.") % m.group(1)))
            return out
    return [("info", T("Không tìm thấy pactl hoặc amixer để kiểm tra âm thanh của hệ điều hành."))]


def _p_audio_os(app, panel, say):
    if sys.platform != "win32":
        say(T("Kiểm tra máy chủ âm thanh của hệ điều hành…"))
        return _posix_audio_findings(app)
    say(T("Kiểm tra dịch vụ và thiết bị âm thanh của Windows…"))
    st = windows_audio_state()
    out = []
    if not st:
        return out
    for svc, label in (("Audiosrv", "Windows Audio"), ("AudioEndpointBuilder", "Windows Audio Endpoint Builder")):
        if svc in st["services"]:
            if st["services"][svc]:
                out.append(("ok", T("Dịch vụ %s đang chạy.") % label))
            else:
                out.append(("error", T("Dịch vụ %s đang TẮT, nên Windows không phát được âm thanh. Mở services.msc, bật dịch vụ này và đặt Startup type là Automatic.") % label))
    if "ps_error" in st or "error" in st:
        out.append(("info", T("Không đọc được trạng thái âm lượng/ngắt tiếng của Windows (%s).") % (st.get("ps_error") or st.get("error"))[:120]))
        return out
    if st.get("default") == "NONE":
        out.append(("error", T("Windows không có thiết bị phát âm thanh mặc định đang hoạt động (loa/tai nghe bị rút, tắt hoặc driver lỗi).")))
    elif "default" in st:
        out.append(("ok", T("Đầu ra mặc định của Windows: %s.") % st["default"]))
        if st.get("mute") == "1":
            out.append(("error", T("Thiết bị đầu ra \"%s\" đang bị TẮT TIẾNG (Mute) trong Windows.") % st["default"]))
        try:
            v = float(st.get("vol", "1"))
            if v < 0.03 and st.get("mute") != "1":
                out.append(("warn", T("Âm lượng hệ thống gần như bằng 0 (%d%%).") % int(v * 100)))
            elif v >= 0.97 and app.player.vol >= 0.97:
                out.append(("warn", T("Âm lượng hệ thống và âm lượng app đều ở mức tối đa, dễ gây rè/vỡ tiếng ở loa.")))
            else:
                out.append(("ok", T("Âm lượng hệ thống: %d%%.") % int(v * 100)))
        except ValueError:
            pass
    act = [x for x in st.get("active_names", "").split("|") if x]
    if len(act) > 1:
        out.append(("warn", T("Có %d đầu ra âm thanh đang hoạt động: %s. Hãy chắc chắn bạn đang nghe đúng thiết bị đã chọn làm mặc định. "
                            "NCV mở thiết bị lúc khởi động; nếu đổi đầu ra mặc định sau đó, hãy khởi động lại NCV.") % (len(act), ", ".join(act))))
    off = [x for x in st.get("inactive_names", "").split("|") if x]
    if off:
        out.append(("info", T("Thiết bị âm thanh đang tắt hoặc bị rút: %s.") % ", ".join(off)))
    bad = [w for w in st.get("wmi", []) if not w.endswith(":OK")]
    for w in bad:
        out.append(("warn", T("Driver âm thanh báo trạng thái bất thường: %s.") % w))
    return out


def _p_lag_app(app, panel, say):
    out, P = [], app.P
    say(T("Kiểm tra cấu hình hiển thị của app…"))
    if app.saver:
        out.append(("warn", T("Chế độ pin yếu đang khóa FPS ở %d và độ phân giải ở %d. Cắm sạc hoặc tắt trong Edit > Cài đặt.") % (SAVER_FPS, SAVER_RES)))
    r = (app.gl_info.get("renderer") or "").lower()
    if any(k in r for k in ("microsoft basic", "llvmpipe", "gdi generic", "software")):
        out.append(("error", T("Đang render bằng phần mềm (%s) nên rất chậm. Cần cài driver GPU đúng.") % app.gl_info.get("renderer")))
    elif any(k in r for k in ("intel", "uhd", "hd graphics")) and app.rd.R >= 760:
        out.append(("warn", T("GPU tích hợp (%s) với độ phân giải render %d khá nặng.") % (app.gl_info.get("renderer"), app.rd.R)))
    else:
        out.append(("ok", "GPU: %s." % (app.gl_info.get("renderer") or T("không rõ"))))
    if app.rd.R >= 1280:
        out.append(("warn", T("Độ phân giải render đang ở mức rất cao (%d), tốn GPU nhiều.") % app.rd.R))
    if getattr(app, "_batt", False):
        out.append(("warn", T("Máy đang dùng pin, Windows có thể giới hạn GPU/CPU.")))
    if app.player.eq_busy():
        out.append(("info", T("EQ đang xử lý nền, có thể tốn CPU trong giây lát.")))
    # priority: the new "high priority" setting, and what the OS really applied
    if SETTINGS["high_priority"]:
        out.append(("ok", T("Cài đặt \"ưu tiên cao\" đang bật.")))
    else:
        out.append(("warn", T("Cài đặt \"ưu tiên cao\" đang TẮT trong Edit > Cài đặt. Bật lại để hình mượt hơn khi máy đang bận.")))
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes as wt
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wt.HANDLE
            k32.GetPriorityClass.argtypes = [wt.HANDLE]
            cls = k32.GetPriorityClass(k32.GetCurrentProcess())
            name = {0x20: "Normal", 0x80: "High", 0x8000: "Above normal", 0x4000: "Below normal", 0x40: "Idle", 0x100: "Realtime"}.get(cls, hex(cls))
            if SETTINGS["high_priority"] and cls in (0x20, 0x4000, 0x40):
                out.append(("warn", T("Ưu tiên đã bật nhưng Windows đang chạy NCV ở mức %s (có thể bị chính sách máy hoặc phần mềm khác ghi đè).") % name))
            else:
                out.append(("ok", T("Mức ưu tiên tiến trình hiện tại: %s.") % name))
        except Exception:
            pass
    elif hasattr(os, "getpriority"):
        nice = os.getpriority(os.PRIO_PROCESS, 0)
        if SETTINGS["high_priority"] and nice >= 0:
            out.append(("warn", T("Ưu tiên cao đã bật nhưng hệ điều hành không cho nâng (nice=%d). Cần cấp quyền nice -5 trong /etc/security/limits.conf hoặc chạy bằng quyền cao hơn.") % nice))
        else:
            out.append(("ok", T("Mức ưu tiên tiến trình (nice): %d.") % nice))
    return out


def _p_lag_os(app, panel, say):
    out = []
    say(T("Đo tải CPU và RAM của cả máy…"))
    cpu = system_cpu_percent()
    if cpu is not None:
        out.append(("warn" if cpu >= 85 else "ok", T("Tải CPU toàn máy: %.0f%%%s.") % (cpu, T(" (ứng dụng khác đang chiếm nhiều CPU)") if cpu >= 85 else "")))
    mem = system_memory()
    if mem:
        out.append(("warn" if mem[0] >= 90 else "ok", T("RAM đang dùng %.0f%% (trống %.1f GB / %.1f GB)%s.") % (
            mem[0], mem[1], mem[2], T(", máy sắp hết RAM nên dễ giật") if mem[0] >= 90 else "")))
    if sys.platform.startswith("linux"):
        try:
            gov = open("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").read().strip()
            out.append(("warn" if gov == "powersave" else "ok", "CPU governor: %s%s." % (gov, T(" (giới hạn xung nhịp, dễ giật khi render nặng)") if gov == "powersave" else "")))
        except OSError:
            pass
    if sys.platform == "win32":
        say(T("Kiểm tra chế độ nguồn của Windows…"))
        rc, so, _ = _run_cmd(["powercfg", "/getactivescheme"], 10)
        if rc == 0 and so.strip():
            low = so.lower()
            if "a1841308-3541-4fab-bc81-f71556f20b4a" in low or "saver" in low or T("tiết kiệm") in low:
                out.append(("warn", T("Windows đang ở chế độ nguồn tiết kiệm pin (%s), giới hạn hiệu năng CPU/GPU. Đổi sang Balanced hoặc High performance.") % so.split("(")[-1].strip(") \r\n")))
            else:
                out.append(("ok", T("Chế độ nguồn Windows: %s.") % so.split("(")[-1].strip(") \r\n")))
    return out


def _p_lag_fps(app, panel, say):
    out = []
    if not app.player.playing:
        return [("info", T("Chưa đo được FPS thực tế vì chưa phát nhạc (visualizer đứng yên khi không có âm thanh). Hãy phát nhạc rồi bấm Thử lại."))]
    say(T("Đo FPS thực tế trong 2 giây…"))
    n0, t0 = app._pf_n, time.monotonic()
    time.sleep(2.0)
    n1, dt = app._pf_n, time.monotonic() - t0
    if n1 >= n0 and dt > 0:
        fps = (n1 - n0) / dt
        tgt = app.target_fps(time.monotonic())
        if fps < 0.6 * tgt and fps < 50:
            out.append(("warn", T("FPS đo được %.0f, thấp hơn mục tiêu %.0f. Máy đang không theo kịp.") % (fps, tgt)))
        else:
            out.append(("ok", T("FPS đo được: %.0f (mục tiêu %.0f).") % (fps, tgt)))
    return out


def _p_file(app, panel, say):
    out, pl = [], app.player
    say(T("Kiểm tra các file trong danh sách phát…"))
    if panel.wpl_path and not os.path.isfile(panel.wpl_path):
        out.append(("warn", T("Danh sách phát đã mở không còn tồn tại: %s") % panel.wpl_path))
    if not pl.tracks:
        out.append(("warn", T("Danh sách phát đang trống.")))
    order = ([pl.cur] if 0 <= pl.cur < len(pl.tracks) else []) + [i for i in range(len(pl.tracks)) if i != pl.cur]
    for i in order[:4]:
        f = pl.tracks[i]
        name = os.path.basename(f)
        say(T("Đọc thử: %s") % name)
        if not os.path.isfile(f):
            out.append(("error", T("Không thấy file: %s (đã bị xóa, đổi tên hoặc ổ đĩa bị rút).") % f))
            continue
        if os.path.getsize(f) == 0:
            out.append(("error", T("File rỗng (0 byte): %s") % f))
            continue
        if sys.platform == "win32" and len(os.path.abspath(f)) > 255:
            out.append(("warn", T("Đường dẫn quá dài (%d ký tự), một số thư viện Windows không mở được: %s") % (len(os.path.abspath(f)), name)))
        dk = drive_kind(f)
        if dk in ("network", "removable"):
            out.append(("warn", T("File %s nằm trên ổ %s, có thể đọc chậm hoặc bị ngắt.") % (name, T("mạng") if dk == "network" else T("rời (USB)"))))
        try:
            with open(f, "rb") as fh:
                fh.read(1024)
        except OSError as e:
            out.append(("error", T("Không có quyền hoặc không mở được %s: %s") % (name, e)))
            continue
        try:
            decode_audio(f)
            out.append(("ok", T("Đọc được: %s") % name))
        except Exception as e:
            out.append(("error", T("Không giải mã được %s: %s") % (name, e)))
            ff = find_ffmpeg()
            if ff:
                rc, so, se = _run_cmd([ff, "-v", "error", "-nostdin", "-t", "5", "-i", f, "-f", "null", "-"], 40)
                line = (se.strip().splitlines() or [T("không có thông tin thêm")])[-1][:200]
                out.append(("info", T("FFmpeg đọc file này báo: %s") % line))
    return out


def _p_video(app, panel, say):
    import shutil
    out, pl = [], app.player
    say(T("Kiểm tra FFmpeg…"))
    ff = find_ffmpeg()
    if not ff:
        out.append(("warn", T("Không tìm thấy FFmpeg theo Edit > Cài đặt, app sẽ dùng chế độ dự phòng (MJPEG).")))
    else:
        ver = ffmpeg_version(ff)
        if not ver:
            out.append(("error", T("FFmpeg có sẵn nhưng không chạy được: %s (có thể bị phần mềm diệt virus chặn hoặc file hỏng).") % ff))
        else:
            out.append(("ok", T("FFmpeg chạy được: %s") % ver[:60]))
            m = re.search(r"version\s+n?(\d+)", ver)
            if m and int(m.group(1)) < 4:
                out.append(("warn", T("Bản FFmpeg này khá cũ (%s), có thể thiếu codec hoặc lỗi với file mới.") % m.group(1)))
            caps = ff_encoders(ff)
            if "libx264" not in caps:
                out.append(("warn", T("FFmpeg này không có H.264 (libx264).")))
            if SETTINGS["vid_vcodec"] == "AV1" and not (caps & {"libsvtav1", "librav1e", "libaom-av1"}):
                out.append(("warn", T("Bộ mã hóa mặc định đang là AV1 nhưng FFmpeg này không mã hóa được AV1.")))
    say(T("Kiểm tra dung lượng ổ đĩa và RAM…"))
    for label, path in ((T("ổ tạm"), tempfile.gettempdir()), (T("ổ chứa video (thư mục người dùng)"), os.path.expanduser("~"))):
        try:
            free = shutil.disk_usage(path).free / 1e9
            out.append(("error" if free < 0.5 else "warn" if free < 2 else "ok", T("Dung lượng trống %s: %.1f GB%s.") % (
                label, free, T(" (không đủ để dựng video)") if free < 0.5 else "")))
        except OSError:
            pass
    mem = system_memory()
    if mem and mem[1] < 1.5:
        out.append(("warn", T("RAM trống chỉ còn %.1f GB, dựng video độ phân giải cao có thể thất bại.") % mem[1]))
    if not pl.tracks:
        out.append(("warn", T("Danh sách phát đang trống nên không có gì để dựng.")))
    job = app.enc
    if job is not None and job.state == "error":
        out.append(("error", T("Lần dựng gần nhất lỗi: %s") % job.msg))
    return out


def _p_visual(app, panel, say):
    out, P = [], app.P
    say(T("Kiểm tra logo và ảnh nền…"))
    for (c, r), it in app.layout.cells.items():
        if it["type"] != "logo":
            continue
        tag = T("Logo ở ô (%d,%d)") % (c + 1, r + 1)
        if it.get("err"):
            out.append(("error", "%s: %s" % (tag, it["err"])))
        if it["mode"] == 4 and not (it["file"] and os.path.isfile(it["file"])):
            out.append(("error", T("%s: file ảnh logo không còn tồn tại.") % tag))
        if it["mode"] in (2, 3) and not (it["t1"].strip() or it["t2"].strip() or it["t3"].strip()):
            out.append(("warn", T("%s: chế độ chữ nhưng chưa nhập chữ nào.") % tag))
        if it.get("fpath") and not os.path.isfile(it["fpath"]):
            out.append(("warn", T("%s: file font không còn tồn tại.") % tag))
        m = it.get("mask")
        if m is not None and hasattr(m, "max") and float(np.max(m)) <= 0:
            out.append(("warn", T("%s: ảnh/chữ hoàn toàn trong suốt nên không hiện gì (ảnh logo riêng cần trắng = đặc).") % tag))
        if it["scale"] < 0.35:
            out.append(("info", T("%s: kích thước đang rất nhỏ (%d%%).") % (tag, int(it["scale"] * 100))))
        dk = drive_kind(it["file"]) if it["mode"] == 4 and it["file"] else ""
        if dk:
            out.append(("info", T("%s: ảnh nằm trên ổ %s, có thể mất khi rút ổ.") % (tag, T("mạng") if dk == "network" else T("rời"))))
    ip = P["bgImgPath"]
    if ip:
        if not os.path.isfile(ip):
            out.append(("error", T("Ảnh nền không còn tồn tại: %s") % ip))
        else:
            try:
                if os.path.splitext(ip)[1].lower() in ANIM_EXTS and find_ffmpeg():
                    ab = AnimBG(ip, find_ffmpeg())
                    w, h = ab.w, ab.h
                    out.append(("ok", T("Nền động (GIF/video) đọc được (%dx%d).") % (w, h)))
                else:
                    w, h = pygame.image.load(ip).get_size()
                    out.append(("ok", T("Ảnh nền đọc được (%dx%d).") % (w, h)))
                if max(w, h) > 8192:
                    out.append(("warn", T("Ảnh nền rất lớn (%dx%d), một số GPU từ chối ảnh quá khổ.") % (w, h)))
            except Exception as e:
                out.append(("error", T("Ảnh nền không đọc được: %s") % e))
            if os.path.getsize(ip) > 40e6:
                out.append(("info", T("File ảnh nền nặng %.0f MB, nạp có thể chậm.") % (os.path.getsize(ip) / 1e6)))
            dk = drive_kind(ip)
            if dk:
                out.append(("info", T("Ảnh nền nằm trên ổ %s, có thể mất khi rút ổ.") % (T("mạng") if dk == "network" else T("rời"))))
        if not P["bgImg"]:
            out.append(("warn", T("Ảnh nền đang tắt (chưa tick \"Ảnh nền\").")))
        elif P["bgOpacity"] <= 0.02:
            out.append(("warn", T("Độ phủ ảnh nền đang ở 0.")))
        elif P["bgUseColor"] and P["bgOpacity"] >= 0.95:
            out.append(("warn", T("Ảnh nền đang bị màu nền phủ gần kín (Phủ màu nền với độ phủ cao).")))
    if app.img_err:
        out.append(("error", T("Ảnh nền: %s") % app.img_err))
    if not P["bgImg"] and all(abs(a - b) < 0.1 for a, b in zip(P["color"], P["bg"])):
        out.append(("warn", T("Màu hạt gần trùng màu nền nên quả cầu rất khó nhìn.")))
    if not any(lv in ("warn", "error") for lv, _ in out):
        nl = sum(1 for it in app.layout.cells.values() if it["type"] == "logo")
        out.append(("ok", T("Đã kiểm tra %d logo, ảnh nền và màu sắc: không thấy dấu hiệu bất thường.") % nl))
    return out


def _p_crash(app, panel, say):
    out = []
    say(T("Kiểm tra trạng thái luồng render…"))
    if app.render_err:
        out.append(("error", T("Luồng render đã lỗi:\n%s") % app.render_err.strip().splitlines()[-1]))
    try:
        tp = os.path.join(os.path.dirname(log_path() or tempfile.gettempdir()), ".w")
        open(tp, "w").close()
        os.remove(tp)
        out.append(("ok", T("Thư mục nhật ký ghi được.")))
    except OSError as e:
        out.append(("error", T("Không ghi được thư mục nhật ký: %s") % e))
    mem = system_memory()
    if mem and mem[0] >= 92:
        out.append(("warn", T("RAM gần cạn (%.0f%%): Windows có thể đóng ứng dụng khi thiếu bộ nhớ.") % mem[0]))
    if sys.platform == "win32":
        say(T("Đọc nhật ký lỗi ứng dụng của Windows (14 ngày gần đây)…"))
        rc, so, _ = _run_cmd(["wevtutil", "qe", "Application", "/q:*[System[Provider[@Name='Application Error'] and TimeCreated[timediff(@SystemTime) <= 1209600000]]]",
                              "/c:30", "/rd:true", "/f:text"], 25)
        if rc == 0 and so.strip():
            mods = []
            for blk in re.split(r"\n(?=Event\[)", so):
                if re.search(r"python\w*\.exe|ncs|ncv", blk, re.I):  # also matches localized Windows (the labels are translated, the file names are not)
                    mm = re.search(r"Faulting module name:\s*([^,\r\n]+)", blk) or re.search(r"([A-Za-z0-9_\-]+\.(?:dll|pyd))", blk)
                    mods.append((mm.group(1) if mm else "?").strip())
            if mods:
                top = max(set(mods), key=mods.count)
                hint = ""
                lo = top.lower()
                if re.search(r"nv(oglv|wgf|lddm)|nvcuda", lo):
                    hint = T(" (driver card NVIDIA, nên cài lại driver mới)")
                elif re.search(r"atio|amdxx|aticfx|amdvlk|amdocl", lo):
                    hint = T(" (driver card AMD, nên cài lại driver mới)")
                elif re.match(r"ig|igd|igc|intel", lo):
                    hint = T(" (driver đồ họa Intel, nên cài lại driver mới)")
                out.append(("warn", T("Windows đã ghi nhận %d lần Python/NCV bị sập trong 14 ngày qua, module gây lỗi thường gặp: %s%s.") % (len(mods), top, hint)))
            else:
                out.append(("ok", T("Windows không ghi nhận Python/NCV bị sập trong 14 ngày qua.")))
    elif sys.platform.startswith("linux"):
        import shutil
        if shutil.which("coredumpctl"):
            say(T("Đọc danh sách core dump của hệ thống (14 ngày gần đây)…"))
            rc, so, _ = _run_cmd(["coredumpctl", "list", "--no-pager", "--no-legend", "--since", "14 days ago"], 15)
            n = len([l for l in so.splitlines() if re.search(r"python|ncv", l, re.I)]) if rc == 0 else 0
            out.append(("warn", T("Hệ thống đã ghi nhận %d lần Python/NCV bị sập (core dump) trong 14 ngày qua. Xem chi tiết bằng: coredumpctl info python3.") % n) if n
                       else ("ok", T("Hệ thống không ghi nhận Python/NCV bị sập trong 14 ngày qua.")))
    return out


def _p_eq(app, panel, say):
    out, pl = [], app.player
    say(T("Kiểm tra EQ và độ méo tiếng…"))
    g = pl.eq_state()
    if g and max(g) >= 9:
        out.append(("warn", T("EQ đang boost mạnh (+%.1f dB), dễ gây vỡ tiếng.") % max(g)))
    elif g:
        out.append(("ok", T("EQ đang bật, mức boost tối đa +%.1f dB.") % max(0.0, max(g))))
    else:
        out.append(("ok", T("EQ đang tắt hoặc phẳng.")))
    for name, arr in (("sau EQ", pl.pcm), (T("bản gốc"), pl.raw)):
        if arr is None:
            continue
        sub = arr[::8]
        frac = float(np.mean(np.abs(sub.astype(np.int32)) >= 32767))
        out.append(("warn" if frac > 0.001 else "ok", T("Mẫu bị cắt đỉnh (%s): %.2f%%%s.") % (name, frac * 100, T(", tiếng đã bị vỡ ngay trong file") if (frac > 0.001 and name == T("bản gốc")) else "")))
    if pl.vol >= 0.99:
        out.append(("warn", T("Âm lượng app đang ở mức tối đa.")))
    return out


def _p_log_sweep(app, panel, say):
    """Group warnings, errors and 'quiet' trouble words from the log of this session; minor problems included."""
    from .dlg_log import LOG_LINE_RE, current_session, log_level, read_log_entries
    say(T("Quét sâu nhật ký phiên này…"))
    out = []
    ses = current_session(read_log_entries(2000000))
    pat = re.compile(r"skipp|fallback|falling back|invalid|ignored|failed|could not|cannot|unavailable|missing|not found|timeout|stall|unraisable", re.I)
    groups = {}
    for e in ses:
        first = e.split("\n", 1)[0]
        lv = log_level(e)
        m = LOG_LINE_RE.match(first)
        msg = m.group(4) if m else first
        if "=== SESSION" in msg or "Diagnosis" in msg:
            continue
        if lv in ("WARN", "ERROR") or pat.search(msg):
            key = (lv, re.sub(r"\d+(\.\d+)?", "#", re.sub(r"[A-Za-z]:[\\/][^\s|]+|/[^\s|]+/[^\s|]+", "<path>", msg))[:110])
            g = groups.setdefault(key, [0, msg])
            g[0] += 1
    for (lv, _), (n, msg) in sorted(groups.items(), key=lambda kv: (kv[0][0] != "ERROR", kv[0][0] != "WARN", -kv[1][0]))[:10]:
        out.append(("error" if lv == "ERROR" else "warn", T("Nhật ký%s: %s") % (T(" (%d lần)") % n if n > 1 else "", msg[:150])))
    if not groups:
        out.append(("ok", T("Nhật ký phiên này không có cảnh báo hay lỗi nào.")))
    return out


DIAG_STEPS = {
    "audio": (_p_audio_app, _p_audio_os),
    "lag": (_p_lag_app, _p_lag_os, _p_lag_fps),
    "file": (_p_file,),
    "video": (_p_video,),
    "visual": (_p_visual,),
    "crash": (_p_crash,),
    "eq": (_p_eq, _p_audio_os),
    "other": (),
}


DIAG_AREAS = {"audio": T("Âm thanh"), "lag": T("Hiệu năng"), "file": T("File nhạc"), "video": T("Xuất video"), "visual": T("Logo/ảnh nền"), "crash": T("Ổn định"), "eq": "EQ"}


DIAG_MANUAL = {  # things the app cannot see from inside; shown only when nothing was found
    "win32": {
        "audio": T("Mở Volume Mixer của Windows: ứng dụng NCV/Python có thể bị tắt tiếng riêng. Thử rút/cắm lại tai nghe, tắt Bluetooth hoặc đổi Sound output, và tắt \"Audio enhancements\" của thiết bị."),
        "lag": T("Đóng trình duyệt/phần mềm nặng, kiểm tra Task Manager xem GPU hoặc ổ đĩa có đang bị chiếm 100%, và cập nhật driver card đồ họa."),
        "video": T("Thử chọn thư mục lưu khác, tạm tắt phần mềm diệt virus/Controlled folder access đối với thư mục lưu video."),
        "crash": T("Cập nhật driver card đồ họa, kiểm tra RAM trống và cập nhật Windows. Gửi nhật ký cho nhà phát triển nếu lỗi lặp lại."),
        "eq": T("Thử tắt EQ để so sánh, và kiểm tra các hiệu ứng âm thanh của Windows/loa (Loudness, Spatial sound)."),
    },
    "posix": {
        "audio": T("Mở pavucontrol (tab Playback) hoặc cài đặt âm thanh của môi trường desktop: ứng dụng Python có thể bị tắt tiếng riêng hoặc đang xuất ra sai thiết bị. Thử rút/cắm lại tai nghe hoặc đổi Output Device."),
        "lag": T("Đóng trình duyệt/phần mềm nặng, xem top/htop và nvidia-smi (hoặc radeontop) xem CPU/GPU có bị chiếm 100% không, và dùng driver GPU của hãng thay vì Mesa phần mềm (llvmpipe)."),
        "video": T("Kiểm tra quyền ghi của thư mục lưu video và dung lượng ổ đĩa (df -h); thử chọn thư mục khác."),
        "crash": T("Cập nhật driver GPU/Mesa, xem journalctl -xe hoặc coredumpctl, và kiểm tra RAM trống. Gửi nhật ký cho nhà phát triển nếu lỗi lặp lại."),
        "eq": T("Thử tắt EQ để so sánh, và kiểm tra các hiệu ứng âm thanh của hệ thống (PipeWire/PulseAudio, equalizer, loudness)."),
    },
    "any": {
        "file": T("Thử mở file bằng trình phát khác (VLC) để biết file có hỏng không, và chép file về ổ nội bộ."),
        "visual": T("Mở ảnh bằng trình xem ảnh khác để chắc chắn file không hỏng, và thử lưu lại dưới dạng PNG."),
    },
}


def diag_manual(kind):
    return DIAG_MANUAL["any"].get(kind) or DIAG_MANUAL["win32" if sys.platform == "win32" else "posix"].get(kind)


def diag_probe(kind, app, panel, say=lambda m: None):
    """Run the deep checks for a situation. 'other' runs everything. Returns [(level, text)]."""
    kinds = [k for k in DIAG_STEPS if k != "other"] if kind == "other" else [kind]
    out, done = [], set()
    for k in kinds:
        for fn in DIAG_STEPS[k]:
            if fn in done:
                continue
            done.add(fn)
            try:
                res = fn(app, panel, say)
            except Exception as e:
                log_exc("Diagnosis step %s crashed" % fn.__name__)
                res = [("error", T("Bước kiểm tra %s bị lỗi: %s: %s") % (fn.__name__, type(e).__name__, e))]
            if kind == "other":
                res = [(lv, "[%s] %s" % (DIAG_AREAS[k], t)) for lv, t in res]
            out += res
    if kind == "other":
        try:
            out += _p_log_sweep(app, panel, say)
        except Exception as e:
            log_exc("Diagnosis log sweep crashed")
            out.append(("error", T("Quét nhật ký bị lỗi: %s") % e))
    return out


class DiagDialog:
    """Asks what the user is experiencing, scans the log, then runs deep checks (app, Windows, hardware). Retry re-runs everything."""
    BLUE, BLUE2, SEL = "#0b5cff", "#2f6fe0", "#e3edff"
    ICON = {"ok": "✔ ", "info": "ℹ ", "warn": "⚠ ", "error": "✖ "}

    def __init__(s, panel, parent):
        s.panel, s.app = panel, panel.app
        s.sel, s.cards, s._res, s._status = None, {}, None, ""
        s.top = t = QuietTop(parent)
        t.title(T("Chẩn đoán"))
        t.transient(parent)
        t.resizable(False, False)
        t.geometry("+%d+%d" % (parent.winfo_rootx() + 60, parent.winfo_rooty() + 40))
        s.body = tk.Frame(t, padx=14, pady=12)
        s.body.pack(fill="both", expand=True)
        s._step1()

    def _clear(s):
        for w in s.body.winfo_children():
            w.destroy()

    def _step1(s):
        from .dlg_log import DIAG_ISSUES
        s._clear()
        s.cards = {}
        tk.Label(s.body, text=T("Bạn đang gặp tình huống nào?"), font=("TkDefaultFont", 11, "bold"), fg=s.BLUE).pack(anchor="w", pady=(0, 8))
        for key, title, desc, _ in DIAG_ISSUES:
            c = tk.Frame(s.body, bd=1, relief="solid", padx=12, pady=8, cursor="hand2", bg="white", width=470, height=58)
            c.pack(fill="x", pady=3)
            c.pack_propagate(False)
            l1 = tk.Label(c, text=title, font=("TkDefaultFont", 10, "bold"), fg=s.BLUE, bg="white", anchor="w")
            l2 = tk.Label(c, text=desc, fg=s.BLUE2, bg="white", anchor="w")
            l1.pack(fill="x")
            l2.pack(fill="x")
            for w in (c, l1, l2):
                w.bind("<Button-1>", lambda e, k=key: s._select(k))
            s.cards[key] = (c, l1, l2)
        row = tk.Frame(s.body)
        row.pack(fill="x", pady=(10, 0))
        tk.Button(row, text=T("Hủy"), width=9, command=s.top.destroy).pack(side="right", padx=(6, 0))
        s.btn_next = tk.Button(row, text=T("Tiếp tục"), width=10, state="disabled", command=s._run)
        s.btn_next.pack(side="right")
        if s.sel:
            s._select(s.sel)

    def _select(s, key):
        s.sel = key
        for k, ws in s.cards.items():
            for w in ws:
                w.config(bg=s.SEL if k == key else "white")
        s.btn_next.config(state="normal")

    def _run(s):
        from .dlg_log import DIAG_ISSUES, current_session, log_level, read_log_entries
        kind = s.sel
        issue = next(i for i in DIAG_ISSUES if i[0] == kind)
        log("Diagnosis started: situation='%s'" % issue[1])
        s._clear()
        tk.Label(s.body, text=issue[1], font=("TkDefaultFont", 11, "bold"), fg=s.BLUE).pack(anchor="w")
        s.lbl = tk.Label(s.body, text=T("Đang kiểm tra…"), fg=s.BLUE2, anchor="w", justify="left", wraplength=470)
        s.lbl.pack(fill="x", pady=(6, 0))
        s.pb = SlideBar(s.body, width=470)  # khối xanh dài trượt từ trái sang phải rồi lặp lại khi đang quét
        s.pb.pack(fill="x", pady=(8, 0))
        s.pb.start()
        s._res, s._status = None, T("Đang kiểm tra…")

        def say(msg):
            s._status = msg

        def work():
            try:
                say(T("Quét nhật ký…"))
                ent = read_log_entries(2000000)
                ses = current_session(ent)
                keys = issue[3]
                hits = [e for e in ses if log_level(e) in ("WARN", "ERROR") and any(k in e.lower() for k in keys)]
                extra = []
                if kind in ("crash", "other"):
                    bad = _abnormal_sessions(ent)
                    if bad:
                        extra.append(T("Các lần chạy trước (%s) kết thúc không có dấu hiệu thoát bình thường: có thể do app bị đóng đột ngột, treo, hoặc máy tắt/khởi động lại.") % ", ".join(bad[-3:]))
                    raw = "\n".join(ent).lower()
                    if "fatal python error" in raw or "windows fatal exception" in raw:
                        extra.append(T("Nhật ký có dấu vết lỗi nghiêm trọng của Python/hệ thống (fatal error)."))
                others = [e for e in ses if log_level(e) == "ERROR" and e not in hits]
                probe = diag_probe(kind, s.app, s.panel, say)  # always: the cause is often outside the app
                s._res = (hits, extra, others, probe)
            except Exception as e:
                log_exc("Diagnosis crashed")
                s._res = ([], [], [], [("error", T("Chẩn đoán bị lỗi: %s") % e)])
        threading.Thread(target=work, name="diagnose", daemon=True).start()
        s._poll(kind)

    def _poll(s, kind):
        try:
            if s._res is None:
                s.lbl.config(text=s._status)
                s.top.after(150, lambda: s._poll(kind))
                return
            s._show(kind, *s._res)
        except tk.TclError:
            pass

    def _show(s, kind, hits, extra, others, probe):
        from .dlg_log import log_level
        s.pb.stop()
        s.pb.destroy()
        s.lbl.destroy()
        txt = tk.Text(s.body, width=66, height=20, wrap="word", relief="flat", bg=s.top.cget("bg"), font="TkDefaultFont")
        sb = tk.Scrollbar(s.body, command=txt.yview)
        txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", pady=(6, 0))
        txt.pack(fill="both", expand=True, pady=(6, 0))
        txt.tag_config("h", foreground=s.BLUE, font=("TkDefaultFont", 10, "bold"), spacing1=6)
        txt.tag_config("blue", foreground=s.BLUE2)
        txt.tag_config("error", foreground="#c00000")
        txt.tag_config("warn", foreground="#b86e00")
        txt.tag_config("ok", foreground="#1a8a2a")
        txt.tag_config("info", foreground="#555555")

        def line(t, tag=()):
            txt.insert("end", t + "\n", tag)
        bad = [p for p in probe if p[0] in ("warn", "error")]
        if hits or extra:
            line(T("Dấu vết trong nhật ký:"), "h")
            for e in hits[-5:]:
                line("• " + e.split("\n", 1)[0][:220], "error" if log_level(e) == "ERROR" else "warn")
            for e in extra:
                line("• " + e, "warn")
            adv = _advice_for("\n".join(hits))
            if adv:
                line(T("Gợi ý:"), "h")
                for a in adv:
                    line("• " + a, "blue")
        if kind == "other":
            line(T("Vì chưa biết chính xác vấn đề của bạn, app đã quét toàn bộ các khu vực, kể cả lỗi nhỏ:"), "h")
        elif bad:
            line(T("Kiểm tra sâu phát hiện:"), "h")
        else:
            line(T("Đã kiểm tra sâu tình huống này (app, hệ điều hành, phần cứng):"), "h")
        shown = bad if bad else probe
        if kind == "other" and bad:
            shown = bad
        for lv, t in shown:
            line(s.ICON[lv] + t, lv)
        if bad and kind != "other":
            oks = [t for lv, t in probe if lv == "ok"]
            if oks:
                line(T("Các mục bình thường:"), "h")
                for t in oks:
                    line("✔ " + t, "ok")
        if not bad and not hits and not extra:
            line("")
            line(T("Không phát hiện lỗi nào trong những mục trên. Nếu vẫn thấy bất thường, nguyên nhân có thể nằm ngoài những gì app kiểm tra được."), "blue")
            man = diag_manual(kind)
            if man:
                line(T("Có thể thử thêm:"), "h")
                line("• " + man, "blue")
        if kind == "other" and others:
            line("")
            line(T("Nhật ký phiên này có %d lỗi (xem trong cửa sổ nhật ký).") % len(others), "warn")
        for lv, t in probe:
            if lv in ("warn", "error"):
                log("Diagnosis finding (%s): %s" % (kind, t), "ERROR" if lv == "error" else "WARN")
        log("Diagnosis finished: situation=%s | log hits=%d | findings=%d" % (kind, len(hits) + len(extra), len(bad)))
        txt.config(state="disabled")
        row = tk.Frame(s.body)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        tk.Button(row, text=T("Đóng"), width=9, command=s.top.destroy).pack(side="right", padx=(6, 0))
        tk.Button(row, text=T("Quay lại"), width=9, command=s._step1).pack(side="right", padx=(6, 0))
        tk.Button(row, text=T("Thử lại"), width=9, command=s._run).pack(side="right")
