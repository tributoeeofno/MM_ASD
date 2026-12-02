"""STFT validation on the board (needs the STFT_TEST_MODE firmware: fw.ps1 all -TestMode).

  known   Layer 2: the board feeds each test signal (stft_reference.CASES) through the real
          path (DMA callback -> PCM queue -> STFT -> Spectrum_Send) and returns the PCM it
          pushed, the float magnitude/power of 32 frames and the uint8 dB stream frames.
          Compared with NumPy and with closed-form expectations.
  mic     Layer 3: the same with the microphone as the source, several bursts: the board's
          spectra are compared with NumPy run on the exact PCM the board pushed.
  timing  Layer 5: 2048 frames (65.5 s) with streaming on; per-frame DWT cycles of every
          STFT call and frame send, dropped audio, missing stream frames.

Results go to firmware/validation (JSON + CSV) and raw board data to firmware/validation/raw.

    .venv\\Scripts\\python firmware\\tools\\stft_board_check.py known
    .venv\\Scripts\\python firmware\\tools\\stft_board_check.py mic --bursts 5
    .venv\\Scripts\\python firmware\\tools\\stft_board_check.py timing
"""
import argparse
import csv
import json
import pathlib
import sys
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tests"))
import board_link as B          # noqa: E402
import stft_reference as R      # noqa: E402

OUT = HERE.parent / "validation"
HOP_BUDGET_US = R.HOP / R.RATE * 1e6     # 32000 us


def run(board, arg, stream=True, timeout=40.0):
    """Start one test run ('T' + arg) and collect its records and stream frames."""
    board.drain()
    if stream:
        board.set_mode(1)       # STFT magnitude frames (quantised below as the old dB stream)
        board.drain()
        board.send(b"S")
        time.sleep(0.2)
    board.send(b"T" + arg)
    started = done = False
    sf, tv, sf_float = {}, {}, {}
    t_first_sf = t_last_sf = None
    t_end = time.time() + timeout
    while time.time() < t_end:
        item = board.get(0.2)
        if item is None:
            continue
        if item[0] == "text":
            if item[1].startswith(("[test] burst", "[test] timing")):
                started = True
            elif item[1].startswith("[test] run done"):
                done = True
            elif item[1].startswith("[test] records sent"):
                break
        elif item[0] in ("sf", "pf") and started and not done:
            if item[0] == "pf":
                if item[2] != 1:
                    continue
                sf_float.setdefault(item[1], item[3])
                codes = B.quantize_db(item[3])
            else:
                codes = item[2]
            sf.setdefault(item[1], codes)
            t_last_sf = time.time()
            t_first_sf = t_first_sf or t_last_sf
        elif item[0] == "tv":
            tv[item[1]] = (item[3], item[4])
    else:
        raise RuntimeError(f"run T{arg.decode()} did not finish within {timeout:.0f} s (started={started})")
    rec = {"sf": sf, "sf_float": sf_float, "sf_rate": (len(sf) - 1) / (t_last_sf - t_first_sf) if len(sf) > 1 else None}
    for kind, (info, payload) in tv.items():
        if kind == "pcm":
            rec[kind] = np.frombuffer(payload, dtype="<i2").copy()
        elif kind in ("mag", "power"):
            rec[kind] = np.frombuffer(payload, dtype="<f4").reshape(-1, R.BINS).astype(np.float64)
        else:
            rec[kind] = np.frombuffer(payload, dtype="<u4").copy()
    m = rec["meta"]
    rec["meta"] = {"mode": int(m[0]), "case": int(m[1]), "frames": int(m[2]), "pcm_samples": int(m[3]),
                   "dropped_ms": int(m[4]), "queue_peak": int(m[5]), "sysclk_hz": int(m[6]),
                   "stream_on": int(m[7]), "hop": int(m[8]), "queue_size": int(m[9])}
    return rec


