"""Layer 4 of the STFT validation: acoustic check with a real sound source (normal firmware).

Listens to the board's spectrum stream on COM3 and reports the strongest frequency.

  live                 print the peak frequency and level about 4 times a second (Ctrl+C to stop)
  tone F [--seconds S] record S seconds (default 5) of a steady tone at F Hz and compare
  sweep [--seconds S]  record a sweep (default 25 s); checks that the peak rises steadily
                       (Spearman rank correlation >= 0.95 over the sweep span, see sweep_stats)

Each tone/sweep result is added to firmware/validation/layer4_acoustic.json and the frames
are kept in firmware/validation/raw/layer4_*.npz.

Peak frequency: strongest bin above 80 Hz, refined by parabolic interpolation of the dB
values of the bin and its two neighbours (the stream has 0.5 dB steps). A tone counts as
present when its peak is at least 20 dB above the frame's median level.

    .venv\\Scripts\\python firmware\\tools\\peak_monitor.py live
    .venv\\Scripts\\python firmware\\tools\\peak_monitor.py tone 1000
    .venv\\Scripts\\python firmware\\tools\\peak_monitor.py sweep --seconds 25
"""
import argparse
import json
import pathlib
import sys
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board_link as B  # noqa: E402

OUT = HERE.parent / "validation"
RATE, N = 16000, 1024
BIN_HZ = RATE / N
MIN_BIN = 6                       # ignore below ~94 Hz (rumble, DC)
SNR_DB = 20.0


def to_db(codes):
    return codes.astype(np.float64) / 2 - 127.5


def peak(db):
    """(frequency Hz, level dBFS, snr dB) of the strongest bin above MIN_BIN."""
    k = int(np.argmax(db[MIN_BIN:-1])) + MIN_BIN
    a, b, c = db[k - 1], db[k], db[k + 1]
    den = a - 2 * b + c
    delta = 0.5 * (a - c) / den if den < 0 else 0.0
    return (k + delta) * BIN_HZ, float(b), float(b - np.median(db))


def is_spectrum(item):
    """A stream frame carrying the STFT magnitude: output mode 1 (since the Mel firmware) or the
    older uint8 dB format. Returns the uint8 dB codes the older firmware streamed, or None."""
    if item and item[0] == "pf" and item[2] == 1:
        return B.quantize_db(item[3])
    if item and item[0] == "sf":
        return item[2]
    return None


def frames(board, seconds):
    """Collect stream frames for `seconds`; returns (times, dB array, missing count)."""
    board.set_mode(1)                 # STFT magnitude; quantised here exactly as the old dB stream
    board.drain()
    board.send(b"S")
    got, times, last = [], [], None
    missing = 0
    t_end = time.time() + seconds
    while time.time() < t_end:
        item = board.get(0.1)
        codes = is_spectrum(item)
        if codes is not None:
            if last is not None and item[1] > last + 1:
                missing += item[1] - last - 1
            last = item[1]
            got.append(to_db(codes))
            times.append(time.time())
    board.send(b"X")
    board.set_mode(4)                 # back to the default (log-Mel)
    if not got:
        raise RuntimeError("no spectrum frames received")
    t = np.array(times)
    return t - t[0], np.array(got), missing


def save(entry, raw_name, db, t):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "raw").mkdir(exist_ok=True)
    path = OUT / "layer4_acoustic.json"
    data = json.loads(path.read_text()) if path.exists() else {"results": []}
    data["results"].append(entry)
    path.write_text(json.dumps(data, indent=1))
    np.savez_compressed(OUT / "raw" / f"{raw_name}.npz", db=db.astype(np.float32), t=t)
    print(f"saved to {path} and raw/{raw_name}.npz")


def cmd_live(board, args):
    board.set_mode(1)
    board.drain()
    board.send(b"S")
    print("listening; Ctrl+C to stop")
    last_print = 0.0
    try:
        while True:
            item = board.get(0.2)
            codes = is_spectrum(item)
            if codes is not None and time.time() - last_print > 0.25:
                f, lvl, snr = peak(to_db(codes))
                mark = "" if snr >= SNR_DB else "   (no clear tone)"
                print(f"frame {item[1]:6d}  peak {f:7.1f} Hz (bin {f / BIN_HZ:6.1f})  {lvl:6.1f} dBFS  "
                      f"{snr:5.1f} dB above median{mark}", flush=True)
                last_print = time.time()
    except KeyboardInterrupt:
        pass


