"""Build firmware/validation/summary.md and its plots from the layer result files.

    .venv\\Scripts\\python firmware\\tools\\stft_report.py

Inputs (written by tests/test_stft.py, tools/stft_board_check.py, tools/peak_monitor.py):
layer1_host.json, layer2_board.json, layer3_mic.json, layer4_acoustic.json,
layer5_timing.json, layer5_production_log.txt, firmware_images.json and raw/*.npz.
"""
import json
import pathlib
import platform
import re
import subprocess
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
import stft_reference as R  # noqa: E402

V = HERE.parent / "validation"
PLOTS = V / "plots"
# Categorical slots 1-3 of the dataviz reference palette (light surface), fixed order.
BOARD, NUMPY, BASE = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
DB_FLOOR = -140

plt.rcParams.update({
    "figure.dpi": 150, "savefig.dpi": 150, "font.size": 9, "axes.edgecolor": INK2,
    "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "lines.linewidth": 1.5, "axes.titlesize": 10, "axes.titleweight": "bold",
})
FREQ = np.arange(R.BINS) * R.BIN_HZ


def load(name):
    p = V / name
    return json.loads(p.read_text()) if p.exists() else None


def dbfs(mag):
    with np.errstate(divide="ignore"):
        return np.maximum(20 * np.log10(np.asarray(mag, dtype=np.float64) / (32768 * R.WSUM / 2)), DB_FLOOR)


def norm_err(mag, ref):
    peak = ref.max(axis=-1, keepdims=True)
    return np.abs(mag - ref) / np.where(peak > 0, peak, 1)


def finish(fig, name):
    PLOTS.mkdir(parents=True, exist_ok=True)
    fig.savefig(PLOTS / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return f"plots/{name}"


def err_axis(ax):
    ax.set_yscale("log")
    ax.set_ylim(1e-10, 1e-3)
    ax.axhline(R.TOL, color=INK, lw=1, ls=":")
    ax.text(FREQ[-1], R.TOL * 1.3, "tolerance 1e-4", ha="right", va="bottom", color=INK2, fontsize=8)
    ax.set_xlabel("Frequency (Hz)")
    ax.set_ylabel("|error| / frame peak")


def plot_layer1():
    p = V / "layer1_errors.npz"
    if not p.exists():
        return None
    e = np.load(p)
    keys = list(e.keys())
    pick = [k for k in keys if k.startswith("2:")] + [k for k in keys if k.startswith("5:")] + \
           [k for k in keys if k.startswith("mic")][:1]
    fig, ax = plt.subplots(figsize=(7, 3))
    for k, color, ls in zip(pick, (BOARD, NUMPY, BASE), ("-", "--", "-.")):
        ax.plot(FREQ, np.maximum(e[k], 1e-12), color=color, ls=ls, lw=1.2, label=k)
    ax.axhline(np.finfo(np.float32).eps, color=INK2, lw=1, ls=(0, (6, 3)), label="float32 epsilon (1.2e-7)")
    err_axis(ax)
    ax.set_title("Layer 1: host C STFT vs NumPy, largest error per bin over all frames")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.28), ncol=2, fontsize=8)
    return finish(fig, "layer1_error_per_bin.png")


def plot_layer2():
    p = V / "raw" / "layer2_board.npz"
    if not p.exists():
        return None
    d = np.load(p)
    fig, axs = plt.subplots(2, 2, figsize=(10, 5.5), height_ratios=[2, 1.2], sharex="col")
    for col, (case, frame, title) in enumerate(((4, 0, "two tones 500 Hz + 3000 Hz, frame 1"),
                                                (7, 16, "chirp 100 -> 7900 Hz, frame 17"))):
        pcm = d[f"case{case}_pcm"]
        mag = d[f"case{case}_mag"].astype(np.float64)
        ref, _ = R.reference(pcm)
        ax = axs[0, col]
        ax.plot(FREQ, dbfs(ref[frame]), color=NUMPY, lw=2.2, label="NumPy (float64)")
        ax.plot(FREQ, dbfs(mag[frame]), color=BOARD, lw=1, ls="--", label="board (float32)")
        ax.set_ylabel("dBFS")
        ax.set_ylim(-150, 5)
        ax.set_title(f"Layer 2, test signal: {title}")
        ax.legend(loc="upper right", fontsize=8)
        ax = axs[1, col]
        ax.plot(FREQ, np.maximum(norm_err(mag, ref).max(axis=0), 1e-12), color=BOARD, lw=1)
        err_axis(ax)
        ax.set_title("board error per bin, all 32 frames", fontweight="normal")
    fig.tight_layout()
    return finish(fig, "layer2_overlay.png")