def stream_checks(rec, frames, ref_mag):
    """The uint8 dB frames sent during the run: complete, equal to the quantised float
    spectra of the same frames, and within 1 code of the quantised NumPy reference."""
    seqs = sorted(s for s in rec["sf"] if 1 <= s <= frames)
    missing = frames - len(seqs)
    exact = within1_ref = total = 0
    for s in seqs:
        codes = rec["sf"][s]
        own = B.quantize_db(rec["mag"][s - 1])
        ref = B.quantize_db(ref_mag[s - 1])
        exact += int((codes == own).sum())
        within1_ref += int((np.abs(codes.astype(int) - ref.astype(int)) <= 1).sum())
        total += codes.size
    return {"stream_frames_expected": frames, "stream_frames_received": len(seqs), "stream_missing": missing,
            "stream_codes_equal_to_board_float": exact, "stream_codes_within_1_of_numpy": within1_ref,
            "stream_codes_total": total}


def cmd_known(board, args):
    results, raw = [], {}
    for case, name in R.CASES.items():
        print(f"\n== case {case}: {name}")
        rec = run(board, str(case).encode())
        meta, pcm, mag, power = rec["meta"], rec["pcm"], rec["mag"], rec["power"]
        expected_pcm = R.generate(case)
        pcm_mismatch = int((pcm != expected_pcm[:len(pcm)]).sum()) + abs(len(pcm) - len(expected_pcm))
        ref_mag, ref_pow = R.reference(pcm)
        m = R.compare(mag, power, ref_mag, ref_pow)
        checks = [R.frame_count_check(mag.shape[0], len(pcm)),
                  {"check": "board PCM equals the generated signal", "expected": "0 samples differ",
                   "measured": f"{pcm_mismatch} differ", "pass": pcm_mismatch == 0},
                  {"check": "audio dropped during the run", "expected": "0 ms",
                   "measured": f"{meta['dropped_ms']} ms", "pass": meta["dropped_ms"] == 0}]
        checks += R.physics(case, mag, pcm)
        st = stream_checks(rec, mag.shape[0], ref_mag)
        checks.append({"check": "dB stream frames received", "expected": f"{st['stream_frames_expected']}",
                       "measured": f"{st['stream_frames_received']}", "pass": st["stream_missing"] == 0})
        checks.append({"check": "dB stream codes = quantised board spectrum", "expected": "all",
                       "measured": f"{st['stream_codes_equal_to_board_float']}/{st['stream_codes_total']}",
                       "pass": st["stream_codes_equal_to_board_float"] == st["stream_codes_total"]})
        checks.append({"check": "dB stream codes within 1 code (0.5 dB) of quantised NumPy", "expected": "all",
                       "measured": f"{st['stream_codes_within_1_of_numpy']}/{st['stream_codes_total']}",
                       "pass": st["stream_codes_within_1_of_numpy"] == st["stream_codes_total"]})
        ok = m["pass"] and all(c["pass"] for c in checks)
        results.append({"case": f"{case}: {name}", **m, **st, "meta": meta, "checks": checks, "overall_pass": ok})
        for c in checks:
            print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")
        print(f"   {'PASS' if ok else 'FAIL'}: norm err mag {m['mag_norm_err']:.2e} power {m['power_norm_err']:.2e}, "
              f"bin rel err mag {m['mag_bin_rel_err']:.2e} power {m['power_bin_rel_err']:.2e}")
        raw[f"case{case}_pcm"] = pcm
        raw[f"case{case}_mag"] = mag.astype(np.float32)
        raw[f"case{case}_power"] = power.astype(np.float32)
        raw[f"case{case}_stream"] = np.stack([rec["sf"].get(s, np.zeros(R.BINS, np.uint8))
                                             for s in range(1, mag.shape[0] + 1)])
        raw[f"case{case}_cycles"] = rec["cycles"]
    save("layer2_board", results, raw, board)
    print(f"\nLayer 2: {sum(r['overall_pass'] for r in results)} of {len(results)} cases pass")
    return all(r["overall_pass"] for r in results)


