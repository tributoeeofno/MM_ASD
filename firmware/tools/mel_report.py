"""Mel + log section of firmware/validation/summary.md (called by tools/stft_report.py).

    .venv\\Scripts\\python firmware\\tools\\stft_report.py     # rebuilds the whole summary, this section included
"""
import json
import pathlib

V = pathlib.Path(__file__).resolve().parent.parent / "validation"

CRITERIA = """\
### Pass criteria (fixed 2026-12-03, before any Mel result was produced)

Reference: float64 throughout. `librosa.filters.mel(sr=16000, n_fft=1024, n_mels=128, fmin=0, fmax=8000,
htk=False, norm="slaney", dtype=float64)` applied to the power spectrum × 1/32768², then `np.log(S + β)`, β = 1.
Definitions and code: `firmware/tests/mel_reference.py`.

| Id | What | Criterion |
|---|---|---|
| W1 | C filter table vs librosa float32 filterbank | bit-identical (0 entries differ) |
| W2 | librosa float32 vs float64 filterbank | same non-zero pattern, relative difference ≤ 2⁻²⁴ |
| M1 | stage alone (mel.c fed the same float32 power as the reference): S per band | relative error ≤ 1e-5 where reference > 0; exactly 0 where reference = 0 |
| L1 | stage alone: ln(S + β) | absolute error ≤ 1e-5 |
| E1 | end to end (int16 PCM → stft.c → mel.c vs float64 from the same PCM): S | normalised error max\\|S − S_ref\\| / max S_ref ≤ 1e-4 per frame |
| E2 | end to end: S per band, bands within 60 dB (10·log10) of the frame's largest band | relative error ≤ 1e-3 |
| E3 | end to end: ln(S + β) | absolute error ≤ 1e-4 in every band |
| Z1 | all outputs | finite (no NaN, no ±inf); ln(S + β) ≥ ln β |
| Z2 | silence | S = 0 and ln(S + β) = ln β (= 0) exactly |
| P | closed form: on-bin tones (1000 Hz A=12000, full scale, 500 + 3000 Hz) | S of the tone's band = (A(N−1)/4)²/32768² · (w[k] + (w[k−1] + w[k+1])/4) within ±0.1%; peak band as predicted |
| P | closed form: white noise | mean over bands of S / (var(x)·Σwin²·Σ_k W[m,k]) = 1 ± 5% |
| R1 | host: the training recipe in FEATURE_SPEC.md (librosa) vs the reference | band relative error ≤ 1e-5 (within 60 dB), \\|ln\\| error ≤ 1e-5, same frame count |
| C1 | host: PCM push size 1, 7, 16 vs 512 | bit-identical output |
| B1 | host: β configurable | β = 0.5 and 1e-3 meet M1/L1/Z1/Z2; β ≤ 0 and NaN rejected by `MEL_Init` |
| S1 | board: streamed frames of modes 0–4 | mode 0 = the PCM pushed (sample for sample); modes 1–4 = the board's float arrays bit for bit |
| D1 | board: mode switch, each mode 0–4 via the serial command | header mode/format/length correct; ≥ 90 frames in 3 s; 0 missing frame counters; 0 bad checksums |
| T1 | board timing, ≥ 1000 consecutive frames, default mode 4 streaming | worst STFT + mel + log < 32 ms (hop); worst STFT + mel + log + send < 32 ms; 0 ms audio dropped; 0 stream frames missing |
| T2 | board timing, heaviest stream (mode 2, 2 KB float frames) | same as T1 |

Why E2 is 1e-3 and not 1e-4: the float32 STFT's power error scales with the frame's peak (see *Power
criterion* above), so a band 60 dB below the largest one can carry a relative error of ~2–3e-4 from the
STFT alone. 1e-3 leaves a margin and is still ≥ 10× below the error of any wrong weight, bin index or
scale (≥ 1e-2). The stage itself is held to M1/L1 (1e-5), where the STFT error is excluded.
"""


def load(name):
    p = V / name
    return json.loads(p.read_text()) if p.exists() else None


def fmt(x):
    return "0" if x == 0 else f"{x:.2e}"


def pf(ok):
    return "PASS" if ok else "**FAIL**"


def section():
    out = []
    w = out.append
    w("## Mel filterbank + log stage (mel.c)\n")
    w("Added on branch `mel-log-features`; spec in `firmware/FEATURE_SPEC.md` (provisional). Same layered "
      "approach as the STFT: host C vs float64 reference, known signals on the board, microphone on the board, "
      "mode switch and timing.\n")
    w(CRITERIA)
    h = load("mel_layer1_host.json")
    w("### Mel layer 1: host C (stft.c + mel.c) vs float64 reference\n")
    if not h:
        w("Pending.\n")
    else:
        w(f"Compiler: {h['meta']['compiler']}; librosa {h['meta']['librosa']}, numpy {h['meta']['numpy']}.\n")
        w("| Check | Measured | Result |\n|---|---|---|")
        for c in h["filterbank_checks"] + h["beta_checks"]:
            w(f"| {c['check']} | {c['measured']} | {pf(c['pass'])} |")
        w("")
        w("| Signal | Frames | Stage: S rel. err / ln err | E2E: S norm. err / band rel. err / ln err | ln(S+1) range | Checks | Result |")
        w("|---|---|---|---|---|---|---|")
        for r in h["results"]:
            st, e = r["stage"], r["e2e"]
            w(f"| {r['case']} | {st['frames']} | {fmt(st['mel_rel_err'])} / {fmt(st['log_abs_err'])} | "
              f"{fmt(e['mel_norm_err'])} / {fmt(e['mel_band_rel_err'])} / {fmt(e['log_abs_err'])} | "
              f"{r['log_mel_range'][0]:.4g} … {r['log_mel_range'][1]:.4g} | "
              f"{sum(c['pass'] for c in r['checks'])}/{len(r['checks'])} | {pf(r['overall_pass'])} |")
        w("")
        w("Closed-form checks (host):\n")
        w("| Signal | Check | Expected | Measured | Result |\n|---|---|---|---|---|")
        for r in h["results"]:
            for c in r["checks"]:
                if not c["check"].startswith(("frames", "C1", "scale")):
                    w(f"| {r['case'].split(':')[0]} | {c['check']} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
        w("")
    for name, title in (("mel_layer2_board.json", "Mel layer 2: known signals on the board"),
                        ("mel_layer3_mic.json", "Mel layer 3: microphone on the board"),
                        ("mel_modes.json", "Mode switch"),
                        ("mel_timing.json", "Timing: STFT + mel + log")):
        w(f"### {title}\n")
        d = load(name)
        if not d:
            w("Pending.\n")
            continue
        w(d.get("markdown", ""))
        w("")
    return "\n".join(out)
