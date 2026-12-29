from .deps import np


# ----------------------------------------------------------------------------- âm thanh
class Analyzer:
    """FFT (cửa sổ Hamming như GLava) -> NB band log 40Hz..14kHz, dB -> 0..1, gravity + làm mượt."""
    N, NB = 4096, 96

    def __init__(s, sr):
        s.sr = sr
        s.win = (0.53836 - 0.46164 * np.cos(2 * np.pi * np.arange(s.N) / s.N)).astype(np.float32)
        s.norm = 2.0 / float(s.win.sum())
        f = np.fft.rfftfreq(s.N, 1.0 / sr)
        edges = np.geomspace(40.0, min(14000.0, sr * 0.45), s.NB + 1)
        s.idx = np.clip(np.searchsorted(f, edges), 0, len(f) - 1)
        s.spec = np.zeros(s.NB, np.float32)
        s._seg = np.zeros(s.N, np.float32)

    def update(s, mono, pos, dt, gain_db, active):
        if active and mono is not None:
            st = int(pos * s.sr) - s.N // 2
            seg = s._seg
            seg.fill(0.0)
            a, b = max(0, st), min(len(mono), st + s.N)
            if b > a:
                seg[a - st:b - st] = mono[a:b]
            mag = np.abs(np.fft.rfft(seg * s.win)) * s.norm
            bands = np.maximum.reduceat(mag, s.idx)[:-1]
            v = np.clip((20.0 * np.log10(bands + 1e-9) + 45.0 + gain_db) / 40.0, 0.0, 1.0)
        else:
            v = np.zeros(s.NB, np.float32)
        s.spec = np.where(v > s.spec, s.spec + (v - s.spec) * 0.8, np.maximum(v, s.spec - 3.0 * dt)).astype(np.float32)

    def sm(s, p):
        return float(np.interp(p * (s.NB - 1), np.arange(s.NB), s.spec))

    def values(s, P):
        """(audioRadius, finalAudio) - đúng công thức trong 1.frag (sorting network = sort tăng dần)."""
        a_r = max(s.sm(0.1), s.sm(0.15))
        a = sorted(max(s.sm(p), s.sm(p + 0.05)) for p in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9))
        mix = lambda x, y, t: x * (1 - t) + y * t
        a76, a10 = a[7] * a[6], a[1] * a[0]
        i1 = mix(a76 - a10, a76, a[5])
        i2 = mix(a[6] * mix(a[7] - a[0], a[6] - a[3], a76) - a10 ** 1.05, a76, a[5] * a[4])
        return a_r, P["fractalAudioMultiplier"] * mix(i1, i2, P["fractalAudioMixing"])