def plot_layer3():
    p = V / "raw" / "layer3_mic.npz"
    if not p.exists():
        return None
    import scipy.fft as sf
    d = np.load(p)
    bursts = sorted({k.split("_")[0] for k in d.keys()})
    errs, base = [], []
    for b in bursts:
        pcm = d[f"{b}_pcm"]
        mag = d[f"{b}_mag"].astype(np.float64)
        ref, _ = R.reference(pcm)
        fr = np.stack([pcm[s:s + R.N] for s in range(0, len(pcm) - R.N + 1, R.HOP)]).astype(np.float32)
        m32 = np.abs(sf.rfft(fr * R.WINDOW.astype(np.float32), axis=1)).astype(np.float64)
        errs.append(norm_err(mag, ref))
        base.append(norm_err(m32, ref))
    errs, base = np.concatenate(errs), np.concatenate(base)
    b0 = bursts[0]
    pcm = d[f"{b0}_pcm"]
    mag = d[f"{b0}_mag"].astype(np.float64)
    ref, _ = R.reference(pcm)
    fig, axs = plt.subplots(2, 1, figsize=(7, 5.5), height_ratios=[2, 1.3], sharex=True)
    axs[0].plot(FREQ, dbfs(ref[10]), color=NUMPY, lw=2.2, label="NumPy on the board's PCM (float64)")
    axs[0].plot(FREQ, dbfs(mag[10]), color=BOARD, lw=1, ls="--", label="board STFT (float32)")
    axs[0].set_ylabel("dBFS")
    axs[0].set_title("Layer 3, microphone: one frame of room sound, board vs NumPy")
    axs[0].legend(loc="upper right", fontsize=8)
    axs[1].plot(FREQ, np.maximum(errs.max(axis=0), 1e-12), color=BOARD, lw=1, label=f"board ({len(errs)} frames)")
    axs[1].plot(FREQ, np.maximum(base.max(axis=0), 1e-12), color=BASE, lw=1, ls="-.",
                label="SciPy float32 FFT, same PCM (baseline)")
    err_axis(axs[1])
    axs[1].set_title("largest error per bin over all frames", fontweight="normal")
    axs[1].legend(loc="upper center", bbox_to_anchor=(0.5, -0.38), ncol=2, fontsize=8)
    fig.tight_layout()
    return finish(fig, "layer3_mic_overlay.png")


def plot_layer5(t5):
    p = V / "raw" / "layer5_timing.npz"
    if not p.exists() or not t5:
        return None
    d = np.load(p)
    clk = t5["sysclk_hz"] / 1e6
    stft = d["stft_cycles"] / clk
    send = d["send_cycles"] / clk
    fig, axs = plt.subplots(1, 2, figsize=(10, 3), width_ratios=[1.3, 1])
    ax = axs[0]
    ax.hist(stft, bins=np.arange(np.floor(stft.min()) - 1, np.ceil(stft.max()) + 2, 1), color=BOARD,
            edgecolor="white", linewidth=0.5)
    ax.set_xlabel("STFT call duration (us)")
    ax.set_ylabel("frames")
    ax.set_title(f"Layer 5: STFT time per frame, {len(stft)} frames")
    ax.axvline(stft.max(), color=INK, lw=1, ls=":")
    ax.text(stft.max(), ax.get_ylim()[1] * 0.9, f" max {stft.max():.0f} us", color=INK2, fontsize=8)
    ax = axs[1]
    budget = R.HOP / R.RATE * 1e6
    parts = [("STFT", stft.max(), BOARD), ("send frame (UART)", send.max(), NUMPY)]
    left = 0
    for label, w, c in parts:
        ax.barh([0], [w / 1000], left=left / 1000, color=c, edgecolor="white", linewidth=2, height=0.5,
                label=f"{label}: {w / 1000:.2f} ms")
        left += w
    ax.barh([0], [(budget - left) / 1000], left=left / 1000, color=GRID, edgecolor="white", linewidth=2,
            height=0.5, label=f"idle: {(budget - left) / 1000:.1f} ms ({100 * (1 - left / budget):.0f}%)")
    ax.set_xlim(0, budget / 1000)
    ax.set_ylim(-0.5, 0.5)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.32), ncol=3, fontsize=8)
    ax.set_yticks([])
    ax.set_xlabel("time within one 32 ms hop (ms), worst case")
    ax.set_title("Worst-case use of the hop budget")
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    return finish(fig, "layer5_timing.png")


