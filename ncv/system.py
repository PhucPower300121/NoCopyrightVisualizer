import os
import sys
from .core import log, log_exc, log_warn


_PW = {"done": False}


def boost_priority():
    """Windows: giữ quyền ưu tiên (CPU HIGH, GPU HIGH, MMCSS, tắt throttle) để không giật khi app khác nặng.
    Không dùng timeBeginPeriod(1): vòng lặp ngủ bằng time.sleep (Python >= 3.11 tự dùng timer độ phân giải cao)."""
    if sys.platform != "win32":  # Linux/macOS: raising priority needs privileges (CAP_SYS_NICE / limits.conf), so just try
        if not _PW["done"]:
            _PW["done"] = True
            try:
                os.nice(-5)
                log("Process priority raised (nice -5)")
            except (OSError, AttributeError) as e:
                log_warn("Could not raise process priority (%s); staying at normal priority. Grant 'nice -5' via /etc/security/limits.conf to enable." % e)
        return
    if _PW["done"]:
        return
    _PW["done"] = True
    import ctypes
    from ctypes import wintypes as wt

    def attempt(fn):
        try:
            fn()
        except Exception:
            pass

    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wt.HANDLE
    k32.GetCurrentThread.restype = wt.HANDLE
    k32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]
    k32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
    proc, thr = k32.GetCurrentProcess(), k32.GetCurrentThread()
    attempt(lambda: k32.SetPriorityClass(proc, 0x00000080))
    attempt(lambda: k32.SetThreadPriority(thr, 2))

    class THROTTLE(ctypes.Structure):
        _fields_ = [("Version", wt.ULONG), ("ControlMask", wt.ULONG), ("StateMask", wt.ULONG)]

    def throttle():
        st = THROTTLE(1, 0x1, 0)  # EXECUTION_SPEED, StateMask=0 -> tắt throttle (EcoQoS)
        k32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        k32.SetProcessInformation(proc, 4, ctypes.byref(st), ctypes.sizeof(st))
    attempt(throttle)

    def gpu():
        g = ctypes.windll.gdi32.D3DKMTSetProcessSchedulingPriorityClass
        g.argtypes = [wt.HANDLE, ctypes.c_int]
        g(proc, 4)  # D3DKMT_SCHEDULINGPRIORITYCLASS_HIGH
    attempt(gpu)

    def mmcss():
        f = ctypes.windll.avrt.AvSetMmThreadCharacteristicsW
        f.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
        f.restype = wt.HANDLE
        f("Games", ctypes.byref(wt.DWORD(0)))
    attempt(mmcss)


def normal_priority():
    """Windows: undo boost_priority() (normal CPU priority) when the user turns the option off."""
    if sys.platform != "win32":
        if _PW["done"]:
            log("Priority was raised with nice; an unprivileged process cannot lower it again, it returns to normal on the next launch")
        return
    try:
        import ctypes
        from ctypes import wintypes as wt
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetCurrentThread.restype = wt.HANDLE
        k32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]
        k32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00000020)
        k32.SetThreadPriority(k32.GetCurrentThread(), 0)
        _PW["done"] = False
    except Exception:
        log_exc("Could not restore normal process priority")


def power_status():
    """(on_ac: bool | None, battery_percent: int | None). (None, None) when unknown (desktop PCs / no battery data)."""
    if sys.platform.startswith("linux"):
        try:
            base, bat, mains = "/sys/class/power_supply", None, None
            rd = lambda p: open(p, "r").read().strip()
            for d in sorted(os.listdir(base)):
                t = rd(os.path.join(base, d, "type"))
                if t == "Battery" and bat is None:
                    bat = (int(rd(os.path.join(base, d, "capacity"))), rd(os.path.join(base, d, "status")))
                elif t in ("Mains", "USB"):
                    mains = bool(mains) or rd(os.path.join(base, d, "online")) == "1"
            if bat is None:
                return None, None  # desktop: no battery, the saver never triggers
            return (mains if mains is not None else bat[1] != "Discharging"), bat[0]
        except Exception:
            return None, None
    if sys.platform != "win32":
        return None, None
    try:
        import ctypes
        from ctypes import wintypes as wt

        class SPS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", wt.DWORD), ("BatteryFullLifeTime", wt.DWORD)]
        st = SPS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            ac = None if st.ACLineStatus == 255 else st.ACLineStatus == 1
            return ac, (None if st.BatteryLifePercent == 255 else int(st.BatteryLifePercent))
    except Exception:
        pass
    return None, None


def on_battery():
    return power_status()[0] is False


SAVER_FPS, SAVER_RES = 10, 256  # battery saver limits (extremely low)