def cmd_mic(board, args):
    results, raw = [], {}
    for b in range(args.bursts):
        print(f"\n== microphone burst {b + 1} of {args.bursts}")
        rec = run(board, b"M")
        meta, pcm, mag, power = rec["meta"], rec["pcm"], rec["mag"], rec["power"]
        ref_mag, ref_pow = R.reference(pcm)
        m = R.compare(mag, power, ref_mag, ref_pow)
        shift, scores = R.best_alignment(mag, pcm, max_shift=8)
        st = stream_checks(rec, mag.shape[0], ref_mag)
        rms = float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2)))
        checks = [R.frame_count_check(mag.shape[0], len(pcm)),
                  {"check": "best frame alignment (sample offset)", "expected": "0",
                   "measured": str(shift), "pass": shift == 0},
                  {"check": "audio dropped during the burst", "expected": "0 ms",
                   "measured": f"{meta['dropped_ms']} ms", "pass": meta["dropped_ms"] == 0},
                  {"check": "dB stream frames received", "expected": str(st["stream_frames_expected"]),
                   "measured": str(st["stream_frames_received"]), "pass": st["stream_missing"] == 0},
                  {"check": "dB stream codes = quantised board spectrum", "expected": "all",
                   "measured": f"{st['stream_codes_equal_to_board_float']}/{st['stream_codes_total']}",
                   "pass": st["stream_codes_equal_to_board_float"] == st["stream_codes_total"]}]
        ok = m["pass"] and all(c["pass"] for c in checks)
        results.append({"burst": b + 1, "pcm_rms": rms, **m, **st, "alignment_offset": shift,
                        "alignment_scores": {str(k): v for k, v in scores.items()}, "meta": meta,
                        "checks": checks, "overall_pass": ok})
        for c in checks:
            print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")
        print(f"   {'PASS' if ok else 'FAIL'}: PCM rms {rms:.0f}, norm err mag {m['mag_norm_err']:.2e} "
              f"power {m['power_norm_err']:.2e}, bin rel err mag {m['mag_bin_rel_err']:.2e} power {m['power_bin_rel_err']:.2e}")
        raw[f"burst{b + 1}_pcm"] = pcm
        raw[f"burst{b + 1}_mag"] = mag.astype(np.float32)
        raw[f"burst{b + 1}_power"] = power.astype(np.float32)
    save("layer3_mic", results, raw, board)
    n = sum(r["frames"] for r in results)
    print(f"\nLayer 3: {sum(r['overall_pass'] for r in results)} of {len(results)} bursts pass, {n} frames compared")
    return all(r["overall_pass"] for r in results)


