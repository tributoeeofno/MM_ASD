"""Mel + log validation on the board. Criteria: firmware/tests/mel_reference.py and validation/summary.md.

  known   (test firmware) each test signal of stft_reference.CASES, once per output mode 0..4: the board
          returns the PCM it pushed and the float |X|, |X|^2, Mel and log-Mel of 32 frames, and streams
          the selected mode. Checks S1 (stream = board arrays), M1/L1 (stage, from the board's own
          power), E1-E3 (end to end, from the board's PCM), Z1/Z2 and the closed forms.
  mic     (test firmware) microphone bursts in mode 4 (and one in mode 0): PCM and log-Mel of the same
          frames, compared frame by frame with the reference computed from that PCM.
  timing  (test firmware) 2048 frames with streaming on, in mode 4 (T1) and mode 2 (T2): DWT cycles of
          every STFT call, Mel + log call and frame send.
  modes   (default firmware) D1: every mode via the serial command, 3 s each, then mode changes while
          streaming; header, counts, frame counters and checksums.

    .venv\\Scripts\\python firmware\\tools\\mel_board_check.py known
    .venv\\Scripts\\python firmware\\tools\\mel_board_check.py mic --bursts 5
    .venv\\Scripts\\python firmware\\tools\\mel_board_check.py timing
    .venv\\Scripts\\python firmware\\tools\\mel_board_check.py modes
"""
import argparse
import json
import pathlib
import sys
import time

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tests"))
import board_link as B          # noqa: E402
import mel_reference as M       # noqa: E402
import stft_reference as R      # noqa: E402

OUT = HERE.parent / "validation"
HOP_US = R.HOP / R.RATE * 1e6
NM = M.N_MELS


def fmt(x):
    return "0" if x == 0 else f"{x:.2e}"


def pf(ok):
    return "PASS" if ok else "**FAIL**"


def chk(name, expected, measured, ok, **kw):
    return {"check": name, "expected": expected, "measured": measured, "pass": bool(ok), **kw}


def run(board, arg, mode, stream=True, timeout=60.0):
    """One test run ('T' + arg) with the stream in `mode`; returns its records and stream frames."""
    board.set_mode(mode)
    board.drain()
    if stream:
        board.send(b"S")
        time.sleep(0.2)
    board.send(b"T" + arg)
    started = done = False
    pf_frames, tv, other_modes = {}, {}, 0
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
        elif item[0] == "pf" and started and not done:
            if item[2] != mode:
                other_modes += 1
            pf_frames.setdefault(item[1], (item[2], item[3]))
        elif item[0] == "tv":
            tv[item[1]] = (item[3], item[4])
    else:
        raise RuntimeError(f"run T{arg.decode()} did not finish within {timeout:.0f} s (started={started})")
    board.send(b"X")
    rec = {"stream": pf_frames, "other_modes": other_modes}
    for kind, (info, payload) in tv.items():
        if kind == "pcm":
            rec[kind] = np.frombuffer(payload, dtype="<i2").copy()
        elif kind in ("mag", "power"):
            rec[kind] = np.frombuffer(payload, dtype="<f4").reshape(-1, R.BINS).copy()
        elif kind in ("mel", "logmel"):
            rec[kind] = np.frombuffer(payload, dtype="<f4").reshape(-1, NM).copy()
        else:
            rec[kind] = np.frombuffer(payload, dtype="<u4").copy()
    m = rec["meta"]
    rec["meta"] = {"mode": int(m[0]), "case": int(m[1]), "frames": int(m[2]), "pcm_samples": int(m[3]),
                   "dropped_ms": int(m[4]), "queue_peak": int(m[5]), "sysclk_hz": int(m[6]),
                   "stream_on": int(m[7]), "hop": int(m[8]), "queue_size": int(m[9]),
                   "out_mode": int(m[10]) if len(m) > 10 else None}
    return rec


