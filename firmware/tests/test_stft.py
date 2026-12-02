#!/usr/bin/env python3
"""Layer 1 of the STFT validation: the embedded C STFT (stft.c, compiled for the PC)
against a float64 NumPy reference, on the same test signals the board uses.

Requires NumPy and a host C compiler (cc, gcc or clang). With --out, writes
layer1_host.json, layer1_host.csv and layer1_errors.npz (per-bin errors for plots).

    python firmware/tests/test_stft.py
    python firmware/tests/test_stft.py --out firmware/validation
    python firmware/tests/test_stft.py --recording mic.raw    # extra: raw s16le mono, 16 kHz

Pass criteria (stft_reference.py): normalised error and per-bin relative error
(bins within 60 dB of the frame peak) <= 1e-4 for magnitude and power, silence
exactly 0, every closed-form physics check passing, the output independent of
the push size, and the expected number of frames.
"""
import argparse
import csv
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stft_reference as R  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
CM7 = ROOT / "Projects" / "STM32H747I-DISCO" / "Examples" / "BSP" / "CM7"
CAPTURES = sorted((ROOT / "captures").glob("pcm_*.txt"))


def build(work):
    compiler = next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if compiler is None:
        raise SystemExit("A host C compiler is required (cc, gcc, or clang).")
    exe = work / "stft_host"
    subprocess.run([compiler, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(CM7 / "Inc"),
                    str(CM7 / "Src" / "stft.c"), str(ROOT / "tests" / "stft_host.c"), "-lm", "-o", str(exe)],
                   check=True)
    version = subprocess.run([compiler, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    return exe, version


def run_c(exe, samples, work, chunk=512):
    inp, out = work / "in.raw", work / "out.raw"
    samples.astype("<i2").tofile(inp)
    subprocess.run([str(exe), str(inp), str(out), str(chunk)], check=True)
    v = np.fromfile(out, dtype="<f4")
    if v.size % (2 * R.BINS):
        raise RuntimeError("C output is not a whole number of magnitude/power frames")
    v = v.reshape(-1, 2, R.BINS)
    return v[:, 0, :].astype(np.float64), v[:, 1, :].astype(np.float64)


def load_capture(path):
    """Channel 0 of a committed board capture (PCM_BEGIN ... PCM_END hex dump)."""
    words = []
    for line in path.read_text().splitlines():
        if line and not line.startswith("PCM_"):
            words += [int(line[i:i + 4], 16) for i in range(0, len(line), 4)]
    return np.array(words, dtype=np.uint16).view(np.int16)[0::2].copy()


def main():
    ap = argparse.ArgumentParser(description="Layer 1: host C STFT vs NumPy")
    ap.add_argument("--recording", type=pathlib.Path, help="extra raw s16le mono recording at 16 kHz")
    ap.add_argument("--out", type=pathlib.Path, help="folder for layer1_host.json/.csv and layer1_errors.npz")
    args = ap.parse_args()

    cases = [(f"{c}: {name}", c, R.generate(c)) for c, name in R.CASES.items()]
    for cap in CAPTURES:
        cases.append((f"mic capture {cap.stem} (ch0)", None, load_capture(cap)))
    if args.recording:
        cases.append((f"recording {args.recording.name}", None, np.fromfile(args.recording, dtype="<i2")))

    results, errors = [], {}
    with tempfile.TemporaryDirectory(prefix="stft-check-") as tmp:
        work = pathlib.Path(tmp)
        exe, compiler = build(work)
        print(f"compiler: {compiler}\nnumpy {np.__version__}\n")
        for label, case, x in cases:
            mag, power = run_c(exe, x, work)
            ref_mag, ref_pow = R.reference(x)
            m = R.compare(mag, power, ref_mag, ref_pow) if mag.shape == ref_mag.shape else {"pass": False}
            checks = [R.frame_count_check(mag.shape[0], len(x))]
            if case is not None:
                checks += R.physics(case, mag, x)
            # The board pushes ragged chunks: results must not depend on the push size.
            for chunk in (16, 7, 1) if case in (5, 7) else ():
                cm, cp = run_c(exe, x, work, chunk)
                same = np.array_equal(cm, mag) and np.array_equal(cp, power)
                checks.append({"check": f"push size {chunk} gives identical output to 512",
                               "expected": "bit-identical", "measured": "bit-identical" if same else "differs",
                               "pass": same})
            ok = m["pass"] and all(c["pass"] for c in checks)
            results.append({"case": label, "samples": int(len(x)), **m, "checks": checks, "overall_pass": ok})
            peak = ref_mag.max(axis=1, keepdims=True)
            errors[label] = (np.abs(mag - ref_mag) / np.where(peak > 0, peak, 1)).max(axis=0)
            print(f"{'PASS' if ok else 'FAIL'}  {label}: {m.get('frames', '?')} frames, "
                  f"norm err mag {m.get('mag_norm_err', float('nan')):.2e} power {m.get('power_norm_err', float('nan')):.2e}, "
                  f"bin rel err (>-60 dB) mag {m.get('mag_bin_rel_err', float('nan')):.2e} "
                  f"power {m.get('power_bin_rel_err', float('nan')):.2e}, max abs mag {m.get('mag_max_abs', float('nan')):.3g}")
            for c in checks:
                if not c["pass"] or case is not None:
                    print(f"        {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")

    all_ok = all(r["overall_pass"] for r in results)
    print(f"\nLayer 1: {sum(r['overall_pass'] for r in results)} of {len(results)} cases pass "
          f"(tolerance {R.TOL:g})")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        meta = {"compiler": compiler, "numpy": np.__version__, "python": sys.version.split()[0],
                "tolerance": R.TOL, "rel_floor_db": R.REL_FLOOR_DB}
        (args.out / "layer1_host.json").write_text(json.dumps({"meta": meta, "results": results}, indent=1))
        with open(args.out / "layer1_host.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["case", "frames", "mag_norm_err", "power_norm_err", "mag_bin_rel_err",
                        "power_bin_rel_err", "mag_max_abs", "physics_checks_passed", "pass"])
            for r in results:
                w.writerow([r["case"], r.get("frames"), r.get("mag_norm_err"), r.get("power_norm_err"),
                            r.get("mag_bin_rel_err"), r.get("power_bin_rel_err"), r.get("mag_max_abs"),
                            f"{sum(c['pass'] for c in r['checks'])}/{len(r['checks'])}", r["overall_pass"]])
        np.savez_compressed(args.out / "layer1_errors.npz", **{k: v.astype(np.float32) for k, v in errors.items()})
        print(f"wrote {args.out / 'layer1_host.json'}, .csv and layer1_errors.npz")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
