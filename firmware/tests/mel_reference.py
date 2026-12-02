"""Reference and pass criteria for the Mel + log stage (firmware/FEATURE_SPEC.md).

Used by tests/test_mel.py (host) and tools/mel_board_check.py (board). The reference is
float64 throughout: librosa.filters.mel(..., dtype=float64) applied to a float64 power
spectrum scaled by 1/32768^2, then np.log(S + beta).

Pass criteria (fixed 2026-12-03, before any result was seen; also in validation/summary.md):

Stage alone (mel.c fed the very same float32 power spectrum as the reference):
  W1  C filter table (dense) == librosa float32 filterbank, bit for bit
  W2  librosa float32 vs float64 filterbank: same non-zero pattern, relative difference <= 2^-24
  M1  per-band relative error of S <= 1e-5 for every band with reference > 0; bands with
      reference 0 exactly 0. (A sum of n non-negative float32 terms has relative error <= ~n*2^-24;
      n <= 24 here, so ~1.4e-6.)
  L1  absolute error of ln(S + beta) <= 1e-5 in every band
End to end (stft.c + mel.c from int16 PCM, vs float64 NumPy STFT + mel + log of the same PCM):
  E1  mel normalised error  max|S - S_ref| / max S_ref  <= 1e-4 in every frame (as the STFT)
  E2  mel per-band relative error <= 1e-3 for bands within 60 dB (10 log10) of the frame's
      largest band. Float32 STFT power errors scale with the frame peak, so a band 60 dB down can
      reach ~2-3e-4; 1e-3 keeps a margin and is still >= 10x below any filter/indexing error.
  E3  absolute error of ln(S + beta) <= 1e-4 in every band
Both:
  Z1  every output finite (no NaN/inf), ln(S + beta) >= ln(beta)
  Z2  silence gives S = 0 and ln(S + beta) = ln(beta) exactly (0 for beta = 1)
  P*  closed-form checks per signal (see physics())
Host only:
  R1  the librosa training recipe in FEATURE_SPEC.md (librosa.feature.melspectrogram, center=False,
      np.hanning window, PCM / 32768) matches this reference: per-band relative error <= 1e-5 within
      60 dB of the frame's largest band, |ln| error <= 1e-5
  C1  output independent of the PCM push size (1, 7, 16, 512 samples): bit-identical
  B1  beta is configurable (0.5 and 1e-3 meet M1/L1/Z1) and beta <= 0 is rejected by MEL_Init
"""
import math

import numpy as np

import stft_reference as R

N_MELS = 128
FMIN, FMAX = 0.0, 8000.0
BETA = 1.0
SCALE = 1.0 / 32768.0 ** 2

TOL_W2 = 2.0 ** -24
TOL_M1 = 1e-5
TOL_L1 = 1e-5
TOL_E1 = 1e-4
TOL_E2 = 1e-3
TOL_E3 = 1e-4
TOL_R1 = 1e-5
FLOOR_DB_E2 = -60.0


def filters(dtype=np.float64):
    import librosa
    return librosa.filters.mel(sr=R.RATE, n_fft=R.N, n_mels=N_MELS, fmin=FMIN, fmax=FMAX, htk=False,
                               norm="slaney", dtype=dtype)


_W64 = None


def w64():
    global _W64
    if _W64 is None:
        _W64 = filters(np.float64)
    return _W64


def mel_from_power(power, beta=BETA):
    """float64 reference of the stage from a power spectrum (frames, 513) in int16 units."""
    s = (np.asarray(power, dtype=np.float64) * SCALE) @ w64().T
    return s, np.log(s + beta)


def reference(pcm, beta=BETA):
    """float64 end-to-end reference from int16 PCM: (power, mel, log-mel)."""
    _, power = R.reference(pcm)
    s, l = mel_from_power(power, beta)
    return power, s, l


