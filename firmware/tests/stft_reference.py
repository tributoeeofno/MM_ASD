"""Shared reference for STFT validation: test signals, NumPy STFT, error metrics, physics checks.

Used by tests/test_stft.py (layer 1, host C vs NumPy) and tools/stft_board_check.py
(layers 2, 3 and 5, board vs NumPy). The test signals match TestGen_Build() in
CM7/Src/audio_record.c sample for sample (same formulas in double precision,
rounded half to even), so the host and the board process identical input.

Error definitions (float32 cannot do better than ~6e-8 of the largest value in a frame):
  norm_err     max |actual - ref| / max |ref| over each frame (whole spectrum)
  bin_rel_err  max |actual - ref| / |ref| over bins within 60 dB of the frame peak
Pass (adopted): norm_err of magnitude and power and bin_rel_err of magnitude <= 1e-4.
Strict (as first specified, kept as pass_strict): bin_rel_err of power <= 1e-4 as well.
Silence must be exactly 0.
"""
import math

import numpy as np

RATE = 16000
N = 1024
HOP = 512
BINS = N // 2 + 1
BIN_HZ = RATE / N                                  # 15.625 Hz
TEST_FRAMES = 32                                   # TEST_FRAMES in audio_record.c
TEST_SAMPLES = N + (TEST_FRAMES - 1) * HOP         # 16896
TOL = 1e-4
REL_FLOOR_DB = -60.0
WINDOW = np.hanning(N)                             # symmetric Hann, as in stft.c
WSUM = WINDOW.sum()                                # (N-1)/2 = 511.5
WSUM2 = (WINDOW ** 2).sum()

CASES = {
    0: "silence",
    1: "DC 8000",
    2: "sine 1000 Hz (bin 64), A=12000",
    3: "sine 1007.8125 Hz (bin 64.5), A=12000",
    4: "two tones 500 Hz A=8000 + 3000 Hz A=6000",
    5: "white noise, uniform +-8000",
    6: "full-scale sine 1000 Hz, A=32767",
    7: "linear chirp 100 Hz -> 7900 Hz, A=10000",
}


def generate(case, n=TEST_SAMPLES):
    """Test signal `case` as int16, identical to TestGen_Build() on the board."""
    k = np.arange(n, dtype=np.float64)
    two_pi = 2.0 * math.pi
    if case == 0:
        x = np.zeros(n)
    elif case == 1:
        x = np.full(n, 8000.0)
    elif case == 2:
        x = 12000.0 * np.sin(two_pi * 1000.0 * k / 16000.0)
    elif case == 3:
        x = 12000.0 * np.sin(two_pi * 1007.8125 * k / 16000.0)
    elif case == 4:
        x = 8000.0 * np.sin(two_pi * 500.0 * k / 16000.0) + 6000.0 * np.sin(two_pi * 3000.0 * k / 16000.0)
    elif case == 5:
        x = np.empty(n)
        r = 0x12345678
        for i in range(n):                       # xorshift32, as in C
            r ^= (r << 13) & 0xFFFFFFFF
            r ^= r >> 17
            r ^= (r << 5) & 0xFFFFFFFF
            s = ((r >> 16) - 32768) * 8000
            x[i] = abs(s) // 32768 * (1 if s >= 0 else -1)   # C division truncates toward zero
    elif case == 6:
        x = 32767.0 * np.sin(two_pi * 1000.0 * k / 16000.0)
    elif case == 7:
        x = 10000.0 * np.sin(two_pi * (100.0 * k / 16000.0 + 7800.0 * k * k / (2.0 * 16000.0 * TEST_SAMPLES)))
    else:
        raise ValueError(f"unknown case {case}")
    return np.rint(x).astype(np.int16)


def reference(samples):
    """NumPy STFT with the firmware's settings: frames start every HOP samples, no padding.
    Returns (magnitude, power) in float64, shape (frames, 513)."""
    x = np.asarray(samples, dtype=np.float64)
    starts = range(0, len(x) - N + 1, HOP)
    if len(x) < N:
        empty = np.empty((0, BINS))
        return empty, empty
    frames = np.stack([x[s:s + N] for s in starts]) * WINDOW
    mag = np.abs(np.fft.rfft(frames, n=N, axis=1))
    return mag, mag ** 2