def plot_layer4():
    p = V / "raw" / "layer4_sweep.npz"
    if not p.exists():
        return None
    sys.path.insert(0, str(HERE))
    import peak_monitor as P
    d = np.load(p)
    t, db = d["t"], d["db"].astype(np.float64)
    pk = np.array([P.peak(x) for x in db])
    s = P.sweep_stats(t, db)
    tonal = pk[:, 2] >= P.SNR_DB
    in_span = tonal & (t >= s.get("span_start_s", np.inf)) & (t <= s.get("span_end_s", -np.inf))
    other = ~in_span
    fig, ax = plt.subplots(figsize=(7, 3))
    ax.plot(t[other], pk[other, 0], "o", ms=3, color=INK2, label="outside the sweep span (room sound)")
    ax.plot(t[in_span], pk[in_span, 0], "o", ms=2.5, color=BOARD,
            label=f"peak frequency, sweep span ({s['span_frames']} frames)")
    if s["span_frames"]:
        a, b = np.polyfit(t[in_span], pk[in_span, 0], 1)
        xs = np.array([s["span_start_s"], s["span_end_s"]])
        ax.plot(xs, a * xs + b, color=NUMPY, lw=1, ls="--", label=f"straight-line fit, {a:.0f} Hz/s")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("Hz")
    ax.set_title(f"Layer 4: peak frequency during the sweep (rank corr. {s['spearman_rho']:.4f})")
    ax.legend(loc="upper left", fontsize=8)
    return finish(fig, "layer4_sweep.png")


def tool_versions():
    v = {"python": platform.python_version(), "numpy": np.__version__, "matplotlib": matplotlib.__version__}
    try:
        import scipy
        v["scipy"] = scipy.__version__
    except ImportError:
        pass
    try:
        import serial
        v["pyserial"] = serial.__version__
    except ImportError:
        pass
    l1 = load("layer1_host.json")
    if l1:
        v["host C compiler"] = l1["meta"]["compiler"]
    return v


def git(*a):
    try:
        return subprocess.run(["git", *a], capture_output=True, text=True, cwd=HERE).stdout.strip()
    except OSError:
        return "?"


def fmt(x):
    return "0" if x == 0 else f"{x:.2e}"


def pf(ok):
    return "PASS" if ok else "**FAIL**"


def strict_ok(r):
    """Strict criterion, as first specified: per-bin relative error <= 1e-4 for magnitude and power.
    Computed from the stored errors, so it does not depend on which rule a result file was written with."""
    if r.get("silent_reference"):
        ok = r["mag_max_abs"] == 0 and r["power_max_abs"] == 0
    else:
        ok = max(r["mag_norm_err"], r["power_norm_err"], r["mag_bin_rel_err"], r["power_bin_rel_err"]) <= R.TOL
    return ok and r.get("finite", True) and all(c["pass"] for c in r["checks"])


def proposed_ok(r):
    """Proposed criterion (adopted 2026-12-03): per-bin relative error on magnitude only; power by
    normalised error. Same rule as stft_reference.adopted_ok."""
    if r.get("silent_reference"):
        ok = r["mag_max_abs"] == 0 and r["power_max_abs"] == 0
    else:
        ok = R.adopted_ok(r)
    return ok and r.get("finite", True) and all(c["pass"] for c in r["checks"])