def librosa_recipe(pcm, beta=BETA):
    """The training-side recipe written in FEATURE_SPEC.md (librosa only)."""
    import librosa
    y = np.asarray(pcm, dtype=np.float64) / 32768.0
    s = librosa.feature.melspectrogram(y=y, sr=R.RATE, n_fft=R.N, hop_length=R.HOP, win_length=R.N,
                                       window=np.hanning(R.N), center=False, power=2.0, n_mels=N_MELS,
                                       fmin=FMIN, fmax=FMAX, htk=False, norm="slaney")
    return s.T, np.log(s.T + beta)


def _finite(*arrays):
    return all(np.isfinite(a).all() for a in arrays)


def compare_stage(mel, logm, ref_mel, ref_log, beta=BETA):
    """M1, L1, Z1 for the stage alone."""
    mel, logm = np.asarray(mel, np.float64), np.asarray(logm, np.float64)
    pos = ref_mel > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.abs(mel - ref_mel)[pos] / ref_mel[pos]
    zero_ok = bool((mel[~pos] == 0).all())
    out = {"frames": int(mel.shape[0]),
           "mel_rel_err": float(rel.max()) if rel.size else 0.0,
           "mel_zero_bands_exact": zero_ok,
           "log_abs_err": float(np.abs(logm - ref_log).max()) if logm.size else 0.0,
           "finite": _finite(mel, logm),
           "log_min": float(logm.min()) if logm.size else 0.0}
    out["pass"] = bool(out["mel_rel_err"] <= TOL_M1 and zero_ok and out["log_abs_err"] <= TOL_L1 and out["finite"]
                       and out["log_min"] >= math.log(beta) - 1e-7)
    return out


def compare_e2e(mel, logm, ref_mel, ref_log, beta=BETA):
    """E1, E2, E3, Z1 for the whole pipeline."""
    mel, logm = np.asarray(mel, np.float64), np.asarray(logm, np.float64)
    err = np.abs(mel - ref_mel)
    peak = ref_mel.max(axis=1, keepdims=True)
    silent = (peak == 0).ravel()
    with np.errstate(divide="ignore", invalid="ignore"):
        norm = np.where(peak > 0, err / np.where(peak > 0, peak, 1), np.where(err > 0, np.inf, 0.0))
        sig = (ref_mel >= peak * 10 ** (FLOOR_DB_E2 / 10)) & (ref_mel > 0)
        rel = err[sig] / ref_mel[sig]
    out = {"frames": int(mel.shape[0]),
           "mel_norm_err": float(norm.max()) if norm.size else 0.0,
           "mel_band_rel_err": float(rel.max()) if rel.size else 0.0,
           "bands_checked": int(sig.sum()),
           "log_abs_err": float(np.abs(logm - ref_log).max()) if logm.size else 0.0,
           "finite": _finite(mel, logm),
           "log_min": float(logm.min()) if logm.size else 0.0,
           "silent_frames": int(silent.sum())}
    out["pass"] = bool(out["mel_norm_err"] <= TOL_E1 and out["mel_band_rel_err"] <= TOL_E2
                       and out["log_abs_err"] <= TOL_E3 and out["finite"]
                       and out["log_min"] >= math.log(beta) - 1e-7)
    return out


def silence_check(mel, logm, beta=BETA):
    exp_log = np.float32(np.log(np.float32(beta)))
    ok = bool((np.asarray(mel) == 0).all() and (np.asarray(logm, np.float32) == exp_log).all())
    return {"check": "silence: S = 0 and ln(S + beta) = ln(beta) exactly", "expected": f"0 and {float(exp_log):g}",
            "measured": f"max S {float(np.max(mel)):g}, log in [{float(np.min(logm)):g}, {float(np.max(logm)):g}]",
            "pass": ok}


def _tone_band(bin_):
    """Mel band and its closed-form S for a Hann-windowed on-bin tone of amplitude 1 at bin `bin_`:
    P[bin] = (A (N-1)/4)^2 and P[bin +- 1] = P[bin]/4; all other bins < -78 dB."""
    w = w64()
    resp = w[:, bin_] + (w[:, bin_ - 1] + w[:, bin_ + 1]) / 4
    m = int(np.argmax(resp))
    return m, resp


