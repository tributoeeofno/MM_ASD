"""Save the board's stream in any output mode to files: NPY + CSV + metadata JSON.

    .venv\\Scripts\\python firmware\\tools\\stream_capture.py --mode 4 --seconds 10
    .\\firmware\\tools\\fw.ps1 capture -Mode 4 -Seconds 10          # same, through the build script

Writes firmware/captures/stream_mode<N>_<time>.npy (frames x values; int16 for mode 0, float32
otherwise), .csv (frame counter, then the values) and .json (mode, units, shape, frame counters,
missing frames, bad checksums, board settings). Mode 0 also gets a .wav of the concatenated PCM
(consecutive mode-0 frames are contiguous samples; gaps are reported, not filled).
The captures folder is ignored by Git.
"""
import argparse
import csv
import json
import pathlib
import sys
import time
import wave

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board_link as B  # noqa: E402

OUT = HERE.parent / "captures"


def capture(board, mode, seconds):
    """Frames of `mode` for `seconds` (after the mode is confirmed). Returns (counters, frames, log lines)."""
    board.ensure_demo()
    reply = board.set_mode(mode)
    board.drain()
    board.send(b"S")
    counters, frames, log = [], [], [reply]
    t_end = None
    first_deadline = time.time() + 5.0
    while t_end is None or time.time() < t_end:
        if t_end is None and time.time() > first_deadline:
            raise RuntimeError(f"no mode-{mode} frames within 5 s")
        item = board.get(0.1)
        if item is None:
            continue
        if item[0] == "text":
            log.append(item[1])
        elif item[0] == "pf" and item[2] == mode:
            if t_end is None:
                t_end = time.time() + seconds
            counters.append(item[1])
            frames.append(item[3])
    board.send(b"X")
    return np.array(counters, dtype=np.uint32), np.stack(frames), log


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", type=int, required=True, choices=range(5), help="0 PCM, 1 |X|, 2 |X|^2, 3 Mel, 4 log-Mel")
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--out", type=pathlib.Path, default=OUT, help="folder (default firmware/captures)")
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=B.DEFAULT_BAUD)
    args = ap.parse_args()

    board = B.Board(args.port, args.baud, echo=False)
    try:
        counters, frames, log = capture(board, args.mode, args.seconds)
        bad = board.parser.bad_checksums
        port = board.ser.port
    finally:
        board.close()

    info = B.MODES[args.mode]
    gaps = np.diff(counters.astype(np.int64))
    missing = int((gaps - 1)[gaps > 1].sum())
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.out / f"stream_mode{args.mode}_{time.strftime('%Y%m%d_%H%M%S')}"
    np.save(stem.with_suffix(".npy"), frames)
    with open(stem.with_suffix(".csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame_counter"] + [f"v{i}" for i in range(frames.shape[1])])
        for c, row in zip(counters, frames):
            w.writerow([int(c)] + (row.tolist() if args.mode == 0 else [f"{v:.9g}" for v in row]))
    meta = {"mode": args.mode, "name": info["name"], "units": info["units"], "dtype": str(frames.dtype),
            "shape": list(frames.shape), "frames": int(len(frames)), "frame_counter_first": int(counters[0]),
            "frame_counter_last": int(counters[-1]), "missing_frames": missing, "bad_checksums": bad,
            "sample_rate_hz": 16000, "hop": 512, "fft_size": 1024, "window": "symmetric Hann (np.hanning)",
            "mel": {"filters": 128, "scale": "Slaney", "norm": "slaney", "fmin_hz": 0, "fmax_hz": 8000, "beta": 1.0,
                    "input_scale": "power / 32768^2 (PCM in [-1, 1))"},
            "frame_k_covers_samples": "[512 (k - 1), 512 (k - 1) + 1024), k = frame counter",
            "mode0_frame_k_holds_samples": "[512 k, 512 k + 512)",
            "port": port, "date": time.strftime("%Y-%m-%d %H:%M:%S"), "board_log": log[-10:]}
    stem.with_suffix(".json").write_text(json.dumps(meta, indent=1))
    if args.mode == 0:
        with wave.open(str(stem.with_suffix(".wav")), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(frames.astype("<i2").tobytes())
    print(f"mode {args.mode} ({info['name']}): {len(frames)} frames, counters {counters[0]}..{counters[-1]}, "
          f"missing {missing}, bad checksums {bad}")
    print(f"saved {stem}.npy, .csv, .json" + (", .wav" if args.mode == 0 else ""))
    return 0 if missing == 0 and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