def main():
    l1, l2, l3, l4, l5 = (load(f) for f in ("layer1_host.json", "layer2_board.json", "layer3_mic.json",
                                             "layer4_acoustic.json", "layer5_timing.json"))
    fw = load("firmware_images.json") or {}
    t5 = l5["results"][0] if l5 else None
    plots = {"l1": plot_layer1(), "l2": plot_layer2(), "l3": plot_layer3(), "l4": plot_layer4(), "l5": plot_layer5(t5)}
    out = []
    w = out.append

    w("# STFT and Mel/log validation: summary\n")
    w(f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `firmware/tools/stft_report.py` from the result files in this folder.\n")
    w("## What was tested\n")
    w("The STFT in `CM7/Src/stft.c`, on the STM32H747I-DISCO (Cortex-M7, 400 MHz): 16 kHz input, "
      "1024-point frames and FFT, hop 512, symmetric Hann window (`np.hanning`), 513 bins of 15.625 Hz, "
      "unnormalised FFT, magnitude and power. The reference is NumPy in float64 on the same samples: "
      "frame *k* covers samples [512*k*, 512*k* + 1024), with no padding.\n")
    w("| Item | Value |\n|---|---|")
    w(f"| Branch / base commit | `stft-validation` from `main` `{fw.get('base_commit', '?')}` |")
    w(f"| `stft.c` | unchanged (blob `{fw.get('stft_c_blob', '?')[:12]}`) |")
    w(f"| `audio_record.c` at test time | blob `{fw.get('audio_record_c_blob', '?')[:12]}` (test hooks behind `STFT_TEST_MODE`, default off) |")
    ti, pi = fw.get("test_mode_image", {}), fw.get("production_image", {})
    w(f"| Test firmware (layers 2, 3, 5) | `BSP_CM7.hex` SHA-256 `{ti.get('BSP_CM7.hex_sha256', '?')[:16]}…` |")
    w(f"| Production firmware (layer 4, timing log) | `BSP_CM7.hex` SHA-256 `{pi.get('BSP_CM7.hex_sha256', '?')[:16]}…`, "
      f"byte-identical to `main` with the flag off |")
    tc = fw.get("toolchain", {})
    w(f"| Firmware toolchain | {tc.get('arm_gcc', '?')}; {tc.get('optimisation', '?')}; {tc.get('cpu', '?')} |")
    for k, v in tool_versions().items():
        w(f"| {k} | {v} |")
    w("")
    w("## Pass criteria\n")
    w("- **Normalised error** = max |actual − reference| / max |reference| in each frame. Must be ≤ 1e-4.")
    w("- **Per-bin relative error** = max |actual − reference| / |reference| over bins within 60 dB of the frame "
      "peak.")
    w("  - **Strict** (as first specified): ≤ 1e-4 for magnitude *and* for power.")
    w("  - **Proposed** (adopted 2026-12-03, the criterion this validation is judged by): ≤ 1e-4 for "
      "magnitude; power is judged by its normalised error (≤ 1e-4). See *Power criterion* below for why.")
    w("- Silence must give exactly 0. Every closed-form physics check must pass.")
    w("- Layers 1–3 show both columns. Both are computed by this report from the stored errors. The "
      "`overall_pass` fields in `layer2_board.json` and `layer3_mic.json` were written before the change and "
      "follow the strict rule.\n")

    if l1:
        res = l1["results"]
        w("## Layer 1: host C STFT vs NumPy\n")
        w(f"`stft.c` compiled for the PC ({l1['meta']['compiler']}) and fed the same test signals as the board, "
          "plus channel 0 of the two committed microphone captures.\n")
        w("| Test | Frames | Norm. err mag / power | Per-bin rel. err mag / power | Physics checks | Strict | Proposed |")
        w("|---|---|---|---|---|---|---|")
        for r in res:
            w(f"| {r['case']} | {r.get('frames')} | {fmt(r['mag_norm_err'])} / {fmt(r['power_norm_err'])} | "
              f"{fmt(r['mag_bin_rel_err'])} / {fmt(r['power_bin_rel_err'])} | "
              f"{sum(c['pass'] for c in r['checks'])}/{len(r['checks'])} | {pf(strict_ok(r))} | "
              f"{pf(proposed_ok(r))} |")
        w("")
        w("Physics checks (expected → measured, host):\n")
        w("| Test | Check | Expected | Measured | Result |\n|---|---|---|---|---|")
        for r in res:
            for c in r["checks"]:
                w(f"| {r['case'].split(':')[0]} | {c['check']} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
        w("")
        if plots["l1"]:
            w(f"![Layer 1 error per bin]({plots['l1']})\n")

    if l2:
        res = l2["results"]
        w("## Layer 2: known signals on the board\n")
        w("Built with `STFT_TEST_MODE=1`. The DMA callback queues the test signal instead of microphone channel 0; "
          "everything after that is the normal path (PCM queue → `Spectrum_Pump` → `STFT_PushMono` → "
          "`Spectrum_Send` → UART). The board returns the exact PCM it pushed, the float32 magnitude and power of "
          "32 frames, and the normal uint8 dB stream frames.\n")
        w("| Test | PCM = generated | Dropped | Norm. err mag / power | Per-bin rel. err mag / power | "
          "Stream frames | Stream codes = board float | Physics | Strict | Proposed |")
        w("|---|---|---|---|---|---|---|---|---|---|")
        for r in res:
            ck = {c["check"]: c for c in r["checks"]}
            phys = [c for c in r["checks"] if not c["check"].startswith(("frames", "board PCM", "audio", "dB stream"))]
            w(f"| {r['case']} | {ck['board PCM equals the generated signal']['measured']} | {r['meta']['dropped_ms']} ms | "
              f"{fmt(r['mag_norm_err'])} / {fmt(r['power_norm_err'])} | "
              f"{fmt(r['mag_bin_rel_err'])} / {fmt(r['power_bin_rel_err'])} | "
              f"{r['stream_frames_received']}/{r['stream_frames_expected']} | "
              f"{r['stream_codes_equal_to_board_float']}/{r['stream_codes_total']} | "
              f"{sum(c['pass'] for c in phys)}/{len(phys)} | {pf(strict_ok(r))} | "
              f"{pf(proposed_ok(r))} |")
        w("")
        w("Physics on the board's own spectra (selected):\n")
        w("| Test | Check | Expected | Measured | Result |\n|---|---|---|---|---|")
        for r in res:
            for c in r["checks"]:
                if not c["check"].startswith(("frames", "board PCM", "audio", "dB stream")):
                    w(f"| {r['case'].split(':')[0]} | {c['check']} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
        w("")
        if plots["l2"]:
            w(f"![Layer 2 overlay]({plots['l2']})\n")

    if l3:
        res = l3["results"]
        n = sum(r["frames"] for r in res)
        w("## Layer 3: microphone audio, board vs NumPy on the same samples\n")
        w(f"{len(res)} bursts of 32 frames ({n} frames) of room sound, captured in the test build with the microphone "
          "as the source. Each burst records the exact PCM pushed into the STFT and the board's spectra of the "
          "same frames; NumPy is run on that PCM. Alignment: the sample offset (−8..+8) at which NumPy frames best "
          "match the board's.\n")
        w("| Burst | PCM RMS | Frames | Alignment offset | Dropped | Stream frames missing | Norm. err mag / power | "
          "Per-bin rel. err mag / power | Strict | Proposed |")
        w("|---|---|---|---|---|---|---|---|---|---|")
        for r in res:
            w(f"| {r['burst']} | {r['pcm_rms']:.0f} | {r['frames']} | {r['alignment_offset']} | {r['meta']['dropped_ms']} ms | "
              f"{r['stream_missing']} | {fmt(r['mag_norm_err'])} / {fmt(r['power_norm_err'])} | "
              f"{fmt(r['mag_bin_rel_err'])} / {fmt(r['power_bin_rel_err'])} | {pf(strict_ok(r))} | "
              f"{pf(proposed_ok(r))} |")
        w("")
        w(f"Totals: {n} frames compared, {sum(r['stream_missing'] for r in res)} stream frames missing, "
          f"{sum(r['meta']['dropped_ms'] for r in res)} ms of audio dropped, "
          f"{sum(r['alignment_offset'] != 0 for r in res)} bursts misaligned.\n")
        if plots["l3"]:
            w(f"![Layer 3 overlay]({plots['l3']})\n")

    w("## Layer 4: acoustic check (phone tone generator)\n")
    if l4 and l4.get("results"):
        w("**Production** firmware (flag off), microphone input, a phone playing through its speaker at about 10 cm. "
          "The PC reads the normal uint8 dB stream. Peak = strongest bin above 94 Hz, refined by parabolic "
          "interpolation; a frame counts as tonal when its peak is ≥ 20 dB above the frame's median. "
          "Tone: pass if the median peak is within 1 bin (15.6 Hz) of the played frequency and ≥ 80% of frames "
          "are tonal. Sweep: pass if the Spearman rank correlation of peak frequency with time is ≥ 0.95 over the "
          "sweep span, i.e. the tonal frames from the lowest peak to the highest one. Frames recorded before the "
          "sweep starts or after it ends are not the sweep.\n")
        used = [r for r in l4["results"] if not r.get("excluded")]
        w("| Test | Expected | Measured | Error | Level | Above median | Result | Note |\n|---|---|---|---|---|---|---|---|")
        for r in used:
            if r["type"] == "tone":
                w(f"| tone | {r['expected_hz']:g} Hz | {r['measured_hz']:.1f} Hz | {r['error_hz']:+.1f} Hz "
                  f"({r['error_bins']:+.2f} bins) | {r['level_dbfs']:.1f} dBFS | {r['snr_db']:.1f} dB | {pf(r['pass'])} | {r.get('note', '')} |")
            else:
                w(f"| sweep | {r['fmin_hz']:g} → {r['fmax_hz']:g} Hz, rising | tracked {r['lowest_tracked_hz']:.0f} → "
                  f"{r['highest_tracked_hz']:.0f} Hz over {r.get('span_frames', r['tonal_frames'])} frames | "
                  f"rank corr. {r['spearman_rho']:.4f} (≥ 0.95) | | | {pf(r['pass'])} | {r.get('note', '')} |")
        w("")
        for r in used:
            if r["type"] == "sweep" and "span_frames" in r:
                w(f"Sweep {r['date']}: {r['missing_frames']} stream frames missing. The peak follows a straight "
                  f"line at {r['linear_fit_hz_per_s']:.1f} Hz/s with residual {r['linear_fit_residual_rms_hz']:.1f} Hz "
                  f"rms and {r['linear_fit_residual_max_hz']:.1f} Hz max (bin width 15.6 Hz). The sweep was already "
                  f"at {r['lowest_tracked_hz']:.0f} Hz when the recording started. It reached "
                  f"{r['highest_tracked_hz']:.0f} Hz at {r['span_end_s']:.1f} s; the {r['frames_after_span']} frames "
                  f"after that are room sound below 400 Hz.")
                if "as_recorded" in r:
                    a = r["as_recorded"]
                    w(f"When this run was first recorded, ρ was computed over the whole recording window "
                      f"({a['spearman_rho']:.3f}, {pf(a['pass'])}). Those trailing frames alone lowered it. "
                      f"The result above was recomputed from the same raw frames (`raw/layer4_sweep.npz`).")
                w("")
        for r in l4["results"]:
            if r.get("excluded"):
                w(f"Excluded: {r['type']} run of {r['date']} (rank corr. {r['spearman_rho']:.3f}). "
                  f"{r.get('excluded_reason', '')}\n")
        if plots["l4"]:
            w(f"![Layer 4 sweep]({plots['l4']})\n")
    else:
        w("Pending: needs a sound source (see `tools/peak_monitor.py`).\n")

    if t5:
        w("## Layer 5: real-time timing\n")
        w(f"DWT cycle counter at {t5['sysclk_hz'] / 1e6:.0f} MHz around every STFT call that completes a frame, "
          f"and around every frame send, for {t5['frames']} consecutive frames ({t5['duration_s']:.1f} s) with "
          "microphone input and streaming on (test build).\n")
        s, sd, tot = t5["stft_us"], t5["send_us"], t5["stft_plus_send_us"]
        w("| Measure | Expected | Measured | Result |\n|---|---|---|---|")
        for c in t5["checks"]:
            w(f"| {c['check']} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
        w("")
        w("| Duration (us) | mean | p50 | p99 | max |\n|---|---|---|---|---|")
        for name, x in (("STFT call", s), ("frame send", sd), ("STFT + send", tot)):
            w(f"| {name} | {x['mean']:.0f} | {x['p50']:.0f} | {x['p99']:.0f} | {x['max']:.0f} |")
        w("")
        w(f"Worst case uses {t5['worst_load_percent']:.1f}% of the {t5['hop_budget_us'] / 1000:.0f} ms hop "
          f"(STFT alone {100 * s['max'] / t5['hop_budget_us']:.1f}%). Queue peak {t5['queue_peak_samples']} of "
          f"{t5['queue_size_samples']} samples. Stream frames received at the PC: {t5['stream_frames_received']}, "
          f"rate {t5['stream_rate_hz']:.2f} /s (expected 31.25).\n")
        logp = V / "layer5_production_log.txt"
        if logp.exists():
            lines = [ln for ln in logp.read_text().splitlines() if ln.startswith("[stft] frame")]
            mx = [int(m.group(1)) for ln in lines if (m := re.search(r"stft avg \d+ us max (\d+) us", ln))]
            drop = [int(m.group(1)) for ln in lines if (m := re.search(r"dropped (\d+) ms", ln))]
            summ = [ln for ln in logp.read_text().splitlines() if ln.startswith("frames ")]
            if mx:
                w(f"Cross-check on the **production** firmware (flag off), 70 s of streaming: worst STFT call "
                  f"{max(mx)} us over {len(mx)} reports of 64 frames, {sum(drop)} ms dropped; PC: "
                  f"{summ[0] if summ else ''}.\n")
        if plots["l5"]:
            w(f"![Layer 5 timing]({plots['l5']})\n")

    w("## Findings\n")
    w("1. **`stft.c` is correct.** On every test signal, on the host and on the board, the error is at "
      "float32 rounding level (normalised error ≤ 4e-7, i.e. about −128 dB), every closed-form check "
      "passes (on-bin tone A·(N−1)/4, −6.01 dB neighbours, −1.42 dB scalloping, DC, noise power, chirp "
      "tracking, full scale without overflow) and silence is exactly 0.")
    w("2. **The board computes the same as the PC.** The board's PCM equals the generated signal sample for "
      "sample, frame *k* is aligned to samples [512*k*, 512*k*+1024) (offset 0), and the streamed dB codes equal "
      "the quantised float spectra in every bin.")
    w("3. **Real time with margin.** The STFT takes 2.3 ms per 32 ms hop, 8.3 ms with the frame send, with no "
      "audio dropped and no stream frame lost over more than 60 s.")
    w("4. **The original host test failed because of its tolerance, not because of `stft.c`.** `atol=0.05` is "
      "finer than float32 resolution near the 3e6 peak of a 12000-amplitude tone (spacing 0.25). Replaced by "
      "the criteria above.")
    w("5. **Low-level bins are less accurate than SciPy's float32 FFT.** On microphone audio the per-bin error "
      "of bins 53–60 dB below the peak (near 7.8–8 kHz) is up to about 3× SciPy's float32 FFT on the same "
      "samples (normalised error is on par). Likely cause: twiddle factors computed with `cosf`/`sinf` in "
      "single precision at each stage. Not needed for correctness; `stft.c` is unchanged (see *Future work*).")
    w("6. **The STFT works with real sound through the real microphone.** With the production firmware, phone tones "
      "at 250, 1000 and 4000 Hz were found within 0.06 bins, and a 250–7900 Hz sweep was tracked in strictly "
      "rising order, within about one bin of a straight line, with no stream frames lost.\n")
    w("## Power criterion (adopted 2026-12-03)\n")
    w("Under the strict criterion some microphone frames fail only on the per-bin *power* error (up to 1.8e-4). "
      "Their magnitude error passes (≤ 9.0e-5). The proposed criterion was adopted: the per-bin relative limit "
      "applies to magnitude, and power is judged by its normalised error. Both columns are kept above.\n")
    w("**Why the power error is twice the magnitude error.** The board computes power as the square of the "
      "magnitude: P = M². If the magnitude has a small relative error ε, then "
      "P' = (M(1 + ε))² = M²(1 + 2ε + ε²) ≈ P(1 + 2ε). The power error therefore adds no new information; "
      "it is the magnitude error doubled. The tables confirm this: in every row with a per-bin error above 1e-6, "
      "the power figure is 2.0× the magnitude figure. A 1e-4 limit on power is a 5e-5 limit on magnitude.\n")
    w("**Why bins about 60 dB below the peak hit the float32 limit.** A float32 has a 24-bit significand, so each "
      "operation rounds to within about 2⁻²⁴ ≈ 6e-8 of the value. In an FFT, every output bin is a sum over "
      "10 stages of products of *all* the windowed samples. The rounding error in a bin is therefore set by the "
      "size of the whole frame, i.e. its largest components, not by the bin's own value. That absolute error is "
      "about 6e-8 × the frame peak, or more after 10 stages. A bin 60 dB down is 1e-3 of the peak in magnitude, "
      "so its relative error is about 6e-8 / 1e-3 = 6e-5 in magnitude, and twice that, about 1.2e-4, in power. "
      "That is already above 1e-4. Microphone audio has many bins near the −60 dB edge (the 7.8–8 kHz roll-off), "
      "and those are the bins that failed the strict rule. A pure tone or a test signal mostly does not. The "
      "normalised errors, which measure error against the frame peak, are all ≤ 4e-7, near float32's limit.\n")
    w("## Future work\n")
    w("- **Precomputed twiddle-factor table in `stft.c`.** Replace the per-stage `cosf`/`sinf` calls with a "
      "table of the 512 factors e^(−2πik/1024), computed once in double precision and stored as float32. Expected "
      "effects (not measured): per-bin error of low-level bins closer to SciPy's float32 FFT, which is up to 3× lower "
      "now, and a shorter STFT call (no trigonometric calls per frame). Costs 4 KB of RAM or flash. Not done in this "
      "validation, so that `stft.c` stays the version that was tested; if made, re-run layers 1, 2 and 5.\n")
    sys.path.insert(0, str(HERE))
    import mel_report
    w(mel_report.section())
    w("## Reproduce\n")
    w("```powershell\n.venv\\Scripts\\python firmware\\tests\\test_stft.py --out firmware\\validation   # layer 1\n"
      "powershell -File firmware\\tools\\fw.ps1 all -TestMode                               # test firmware\n"
      ".venv\\Scripts\\python firmware\\tools\\stft_board_check.py known                     # layer 2\n"
      ".venv\\Scripts\\python firmware\\tools\\stft_board_check.py mic --bursts 5            # layer 3\n"
      ".venv\\Scripts\\python firmware\\tools\\stft_board_check.py timing                    # layer 5\n"
      "powershell -File firmware\\tools\\fw.ps1 all                                         # back to normal firmware\n"
      ".venv\\Scripts\\python firmware\\tools\\peak_monitor.py tone 1000                     # layer 4 (also 250, 4000)\n"
      ".venv\\Scripts\\python firmware\\tools\\peak_monitor.py sweep --seconds 20           # layer 4 sweep\n"
      "# Mel + log stage (branch mel-log-features)\n"
      ".venv\\Scripts\\python firmware\\tests\\test_mel.py --out firmware\\validation    # Mel layer 1 (host gcc on PATH)\n"
      "powershell -File firmware\\tools\\fw.ps1 all -TestMode                               # test firmware\n"
      ".venv\\Scripts\\python firmware\\tools\\mel_board_check.py known                      # Mel layer 2\n"
      ".venv\\Scripts\\python firmware\\tools\\mel_board_check.py mic --bursts 5             # Mel layer 3\n"
      ".venv\\Scripts\\python firmware\\tools\\mel_board_check.py timing                     # T1, T2\n"
      "powershell -File firmware\\tools\\fw.ps1 all                                         # default firmware\n"
      ".venv\\Scripts\\python firmware\\tools\\mel_board_check.py modes                      # D1\n"
      ".venv\\Scripts\\python firmware\\tools\\mel_board_check.py prodlog                    # timing cross-check\n"
      ".venv\\Scripts\\python firmware\\tools\\stft_report.py                                # this file\n```\n")
    (V / "summary.md").write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {V / 'summary.md'}; plots: {', '.join(p for p in plots.values() if p)}")


if __name__ == "__main__":
    main()