def tone_exact(case, mel):
    """Informative check added after the first host run (does not count for pass/fail).
    The P check above uses the idealised Hann neighbours P[k+-1] = P[k]/4. For the symmetric Hann
    (np.hanning, N-1 in the denominator) they are 0.28% larger (-6.008 dB, see the STFT physics checks)
    and bins +-2 are not exactly zero. Here the expected S uses the exact spectrum of the window
    (float64 DFT of the windowed tone, all bins) with the same +-0.1% tolerance."""
    tones = {2: [(64, 12000.0)], 6: [(64, 32767.0)], 4: [(32, 8000.0), (192, 6000.0)]}.get(case, [])
    mel = np.asarray(mel, np.float64)
    out = []
    n = np.arange(R.N)
    x = sum(a * np.sin(2 * np.pi * b * n / R.N) for b, a in tones)   # every frame starts at the same phase
    p = np.abs(np.fft.rfft(x * R.WINDOW)) ** 2 * SCALE
    for bin_, amp in tones:
        m, _ = _tone_band(bin_)
        expected = float(w64()[m] @ p)
        got = float(np.median(mel[:, m]))
        dev = got / expected - 1
        out.append({"check": f"P' {bin_ * R.BIN_HZ:g} Hz tone, exact symmetric-Hann spectrum: S of band {m}",
                    "expected": f"{expected:.6g} (+-0.1%)", "measured": f"{got:.6g} ({100 * dev:+.5f}%)",
                    "pass": bool(abs(dev) <= 1e-3), "informative": True})
    return out


def physics(case, mel, frames_slice=slice(None)):
    """Closed-form checks on the mel power S (frames, 128) for the test signals of stft_reference."""
    mel = np.asarray(mel, np.float64)[frames_slice]
    checks = []

    def add(check, expected, measured, ok):
        checks.append({"check": check, "expected": expected, "measured": measured, "pass": bool(ok)})

    def tone(bin_, amp, label):
        m, resp = _tone_band(bin_)
        expected = (amp * (R.N - 1) / 4) ** 2 * SCALE * resp[m]
        got = float(np.median(mel[:, m]))
        dev = got / expected - 1
        add(f"{label}: S of mel band {m} (largest weight at bin {bin_})",
            f"(A(N-1)/4)^2 / 32768^2 * (w[{bin_}] + (w[{bin_ - 1}] + w[{bin_ + 1}])/4) = {expected:.6g} (+-0.1%)",
            f"{got:.6g} ({100 * dev:+.4f}%)", abs(dev) <= 1e-3)
        return m

    if case == 0:
        pass  # silence_check covers it
    elif case in (2, 6):
        amp = 12000.0 if case == 2 else 32767.0
        m = tone(64, amp, "1000 Hz tone")
        peak = np.argmax(mel, axis=1)
        add("peak mel band in every frame", f"{m}", f"{sorted(set(peak.tolist()))}", (peak == m).all())
    elif case == 4:
        m1 = tone(32, 8000.0, "500 Hz tone")
        m2 = tone(192, 6000.0, "3000 Hz tone")
        # the two tones' bands are the two largest local maxima of the mean spectrum
        avg = mel.mean(axis=0)
        lm = [i for i in range(1, N_MELS - 1) if avg[i] >= avg[i - 1] and avg[i] >= avg[i + 1]]
        top = sorted(sorted(lm, key=lambda i: avg[i])[-2:])
        add("two largest mel peaks", f"{sorted([m1, m2])}", f"{top}", top == sorted([m1, m2]))
    elif case == 5:
        x = R.generate(5).astype(np.float64) / 32768.0
        expected = x.var() * R.WSUM2 * w64().sum(axis=1)
        ratio = mel.mean(axis=0) / expected
        add("noise: mean S per band / (var(x) * sum(win^2) * sum_k W[m,k]), mean over bands",
            "1 (+-5%)", f"{ratio.mean():.4f}", abs(ratio.mean() - 1) <= 0.05)
    return checks
