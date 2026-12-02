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


def plots():
    """Board vs reference plots for the Mel section (called while stft_report's style is active)."""
    import sys
    import matplotlib.pyplot as plt
    import numpy as np
    sys.path.insert(0, str(V.parent / "tests"))
    import mel_reference as M
    out = {}
    PL = V / "plots"
    PL.mkdir(exist_ok=True)
    board_c, ref_c, base_c = "#257de0", "#f47230", "#00b894"
    mic = V / "raw" / "mel_layer3_mic.npz"
    if mic.exists():
        d = np.load(mic)
        bursts = sorted({k.split("_")[0] for k in d.keys()})
        err = []
        for b in bursts:
            _, _, ref_log = M.reference(d[f"{b}_pcm"])
            err.append(np.abs(d[f"{b}_logmel"] - ref_log[:len(d[f"{b}_logmel"])]))
        err = np.concatenate(err)
        b0 = bursts[0]
        _, _, ref_log = M.reference(d[f"{b0}_pcm"])
        fig, axs = plt.subplots(2, 1, figsize=(7, 5.5), height_ratios=[2, 1.3], sharex=True)
        axs[0].plot(ref_log[10], color=ref_c, lw=2.2, label="float64 reference from the board's PCM")
        axs[0].plot(d[f"{b0}_logmel"][10], color=board_c, lw=1, ls="--", label="board log-Mel (float32)")
        axs[0].set_ylabel("ln(S + 1)")
        axs[0].set_title("Mel layer 3, microphone: one frame of room sound, board vs reference")
        axs[0].legend(loc="upper right", fontsize=8)
        axs[1].semilogy(np.maximum(err.max(axis=0), 1e-12), color=board_c, lw=1, label=f"board ({len(err)} frames)")
        axs[1].axhline(M.TOL_E3, color="#191919", lw=1, ls=":")
        axs[1].text(127, M.TOL_E3 * 1.3, "E3 limit 1e-4", ha="right", va="bottom", color="#666666", fontsize=8)
        axs[1].set_ylim(1e-10, 1e-3)
        axs[1].set_xlabel("Mel band")
        axs[1].set_ylabel("|ln error|")
        axs[1].set_title("largest |error| of ln(S + 1) per band over all frames", fontweight="normal")
        fig.tight_layout()
        fig.savefig(PL / "mel_layer3_mic.png", bbox_inches="tight", facecolor="white")
        plt.close(fig)
        out["mic"] = "plots/mel_layer3_mic.png"
    tim = V / "raw" / "mel_timing.npz"
    tj = load("mel_timing.json")
    if tim.exists() and tj:
        d = np.load(tim)
        clk = 400.0
        fig, ax = plt.subplots(figsize=(8, 2.8))
        budget = 32.0
        for row, label in enumerate(("T1", "T2")):
            mode = {r["label"]: r["mode"] for r in tj["results"]}[label]
            parts = [("STFT", d[f"{label}_stft_cycles"].max() / clk / 1000, board_c),
                     ("Mel + log", d[f"{label}_mel_cycles"].max() / clk / 1000, base_c),
                     ("send", d[f"{label}_send_cycles"].max() / clk / 1000, ref_c)]
            left = 0.0
            for name, w_, c in parts:
                ax.barh([row], [w_], left=left, color=c, edgecolor="white", height=0.5,
                        label=name if row == 0 else None)
                left += w_
            ax.text(left + 0.3, row, f"{left:.1f} ms ({100 * left / budget:.0f}%)", va="center", fontsize=8)
        ax.set_yticks([0, 1], ["T1: stream mode 4", "T2: stream mode 2"])
        ax.set_xlim(0, budget)
        ax.set_xlabel("worst case within one 32 ms hop (ms), 2048 frames per run")
        ax.set_title("Timing: STFT + Mel + log + send")
        ax.legend(loc="lower right", fontsize=8, ncol=3)
        ax.grid(axis="y", visible=False)
        fig.tight_layout()
        fig.savefig(PL / "mel_timing.png", bbox_inches="tight", facecolor="white")
        plt.close(fig)
        out["timing"] = "plots/mel_timing.png"
    return out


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
    figs = plots()
    for name, title, fig in (("mel_layer2_board.json", "Mel layer 2: known signals on the board", None),
                             ("mel_layer3_mic.json", "Mel layer 3: microphone on the board", "mic"),
                             ("mel_modes.json", "Mode switch (D1)", None),
                             ("mel_timing.json", "Timing: STFT + Mel + log (T1, T2)", "timing"),
                             ("mel_timing_production.json", "Timing cross-check on the default firmware", None)):
        w(f"### {title}\n")
        d = load(name)
        if not d:
            w("Pending.\n")
            continue
        w(d.get("markdown", ""))
        w("")
        if fig and fig in figs:
            w(f"![{title}]({figs[fig]})\n")
    return "\n".join(out)