def stream_check(rec, mode, frames):
    """S1: streamed frames 1..frames of `mode` equal the board's own arrays bit for bit."""
    expected = {0: None, 1: rec.get("mag"), 2: rec.get("power"), 3: rec.get("mel"), 4: rec.get("logmel")}[mode]
    got = equal = 0
    for k in range(1, frames + 1):
        if k not in rec["stream"]:
            continue
        m, data = rec["stream"][k]
        got += 1
        if m != mode:
            continue
        if mode == 0:
            ref = rec["pcm"][R.HOP * k:R.HOP * k + R.HOP]
            equal += int(len(ref) == len(data) and (ref == data).all())
        else:
            equal += int(data.shape == expected[k - 1].shape and
                         (data.view(np.uint32) == expected[k - 1].view(np.uint32)).all())
    # mode 0, frame k = pushed samples [512k, 512k + 512); frame 32 ends at 33 * 512 = TEST_SAMPLES
    return chk(f"S1 stream mode {mode}: frames received / equal to the board's {'PCM' if mode == 0 else 'arrays'}",
               f"{frames} / {frames}", f"{got} / {equal}", got == frames and equal == frames)


def analyse_burst(rec, case=None):
    pcm, power, mel, logm = rec["pcm"], rec["power"].astype(np.float64), rec["mel"], rec["logmel"]
    st_mel, st_log = M.mel_from_power(power)
    stage = M.compare_stage(mel, logm, st_mel, st_log)
    _, ref_mel, ref_log = M.reference(pcm)
    e2e = M.compare_e2e(mel, logm, ref_mel[:len(mel)], ref_log[:len(mel)])
    checks = [R.frame_count_check(mel.shape[0], len(pcm)),
              chk("audio dropped during the run", "0 ms", f"{rec['meta']['dropped_ms']} ms", rec["meta"]["dropped_ms"] == 0)]
    if case is not None:
        exp = R.generate(case)
        diff = int((pcm != exp[:len(pcm)]).sum()) + abs(len(pcm) - len(exp))
        checks.append(chk("board PCM equals the generated signal", "0 samples differ", f"{diff} differ", diff == 0))
        if case == 0:
            checks.append(M.silence_check(mel, logm))
        checks += M.physics(case, mel)
        checks += M.tone_exact(case, mel)
    return stage, e2e, checks, ref_mel, ref_log


def save(name, payload, raw=None):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(payload, indent=1, default=float))
    if raw:
        (OUT / "raw").mkdir(exist_ok=True)
        np.savez_compressed(OUT / "raw" / f"{name}.npz", **raw)
    print(f"wrote {OUT / (name + '.json')}" + (f" and raw/{name}.npz" if raw else ""))


def meta(board):
    import librosa
    return {"port": board.ser.port, "date": time.strftime("%Y-%m-%d %H:%M:%S"), "numpy": np.__version__,
            "librosa": librosa.__version__, "python": sys.version.split()[0]}