def cmd_timing(board, args):
    print("\n== timing run: 2048 frames with streaming on (about 66 s)")
    t0 = time.time()
    rec = run(board, b"H", stream=True, timeout=120)
    wall = time.time() - t0
    meta = rec["meta"]
    clk = meta["sysclk_hz"] / 1e6
    stft_us = rec["cycles"] / clk
    send_us = rec["send_cycles"] / clk
    total_us = stft_us + send_us
    seqs = sorted(rec["sf"])
    n = meta["frames"]
    missing = n - len([s for s in seqs if 1 <= s <= n])
    res = {"frames": n, "duration_s": n * R.HOP / R.RATE, "wall_clock_s": wall, "sysclk_hz": meta["sysclk_hz"],
           "stft_us": stats(stft_us), "send_us": stats(send_us), "stft_plus_send_us": stats(total_us),
           "hop_budget_us": HOP_BUDGET_US, "worst_load_percent": 100 * total_us.max() / HOP_BUDGET_US,
           "mean_load_percent": 100 * total_us.mean() / HOP_BUDGET_US,
           "dropped_ms": meta["dropped_ms"], "queue_peak_samples": meta["queue_peak"],
           "queue_size_samples": meta["queue_size"], "stream_frames_received": n - missing,
           "stream_missing": missing, "stream_rate_hz": rec["sf_rate"],
           "bad_checksums": board.parser.bad_checksums}
    res["checks"] = [
        {"check": "frames timed", "expected": ">= 1000", "measured": str(n), "pass": n >= 1000},
        {"check": "run length", "expected": ">= 60 s", "measured": f"{res['duration_s']:.1f} s",
         "pass": res["duration_s"] >= 60},
        {"check": "worst STFT call", "expected": f"< {HOP_BUDGET_US:.0f} us (hop)",
         "measured": f"{stft_us.max():.0f} us", "pass": stft_us.max() < HOP_BUDGET_US},
        {"check": "worst STFT + send per hop", "expected": f"< {HOP_BUDGET_US:.0f} us",
         "measured": f"{total_us.max():.0f} us", "pass": total_us.max() < HOP_BUDGET_US},
        {"check": "audio dropped", "expected": "0 ms", "measured": f"{meta['dropped_ms']} ms",
         "pass": meta["dropped_ms"] == 0},
        {"check": "stream frames missing at the PC", "expected": "0", "measured": str(missing), "pass": missing == 0},
        {"check": "stream frames with bad checksum", "expected": "0", "measured": str(board.parser.bad_checksums),
         "pass": board.parser.bad_checksums == 0},
    ]
    res["overall_pass"] = all(c["pass"] for c in res["checks"])
    for c in res["checks"]:
        print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")
    print(f"   STFT mean {stft_us.mean():.0f} us, p99 {np.percentile(stft_us, 99):.0f} us, max {stft_us.max():.0f} us; "
          f"send mean {send_us.mean():.0f} us, max {send_us.max():.0f} us; queue peak {meta['queue_peak']}")
    save("layer5_timing", [res], {"stft_cycles": rec["cycles"], "send_cycles": rec["send_cycles"]}, board)
    with open(OUT / "layer5_timing_frames.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "stft_us", "send_us"])
        for i, (a, b) in enumerate(zip(stft_us, send_us), 1):
            w.writerow([i, f"{a:.2f}", f"{b:.2f}"])
    return res["overall_pass"]


def stats(x):
    return {"mean": float(x.mean()), "min": float(x.min()), "p50": float(np.percentile(x, 50)),
            "p99": float(np.percentile(x, 99)), "max": float(x.max()), "std": float(x.std())}


def save(name, results, raw, board):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "raw").mkdir(exist_ok=True)
    meta = {"port": board.ser.port, "baud": board.ser.baudrate, "numpy": np.__version__,
            "python": sys.version.split()[0], "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tolerance": R.TOL, "rel_floor_db": R.REL_FLOOR_DB}
    (OUT / f"{name}.json").write_text(json.dumps({"meta": meta, "results": results}, indent=1, default=str))
    np.savez_compressed(OUT / "raw" / f"{name}.npz", **raw)
    keys = ["case", "burst", "frames", "mag_norm_err", "power_norm_err", "mag_bin_rel_err", "power_bin_rel_err",
            "mag_max_abs", "alignment_offset", "stream_missing", "overall_pass"]
    with open(OUT / f"{name}.csv", "w", newline="") as f:
        w = csv.writer(f)
        cols = [k for k in keys if any(k in r for r in results)]
        w.writerow(cols + ["checks_passed"])
        for r in results:
            w.writerow([r.get(k, "") for k in cols] + [f"{sum(c['pass'] for c in r['checks'])}/{len(r['checks'])}"])
    print(f"wrote {OUT / (name + '.json')}, .csv and raw/{name}.npz")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["known", "mic", "timing", "all"])
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=B.DEFAULT_BAUD)
    ap.add_argument("--bursts", type=int, default=5, help="microphone bursts for 'mic' (32 frames each)")
    args = ap.parse_args()
    board = B.Board(args.port, args.baud)
    ok = True
    try:
        board.ensure_demo()
        for what in (["known", "mic", "timing"] if args.what == "all" else [args.what]):
            ok &= {"known": cmd_known, "mic": cmd_mic, "timing": cmd_timing}[what](board, args)
    finally:
        try:
            board.set_mode(4)   # back to the default output mode (log-Mel)
        finally:
            board.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