def cmd_tone(board, args):
    print(f"recording {args.seconds:g} s: play a steady {args.freq:g} Hz tone now")
    t, db, missing = frames(board, args.seconds)
    peaks = np.array([peak(d) for d in db])
    tonal = peaks[:, 2] >= SNR_DB
    f = peaks[tonal, 0] if tonal.any() else peaks[:, 0]
    f_med = float(np.median(f))
    err = f_med - args.freq
    # Is the expected frequency present at all (e.g. if a harmonic is stronger)?
    kexp = int(round(args.freq / BIN_HZ))
    avg = db.mean(axis=0)
    present_snr = float(avg[kexp - 1:kexp + 2].max() - np.median(avg))
    entry = {"type": "tone", "expected_hz": args.freq, "measured_hz": f_med, "error_hz": err,
             "error_bins": err / BIN_HZ, "frames": int(len(db)), "tonal_frames": int(tonal.sum()),
             "level_dbfs": float(np.median(peaks[:, 1])), "snr_db": float(np.median(peaks[:, 2])),
             "expected_bin_snr_db": present_snr, "frequency_spread_hz": float(np.percentile(f, 95) - np.percentile(f, 5)),
             "missing_frames": missing, "date": time.strftime("%Y-%m-%d %H:%M:%S"), "note": args.note,
             "pass": bool(abs(err) <= BIN_HZ and tonal.mean() >= 0.8)}
    print(f"expected {args.freq:g} Hz, measured {f_med:.1f} Hz (error {err:+.1f} Hz = {err / BIN_HZ:+.2f} bins), "
          f"level {entry['level_dbfs']:.1f} dBFS, {entry['snr_db']:.1f} dB above median, "
          f"{tonal.sum()}/{len(db)} frames tonal -> {'PASS' if entry['pass'] else 'FAIL'}")
    if not entry["pass"]:
        print(f"  energy near {args.freq:g} Hz: {present_snr:.1f} dB above median (a harmonic may be stronger)")
    save(entry, f"layer4_tone_{int(args.freq)}", db, t)


def spearman(t, f):
    """Spearman rank correlation of peak frequency with time: +1 for a rising sweep."""
    if len(f) < 10:
        return float("nan")
    rt = np.argsort(np.argsort(t)); rf = np.argsort(np.argsort(f))
    return float(np.corrcoef(rt, rf)[0, 1])


def sweep_stats(t, db):
    """Sweep metrics. The recording window rarely matches the sweep exactly, so the sweep span is
    taken as the tonal frames from the lowest peak up to the highest peak (a rising sweep ends at its
    highest frequency); frames before or after it are room sound, not the sweep. Rank correlation
    is reported both over the span (pass criterion) and over the whole window."""
    peaks = np.array([peak(d) for d in db])
    tonal = peaks[:, 2] >= SNR_DB
    tt, ff = t[tonal], peaks[tonal, 0]
    s = {"frames": int(len(db)), "tonal_frames": int(tonal.sum()), "spearman_rho_window": spearman(tt, ff)}
    if len(ff) < 10:
        return {**s, "spearman_rho": float("nan"), "span_frames": 0, "pass": False}
    end = int(np.argmax(ff))
    start = int(np.argmin(ff[:end + 1]))
    st, sf_ = tt[start:end + 1], ff[start:end + 1]
    rho = spearman(st, sf_)
    slope, icept = np.polyfit(st, sf_, 1) if len(sf_) >= 2 else (float("nan"), float("nan"))
    res = sf_ - (slope * st + icept)
    s.update({"spearman_rho": rho, "span_frames": int(len(sf_)), "span_start_s": float(st[0]),
              "span_end_s": float(st[-1]), "frames_before_span": int(start), "frames_after_span": int(len(ff) - 1 - end),
              "lowest_tracked_hz": float(sf_[0]), "highest_tracked_hz": float(sf_[-1]),
              "linear_fit_hz_per_s": float(slope), "linear_fit_residual_rms_hz": float(res.std()),
              "linear_fit_residual_max_hz": float(np.abs(res).max()), "pass": bool(rho >= 0.95)})
    return s


def cmd_sweep(board, args):
    print(f"recording {args.seconds:g} s: start the {args.fmin:g} -> {args.fmax:g} Hz sweep now")
    t, db, missing = frames(board, args.seconds)
    s = sweep_stats(t, db)
    entry = {"type": "sweep", "fmin_hz": args.fmin, "fmax_hz": args.fmax, **s, "missing_frames": missing,
             "date": time.strftime("%Y-%m-%d %H:%M:%S"), "note": args.note}
    if s["span_frames"]:
        print(f"tonal frames {s['tonal_frames']}/{s['frames']}, sweep span {s['span_frames']} frames "
              f"({s['span_start_s']:.1f}..{s['span_end_s']:.1f} s), tracked {s['lowest_tracked_hz']:.0f} .. "
              f"{s['highest_tracked_hz']:.0f} Hz, rank correlation {s['spearman_rho']:.4f} "
              f"(whole window {s['spearman_rho_window']:.3f}), linear fit residual rms "
              f"{s['linear_fit_residual_rms_hz']:.1f} Hz -> {'PASS' if s['pass'] else 'FAIL'}")
    else:
        print("too few tonal frames; was the sweep audible? -> FAIL")
    save(entry, "layer4_sweep", db, t)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("live")
    p = sub.add_parser("tone")
    p.add_argument("freq", type=float)
    p.add_argument("--seconds", type=float, default=5)
    p = sub.add_parser("sweep")
    p.add_argument("--seconds", type=float, default=25)
    p.add_argument("--fmin", type=float, default=100)
    p.add_argument("--fmax", type=float, default=7900)
    for p in sub.choices.values():
        p.add_argument("--port")
        p.add_argument("--baud", type=int, default=B.DEFAULT_BAUD)
        p.add_argument("--note", default="", help="free text stored with the result (e.g. phone model, distance)")
    args = ap.parse_args()
    board = B.Board(args.port, args.baud, echo=False)
    try:
        board.ensure_demo()
        {"live": cmd_live, "tone": cmd_tone, "sweep": cmd_sweep}[args.cmd](board, args)
    finally:
        board.close()


if __name__ == "__main__":
    main()