def compare(mag, power, ref_mag, ref_power):
    """Error metrics of (mag, power) against the reference. All arrays (frames, 513)."""
    out = {"frames": int(mag.shape[0])}
    peak = ref_mag.max(axis=1, keepdims=True)
    significant = ref_mag >= peak * 10 ** (REL_FLOOR_DB / 20)
    significant &= ref_mag > 0
    for name, a, r in (("mag", mag, ref_mag), ("power", power, ref_power)):
        err = np.abs(a - r)
        rpeak = r.max(axis=1, keepdims=True)
        out[f"{name}_max_abs"] = float(err.max()) if err.size else 0.0
        with np.errstate(divide="ignore", invalid="ignore"):
            norm = np.where(rpeak > 0, err / rpeak, np.where(err > 0, np.inf, 0.0))
            out[f"{name}_norm_err"] = float(norm.max()) if norm.size else 0.0
            rel = err[significant] / r[significant]
        out[f"{name}_bin_rel_err"] = float(rel.max()) if rel.size else 0.0
        out[f"{name}_bins_checked"] = int(significant.sum())
    out["silent_reference"] = bool((ref_mag == 0).all())
    out["finite"] = bool(np.isfinite(mag).all() and np.isfinite(power).all())
    if out["silent_reference"]:
        out["pass_strict"] = out["pass"] = bool(out["mag_max_abs"] == 0 and out["power_max_abs"] == 0)
    else:
        out["pass_strict"] = bool(max(out["mag_norm_err"], out["power_norm_err"],
                                      out["mag_bin_rel_err"], out["power_bin_rel_err"]) <= TOL)
        out["pass"] = adopted_ok(out)
    out["pass_strict"] = out["pass_strict"] and out["finite"]
    out["pass"] = out["pass"] and out["finite"]
    return out


def adopted_ok(m):
    """Adopted criterion (2026-12-03): per-bin relative error on magnitude only; power is judged by its
    normalised error. Power's per-bin relative error is 2x magnitude's (P = M^2), so applying 1e-4 to it
    asks bins near -60 dB for more than float32 can give."""
    return bool(max(m["mag_norm_err"], m["power_norm_err"], m["mag_bin_rel_err"]) <= TOL)


def _db(x):
    return 20 * math.log10(x) if x > 0 else -math.inf