# ---------------------------------------------------------------------------------------------- known
def cmd_known(board, args):
    results, raw = [], {}
    for case, name in R.CASES.items():
        for mode in range(5):
            rec = run(board, str(case).encode(), mode)
            stage, e2e, checks, _, _ = analyse_burst(rec, case)
            checks.insert(0, stream_check(rec, mode, rec["mel"].shape[0]))
            checks.append(chk("stream frames of another mode during the run", "0", str(rec["other_modes"]),
                              rec["other_modes"] == 0))
            ok = stage["pass"] and e2e["pass"] and all(c["pass"] for c in checks if not c.get("informative"))
            results.append({"case": f"{case}: {name}", "mode": mode, "stage": stage, "e2e": e2e, "checks": checks,
                            "meta": rec["meta"], "overall_pass": ok})
            bad = [c for c in checks if not c["pass"] and not c.get("informative")]
            print(f"{'PASS' if ok else 'FAIL'} case {case} mode {mode}: stage {stage['mel_rel_err']:.1e}/{stage['log_abs_err']:.1e} "
                  f"e2e {e2e['mel_norm_err']:.1e}/{e2e['mel_band_rel_err']:.1e}/{e2e['log_abs_err']:.1e} | {checks[0]['measured']}"
                  + "".join(f"\n     BAD {c['check']}: expected {c['expected']}, got {c['measured']}" for c in bad))
            if mode == 4:
                raw[f"case{case}_pcm"] = rec["pcm"]
                raw[f"case{case}_power"] = rec["power"]
                raw[f"case{case}_mel"] = rec["mel"]
                raw[f"case{case}_logmel"] = rec["logmel"]
                raw[f"case{case}_mel_cycles"] = rec["mel_cycles"]
    md = ["Built with `STFT_TEST_MODE=1` (`fw.ps1 all -TestMode`). For each test signal and each output mode, one "
          "32-frame burst through the real path (DMA callback → PCM queue → STFT → Mel + log → stream), streaming "
          "that mode. Stage = the board's Mel/log vs float64 from the board's own power; E2E = vs float64 from the "
          "board's PCM.\n",
          "| Signal | Mode | S1 stream (received / equal) | Stage: S rel. / ln | E2E: S norm. / band rel. / ln | Checks | Result |",
          "|---|---|---|---|---|---|---|"]
    for r in results:
        st, e = r["stage"], r["e2e"]
        hard = [c for c in r["checks"] if not c.get("informative")]
        md.append(f"| {r['case']} | {r['mode']} | {r['checks'][0]['measured']} | {fmt(st['mel_rel_err'])} / {fmt(st['log_abs_err'])} | "
                  f"{fmt(e['mel_norm_err'])} / {fmt(e['mel_band_rel_err'])} / {fmt(e['log_abs_err'])} | "
                  f"{sum(c['pass'] for c in hard)}/{len(hard)} | {pf(r['overall_pass'])} |")
    md += ["", "Closed-form and other checks on the board (mode-4 runs; the same in every mode):\n",
           "| Signal | Check | Expected | Measured | Result |", "|---|---|---|---|---|"]
    for r in results:
        if r["mode"] == 4:
            for c in r["checks"][1:]:
                tag = " (informative)" if c.get("informative") else ""
                md.append(f"| {r['case'].split(':')[0]} | {c['check']}{tag} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
    n_ok = sum(r["overall_pass"] for r in results)
    md.append(f"\n{n_ok} of {len(results)} runs pass.")
    save("mel_layer2_board", {"meta": meta(board), "results": results, "overall_pass": n_ok == len(results),
                              "markdown": "\n".join(md)}, raw)
    print(f"\nMel layer 2: {n_ok} of {len(results)} runs pass")
    return n_ok == len(results)


# ------------------------------------------------------------------------------------------------ mic
def cmd_mic(board, args):
    results, raw = [], {}
    plan = [4] * args.bursts + [0]
    for i, mode in enumerate(plan, 1):
        rec = run(board, b"M", mode)
        stage, e2e, checks, ref_mel, ref_log = analyse_burst(rec)
        checks.insert(0, stream_check(rec, mode, rec["mel"].shape[0]))
        rms = float(np.sqrt(np.mean(rec["pcm"].astype(np.float64) ** 2)))
        ok = stage["pass"] and e2e["pass"] and all(c["pass"] for c in checks)
        results.append({"burst": i, "mode": mode, "pcm_rms": rms, "stage": stage, "e2e": e2e, "checks": checks,
                        "log_mel_range": [float(rec["logmel"].min()), float(rec["logmel"].max())],
                        "meta": rec["meta"], "overall_pass": ok})
        print(f"{'PASS' if ok else 'FAIL'} burst {i} (mode {mode}): rms {rms:.0f}, stage {stage['mel_rel_err']:.1e}/{stage['log_abs_err']:.1e} "
              f"e2e {e2e['mel_norm_err']:.1e}/{e2e['mel_band_rel_err']:.1e}/{e2e['log_abs_err']:.1e}, "
              f"ln range [{rec['logmel'].min():.3g}, {rec['logmel'].max():.3g}] | {checks[0]['measured']}")
        for c in checks:
            if not c["pass"]:
                print(f"     BAD {c['check']}: expected {c['expected']}, got {c['measured']}")
        raw[f"burst{i}_pcm"], raw[f"burst{i}_mel"], raw[f"burst{i}_logmel"] = rec["pcm"], rec["mel"], rec["logmel"]
        raw[f"burst{i}_power"] = rec["power"]
    n = sum(r["stage"]["frames"] for r in results)
    md = [f"{len(results)} bursts of 32 frames ({n} frames) of room sound, test build, microphone as the source; "
          f"the stream was in mode 4 for bursts 1–{args.bursts} and mode 0 for the last. For each frame the board's "
          "log-Mel is compared with the reference computed from the exact PCM it pushed (same frames).\n",
          "| Burst | Mode | PCM RMS | S1 stream | Stage: S rel. / ln | E2E: S norm. / band rel. / ln | ln(S+1) range | Dropped | Result |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        st, e = r["stage"], r["e2e"]
        md.append(f"| {r['burst']} | {r['mode']} | {r['pcm_rms']:.0f} | {r['checks'][0]['measured']} | "
                  f"{fmt(st['mel_rel_err'])} / {fmt(st['log_abs_err'])} | "
                  f"{fmt(e['mel_norm_err'])} / {fmt(e['mel_band_rel_err'])} / {fmt(e['log_abs_err'])} | "
                  f"{r['log_mel_range'][0]:.3g} … {r['log_mel_range'][1]:.3g} | {r['meta']['dropped_ms']} ms | {pf(r['overall_pass'])} |")
    ok = all(r["overall_pass"] for r in results)
    md.append(f"\n{sum(r['overall_pass'] for r in results)} of {len(results)} bursts pass; {n} frames compared; "
              f"no NaN/inf: {all(r['stage']['finite'] for r in results)}.")
    save("mel_layer3_mic", {"meta": meta(board), "results": results, "overall_pass": ok, "markdown": "\n".join(md)}, raw)
    return ok


# --------------------------------------------------------------------------------------------- timing
def stats(x):
    return {"mean": float(x.mean()), "p50": float(np.percentile(x, 50)), "p99": float(np.percentile(x, 99)),
            "max": float(x.max())}


def cmd_timing(board, args):
    runs, raw = [], {}
    for label, mode in (("T1", 4), ("T2", 2)):
        print(f"\n== {label}: timing run, 2048 frames, streaming mode {mode} (about 66 s)")
        rec = run(board, b"H", mode, timeout=150)
        m = rec["meta"]
        clk = m["sysclk_hz"] / 1e6
        stft, mel, send = rec["cycles"] / clk, rec["mel_cycles"] / clk, rec["send_cycles"] / clk
        feat, total = stft + mel, stft + mel + send
        n = m["frames"]
        got = [k for k in rec["stream"] if 1 <= k <= n]
        missing = n - len(got)
        checks = [chk("frames timed", ">= 1000", str(n), n >= 1000),
                  chk("worst STFT + Mel + log", f"< {HOP_US:.0f} us", f"{feat.max():.0f} us", feat.max() < HOP_US),
                  chk("worst STFT + Mel + log + send", f"< {HOP_US:.0f} us", f"{total.max():.0f} us", total.max() < HOP_US),
                  chk("audio dropped", "0 ms", f"{m['dropped_ms']} ms", m["dropped_ms"] == 0),
                  chk(f"stream frames (mode {mode}) missing at the PC", "0", str(missing), missing == 0),
                  chk("stream frames with bad checksum", "0", str(board.parser.bad_checksums), board.parser.bad_checksums == 0)]
        res = {"label": label, "mode": mode, "frames": n, "stft_us": stats(stft), "mel_us": stats(mel), "send_us": stats(send),
               "feature_us": stats(feat), "total_us": stats(total), "worst_load_percent": 100 * total.max() / HOP_US,
               "queue_peak": m["queue_peak"], "checks": checks, "overall_pass": all(c["pass"] for c in checks)}
        runs.append(res)
        raw[f"{label}_stft_cycles"], raw[f"{label}_mel_cycles"], raw[f"{label}_send_cycles"] = \
            rec["cycles"], rec["mel_cycles"], rec["send_cycles"]
        for c in checks:
            print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")
        print(f"   STFT max {stft.max():.0f} us, Mel+log mean {mel.mean():.1f} max {mel.max():.1f} us, send max {send.max():.0f} us")
        board.parser.bad_checksums = 0
    md = ["DWT cycle counter at 400 MHz around every STFT call that completes a frame, every Mel + log call and "
          "every frame send; 2048 consecutive frames (65.5 s) per run, microphone input, test build (-O0).\n",
          "| Run | Stream mode | Check | Expected | Measured | Result |", "|---|---|---|---|---|---|"]
    for r in runs:
        for c in r["checks"]:
            md.append(f"| {r['label']} | {r['mode']} | {c['check']} | {c['expected']} | {c['measured']} | {pf(c['pass'])} |")
    md += ["", "| Run | Duration (us) | mean | p50 | p99 | max |", "|---|---|---|---|---|---|"]
    for r in runs:
        for name, key in (("STFT", "stft_us"), ("Mel + log", "mel_us"), ("send", "send_us"),
                          ("STFT + Mel + log + send", "total_us")):
            x = r[key]
            md.append(f"| {r['label']} | {name} | {x['mean']:.1f} | {x['p50']:.1f} | {x['p99']:.1f} | {x['max']:.1f} |")
    md.append("\n" + "; ".join(f"{r['label']} (mode {r['mode']}): worst case {r['worst_load_percent']:.1f}% of the 32 ms hop, "
                               f"queue peak {r['queue_peak']} of 4096" for r in runs) + ".")
    ok = all(r["overall_pass"] for r in runs)
    save("mel_timing", {"meta": meta(board), "results": runs, "overall_pass": ok, "markdown": "\n".join(md)}, raw)
    return ok


# ---------------------------------------------------------------------------------------------- modes
def collect(board, seconds):
    out, t_end = [], time.time() + seconds
    while time.time() < t_end:
        item = board.get(0.1)
        if item:
            out.append(item)
    return out


def cmd_modes(board, args):
    rows, ok = [], True
    for mode in range(5):
        reply = board.set_mode(mode)
        board.drain()
        board.parser.bad_checksums = 0
        board.send(b"S")
        items = collect(board, 3.0)
        board.send(b"X")
        time.sleep(0.3)
        fr = [i for i in items if i[0] == "pf"]
        info = B.MODES[mode]
        seqs = [f[1] for f in fr]
        gaps = sum(b - a - 1 for a, b in zip(seqs, seqs[1:]) if b > a + 1)
        right = sum(f[2] == mode and len(f[3]) == info["count"] and
                    f[3].dtype == (np.int16 if info["format"] == 2 else np.float32) for f in fr)
        finite = all(np.isfinite(f[3]).all() for f in fr) if fr else False
        good = len(fr) >= 90 and right == len(fr) and gaps == 0 and board.parser.bad_checksums == 0 and finite
        ok &= good
        rows.append({"mode": mode, "reply": reply, "frames": len(fr), "header_ok": right, "missing": gaps,
                     "bad_checksums": board.parser.bad_checksums, "finite": finite, "pass": good})
        print(f"{'PASS' if good else 'FAIL'} mode {mode}: {len(fr)} frames, header ok {right}, missing {gaps}, "
              f"bad checksums {board.parser.bad_checksums}, finite {finite}")
    # switching while streaming: M0..M4 and N, ~0.7 s apart
    board.set_mode(4)
    board.drain()
    board.parser.bad_checksums = 0
    board.send(b"S")
    seq_cmds = [b"M0", b"M1", b"M2", b"M3", b"M4", b"N", b"N", b"M4"]
    items = []
    for c in seq_cmds:
        items += collect(board, 0.7)
        board.send(c)
    items += collect(board, 0.7)
    board.send(b"X")
    time.sleep(0.3)
    fr = [i for i in items if i[0] == "pf"]
    seqs = [f[1] for f in fr]
    gaps = sum(b - a - 1 for a, b in zip(seqs, seqs[1:]) if b > a + 1)
    order = [fr[0][2]] + [b[2] for a, b in zip(fr, fr[1:]) if b[2] != a[2]] if fr else []
    replies = [i[1] for i in items if i[0] == "text" and i[1].startswith("[mode]")]
    expect_order = [4, 0, 1, 2, 3, 4, 0, 1, 4]
    good_sw = order == expect_order and gaps == 0 and board.parser.bad_checksums == 0
    ok &= good_sw
    print(f"{'PASS' if good_sw else 'FAIL'} switching while streaming: mode order {order}, missing {gaps}, "
          f"bad checksums {board.parser.bad_checksums}, {len(fr)} frames")
    md = ["Default firmware (`fw.ps1 all`, test mode off). Each mode selected with the serial command `M<n>`, "
          "then streamed for 3 s.\n",
          "| Mode | Board reply | Frames in 3 s | Header mode/format/length right | Missing counters | Bad checksums | Finite | Result |",
          "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['mode']} | `{r['reply']}` | {r['frames']} | {r['header_ok']} | {r['missing']} | "
                  f"{r['bad_checksums']} | {r['finite']} | {pf(r['pass'])} |")
    md.append(f"\nSwitching while streaming (commands {', '.join(c.decode() for c in seq_cmds)}, ~0.7 s apart): "
              f"modes in the stream {order} (expected {expect_order}), {len(fr)} frames, {gaps} missing frame "
              f"counters, {board.parser.bad_checksums} bad checksums → {pf(good_sw)}.")
    md.append("\nThe Wakeup button (same code path as `N`, plus debouncing) needs a person: not tested unattended.")
    save("mel_modes", {"meta": meta(board), "modes": rows,
                       "switching": {"order": order, "expected": expect_order, "frames": len(fr), "missing": gaps,
                                     "replies": replies, "pass": good_sw},
                       "overall_pass": bool(ok), "markdown": "\n".join(md)})
    return ok


# -------------------------------------------------------------------------------------------- prodlog
def cmd_prodlog(board, args):
    """Cross-check on the default firmware: stream `--seconds` in modes 4 and 2 and read the board's own
    [stft] lines (max STFT, Mel + log and send time per 64 frames, dropped audio)."""
    import re
    runs = []
    for mode in (4, 2):
        board.set_mode(mode)
        board.drain()
        board.parser.bad_checksums = 0
        board.send(b"S")
        items = collect(board, args.seconds)
        board.send(b"X")
        time.sleep(0.3)
        lines = [i[1] for i in items if i[0] == "text" and i[1].startswith("[stft] frame")]
        pat = re.compile(r"stft avg \d+ us max (\d+) us \| mel\+log avg \d+ us max (\d+) us \| send max (\d+) us .*dropped (\d+) ms")
        vals = [tuple(map(int, m.groups())) for ln in lines if (m := pat.search(ln))]
        fr = [i for i in items if i[0] == "pf"]
        seqs = [f[1] for f in fr]
        gaps = sum(b - a - 1 for a, b in zip(seqs, seqs[1:]) if b > a + 1)
        r = {"mode": mode, "seconds": args.seconds, "reports": len(vals), "frames_covered": 64 * len(vals),
             "stft_max_us": max(v[0] for v in vals), "mel_max_us": max(v[1] for v in vals),
             "send_max_us": max(v[2] for v in vals), "dropped_ms": sum(v[3] for v in vals),
             "stream_frames": len(fr), "missing": gaps, "bad_checksums": board.parser.bad_checksums}
        r["worst_sum_us"] = r["stft_max_us"] + r["mel_max_us"] + r["send_max_us"]
        r["pass"] = (r["worst_sum_us"] < HOP_US and r["dropped_ms"] == 0 and gaps == 0 and
                     r["bad_checksums"] == 0 and r["frames_covered"] >= 1000)
        runs.append(r)
        print(r)
    md = [f"Cross-check on the **default** firmware (test mode off): {args.seconds:.0f} s of streaming per mode, "
          "worst values from the board's own `[stft]` lines (one per 64 frames).\n",
          "| Stream mode | Frames covered | Worst STFT | Worst Mel + log | Worst send | Sum of worsts | Dropped | Stream frames / missing / bad checksums | Result |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        md.append(f"| {r['mode']} | {r['frames_covered']} | {r['stft_max_us']} us | {r['mel_max_us']} us | {r['send_max_us']} us | "
                  f"{r['worst_sum_us']} us (< 32000) | {r['dropped_ms']} ms | {r['stream_frames']} / {r['missing']} / {r['bad_checksums']} | {pf(r['pass'])} |")
    ok = all(r["pass"] for r in runs)
    save("mel_timing_production", {"meta": meta(board), "results": runs, "overall_pass": ok, "markdown": "\n".join(md)})
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["known", "mic", "timing", "modes", "prodlog"])
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=B.DEFAULT_BAUD)
    ap.add_argument("--bursts", type=int, default=5, help="microphone bursts in mode 4 for 'mic'")
    ap.add_argument("--seconds", type=float, default=70, help="streaming time per mode for 'prodlog'")
    args = ap.parse_args()
    board = B.Board(args.port, args.baud, echo=False)
    try:
        board.ensure_demo()
        ok = {"known": cmd_known, "mic": cmd_mic, "timing": cmd_timing, "modes": cmd_modes, "prodlog": cmd_prodlog}[args.what](board, args)
    finally:
        try:
            board.set_mode(4)
        finally:
            board.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