def physics(case, mag, samples=None):
    """Checks against closed-form expectations (not against NumPy). Returns a list of dicts:
    check, expected, measured, pass. `mag` is (frames, 513) from the device under test."""
    m = np.asarray(mag, dtype=np.float64)
    first = m[0]
    checks = []

    def add(check, expected, measured, ok):
        checks.append({"check": check, "expected": expected, "measured": measured, "pass": bool(ok)})

    def tone(bin_, amp, label, others=()):
        peak_expected = amp * WSUM / 2                     # A*(N-1)/4 for symmetric Hann
        pk = float(first[bin_])
        add(f"{label}: magnitude at bin {bin_}", f"A*(N-1)/4 = {peak_expected:.0f} (+-0.1%)",
            f"{pk:.0f} ({100 * (pk / peak_expected - 1):+.4f}%)", abs(pk / peak_expected - 1) <= 1e-3)
        for nb in (bin_ - 1, bin_ + 1):
            d = _db(first[nb] / pk)
            add(f"{label}: leakage bin {nb}", "-6.02 dB (+-0.1 dB)", f"{d:.3f} dB", abs(d + 6.02) <= 0.1)
        far = [b for b in range(BINS) if all(abs(b - c) >= 3 for c in (bin_,) + tuple(others))]
        d = _db(first[far].max() / pk)
        add(f"{label}: bins >= 3 away", "below -60 dB", f"{d:.1f} dB", d < -60)

    if case == 0:
        add("all bins zero", "0", f"max {m.max():g}", m.max() == 0)
    elif case == 1:
        dc = float(first[0])
        add("DC bin magnitude", f"A*(N-1)/2 = {8000 * WSUM:.0f} (+-0.1%)", f"{dc:.0f}",
            abs(dc / (8000 * WSUM) - 1) <= 1e-3)
        d = _db(first[1] / dc)
        add("bin 1 relative to DC", "-6.02 dB (+-0.1 dB)", f"{d:.3f} dB", abs(d + 6.02) <= 0.1)
        add("peak bin", "0", str(int(first.argmax())), first.argmax() == 0)
    elif case in (2, 6):
        amp = 12000 if case == 2 else 32767
        add("peak bin", "64 (1000.0 Hz)", f"{int(first.argmax())} ({first.argmax() * BIN_HZ:.1f} Hz)",
            first.argmax() == 64)
        tone(64, amp, "tone")
        if case == 6:
            add("no overflow (all finite, peak < 2^24)", "finite", f"max {m.max():.0f}",
                np.isfinite(m).all() and m.max() < 2 ** 24)
    elif case == 3:
        a, b = float(first[64]), float(first[65])
        add("two largest bins", "64 and 65", str(sorted(int(i) for i in np.argsort(first)[-2:])),
            sorted(np.argsort(first)[-2:]) == [64, 65])
        d = _db(b / a)
        add("bin 65 vs bin 64", "0 dB (+-0.05 dB)", f"{d:.3f} dB", abs(d) <= 0.05)
        loss = _db(max(a, b) / (12000 * WSUM / 2))
        add("scalloping loss vs on-bin tone", "-1.42 dB (+-0.05 dB)", f"{loss:.3f} dB", abs(loss + 1.42) <= 0.05)
    elif case == 4:
        top = sorted(int(i) for i in np.argsort(first)[-2:])
        add("two largest bins", "32 (500 Hz) and 192 (3000 Hz)", str(top), top == [32, 192])
        tone(32, 8000, "500 Hz tone", others=(192,))
        tone(192, 6000, "3000 Hz tone", others=(32,))
    elif case == 5:
        sigma2 = float(np.var(samples.astype(np.float64))) if samples is not None else (8000 ** 2) / 3
        expected = sigma2 * WSUM2
        measured = float((m[:, 1:-1] ** 2).mean())
        add("mean power per bin", f"var(x)*sum(w^2) = {expected:.4g} (+-5%)",
            f"{measured:.4g} ({100 * (measured / expected - 1):+.2f}%)", abs(measured / expected - 1) <= 0.05)
        d = _db(m[:, 1:-1].max() / m[:, 1:-1].mean())
        add("spectrum flat (no tonal peak)", "max/mean < 15 dB", f"{d:.1f} dB", d < 15)
    elif case == 7:
        T = TEST_SAMPLES
        bad = 0
        worst = 0.0
        for f in range(m.shape[0]):
            centre = f * HOP + N / 2
            f_inst = 100.0 + 7800.0 * centre / T
            err_bins = abs(m[f].argmax() - f_inst / BIN_HZ)
            worst = max(worst, err_bins)
            bad += err_bins > 1.0
        add("peak tracks the sweep (frame centre)", "within 1 bin in every frame",
            f"worst {worst:.2f} bins, {bad} frames off", bad == 0)
    return checks


def frame_count_check(n_frames, n_samples):
    expected = 1 + (n_samples - N) // HOP if n_samples >= N else 0
    return {"check": "frames produced", "expected": str(expected), "measured": str(n_frames),
            "pass": n_frames == expected}


def best_alignment(mag, samples, max_shift=8):
    """Sample offset (-max_shift..+max_shift) at which NumPy frames best match `mag`.
    0 means frame k covers samples [k*HOP, k*HOP + N), as intended."""
    x = np.asarray(samples, dtype=np.float64)
    best = None
    scores = {}
    for s in range(-max_shift, max_shift + 1):
        n = mag.shape[0]
        starts = [k * HOP + s for k in range(n)]
        if starts[0] < 0 or starts[-1] + N > len(x):
            continue
        ref = np.abs(np.fft.rfft(np.stack([x[a:a + N] for a in starts]) * WINDOW, axis=1))
        score = float(np.abs(ref - mag).max() / max(ref.max(), 1e-30))
        scores[s] = score
        if best is None or score < scores[best]:
            best = s
    return best, scores
