#!/usr/bin/env python3
"""Mel layer 1: mel.c (with stft.c) compiled for the PC against a float64 librosa/NumPy reference.

Criteria: tests/mel_reference.py (W1, W2, M1, L1, E1-E3, Z1, Z2, P*, R1, C1, B1).

    .venv\\Scripts\\python firmware\\tests\\test_mel.py
    .venv\\Scripts\\python firmware\\tests\\test_mel.py --out firmware\\validation

Needs numpy, librosa and a host C compiler (gcc/cc/clang on PATH, e.g. MSYS2 UCRT64).
"""
import argparse
import json
import math
import pathlib
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mel_reference as M   # noqa: E402
import stft_reference as R  # noqa: E402
from test_stft import CAPTURES, CM7, ROOT, load_capture  # noqa: E402

NM = M.N_MELS
HOST_CASES = [0, 2, 4, 5, 6, 1, 3, 7]          # the five asked for first, then the other board signals


def build(work):
    compiler = next((shutil.which(c) for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if compiler is None:
        raise SystemExit("A host C compiler is required (gcc, cc or clang on PATH).")
    exe = work / "mel_host"
    subprocess.run([compiler, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(CM7 / "Inc"),
                    str(CM7 / "Src" / "stft.c"), str(CM7 / "Src" / "mel.c"), str(HERE / "mel_host.c"),
                    "-lm", "-o", str(exe)], check=True)
    version = subprocess.run([compiler, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    return exe, version


def c_weights(exe, work):
    out = work / "w.f32"
    subprocess.run([str(exe), "weights", str(out)], check=True)
    return np.fromfile(out, dtype="<f4").reshape(NM, R.BINS)


def c_stage(exe, work, power32, beta=M.BETA):
    inp, out = work / "p.f32", work / "m.f32"
    np.asarray(power32, dtype="<f4").tofile(inp)
    r = subprocess.run([str(exe), "power", str(inp), str(out), repr(float(beta))], capture_output=True)
    if r.returncode:
        return None
    v = np.fromfile(out, dtype="<f4").reshape(-1, 2, NM)
    return v[:, 0], v[:, 1]


def c_pipeline(exe, work, pcm, beta=M.BETA, chunk=512):
    inp, out = work / "pcm.raw", work / "o.f32"
    np.asarray(pcm, dtype="<i2").tofile(inp)
    subprocess.run([str(exe), "pcm", str(inp), str(out), repr(float(beta)), str(chunk)], check=True)
    v = np.fromfile(out, dtype="<f4").reshape(-1, R.BINS + 2 * NM)
    return v[:, :R.BINS], v[:, R.BINS:R.BINS + NM], v[:, R.BINS + NM:]


def scale_order_equal(power32):
    """float32, sequential like mel.c: sum(w*P)*2^-30 == sum(w*(P*2^-30)) bit for bit?"""
    w = M.filters(np.float32)
    s = np.float32(M.SCALE)
    a = np.zeros(power32.shape[:1] + (NM,), np.float32)
    b = np.zeros_like(a)
    ps = (power32 * s).astype(np.float32)
    for m in range(NM):
        nz = np.flatnonzero(w[m])
        for k in range(nz[0], nz[-1] + 1):
            a[:, m] = (a[:, m] + w[m, k] * power32[:, k]).astype(np.float32)
            b[:, m] = (b[:, m] + w[m, k] * ps[:, k]).astype(np.float32)
    a = (a * s).astype(np.float32)
    return bool((a == b).all())


def check(name, expected, measured, ok):
    return {"check": name, "expected": expected, "measured": measured, "pass": bool(ok)}


def main():
    ap = argparse.ArgumentParser(description="Mel layer 1: host C mel stage vs float64 reference")
    ap.add_argument("--out", type=pathlib.Path, help="folder for mel_layer1_host.json and raw data")
    args = ap.parse_args()
    import librosa

    results, filt_checks, raw = [], [], {}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        exe, compiler = build(work)

        # ---- filterbank ----
        wc = c_weights(exe, work)
        w32, w64 = M.filters(np.float32), M.filters(np.float64)
        ndiff = int((wc.view(np.uint32) != w32.view(np.uint32)).sum())
        filt_checks.append(check("W1 C table (dense) == librosa float32 filterbank", "0 entries differ",
                                 f"{ndiff} differ", ndiff == 0))
        # informative, added after the first run: W1 failed only on the sign of a zero
        diffs = [(int(m), int(k), float(w32[m, k])) for m, k in np.argwhere(wc.view(np.uint32) != w32.view(np.uint32))]
        filt_checks.append(check("W1' (informative) C table == librosa float32 by value (-0.0 == +0.0)",
                                 "0 entries differ", f"{int((wc != w32).sum())} differ; bit differences at "
                                 f"(filter, bin, librosa value) {diffs[:4]}", (wc == w32).all()) | {"informative": True})
        same_nz = bool(((w32 != 0) == (w64 != 0)).all())
        rel = np.abs(w32.astype(np.float64) - w64)[w64 != 0] / w64[w64 != 0]
        filt_checks.append(check("W2 librosa float32 vs float64 filterbank", f"same non-zeros, rel. diff <= 2^-24 ({M.TOL_W2:.2e})",
                                 f"same non-zeros: {same_nz}, max rel. diff {rel.max():.2e}",
                                 same_nz and rel.max() <= M.TOL_W2))
        nnz = int((wc != 0).sum())
        filt_checks.append(check("table size", "info", f"{nnz} weights ({4 * nnz} B) + 3 x 128 uint16 (768 B)", True))
        print("filterbank:")
        for c in filt_checks:
            print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: {c['measured']}")

        # ---- signals ----
        signals = [(f"{c}: {R.CASES[c]}", c, R.generate(c)) for c in HOST_CASES]
        signals += [(f"mic capture {p.stem} (ch0)", None, load_capture(p)) for p in CAPTURES]
        for label, case, pcm in signals:
            power32, mel, logm = c_pipeline(exe, work, pcm)
            ref_power, ref_mel, ref_log = M.reference(pcm)
            st_ref_mel, st_ref_log = M.mel_from_power(power32.astype(np.float64))
            st = M.compare_stage(mel, logm, st_ref_mel, st_ref_log)
            e2e = M.compare_e2e(mel, logm, ref_mel, ref_log)
            checks = [R.frame_count_check(mel.shape[0], len(pcm))]
            if case == 0:
                checks.append(M.silence_check(mel, logm))
            if case is not None:
                checks += M.physics(case, mel)
                checks += M.tone_exact(case, mel)
            # R1: the training recipe of FEATURE_SPEC.md
            r_mel, r_log = M.librosa_recipe(pcm)
            n = min(len(r_mel), len(ref_mel))
            r1 = M.compare_e2e(r_mel[:n], r_log[:n], ref_mel[:n], ref_log[:n])
            r1_ok = r1["mel_band_rel_err"] <= M.TOL_R1 and r1["log_abs_err"] <= M.TOL_R1 and len(r_mel) == len(ref_mel)
            checks.append(check("R1 librosa recipe (FEATURE_SPEC) vs reference",
                                f"{len(ref_mel)} frames, band rel. err <= 1e-5, |ln| err <= 1e-5",
                                f"{len(r_mel)} frames, {r1['mel_band_rel_err']:.1e}, {r1['log_abs_err']:.1e}", r1_ok))
            # C1: push size
            if case in (5, 7) or case is None:
                for chunk in (1, 7, 16):
                    _, m2, l2 = c_pipeline(exe, work, pcm, chunk=chunk)
                    same = m2.shape == mel.shape and (m2.view(np.uint32) == mel.view(np.uint32)).all() and \
                        (l2.view(np.uint32) == logm.view(np.uint32)).all()
                    checks.append(check(f"C1 push size {chunk} gives identical output to 512", "bit-identical",
                                        "bit-identical" if same else "differs", same))
            checks.append(check("scale 2^-30 after the sum == before (float32, sequential)", "bit-identical",
                                "bit-identical" if scale_order_equal(power32) else "differs", scale_order_equal(power32)))
            ok = st["pass"] and e2e["pass"] and all(c["pass"] for c in checks if not c.get("informative"))
            results.append({"case": label, "samples": int(len(pcm)), "stage": st, "e2e": e2e, "checks": checks,
                            "log_mel_range": [float(logm.min()), float(logm.max())],
                            "mel_max": float(mel.max()), "overall_pass": ok})
            key = label.split(":")[0].replace(" ", "_")
            raw[f"{key}_mel"], raw[f"{key}_log"] = mel, logm
            raw[f"{key}_e2e_rel"] = np.where(ref_mel > 0, np.abs(mel - ref_mel) / np.where(ref_mel > 0, ref_mel, 1), 0).max(axis=0)
            raw[f"{key}_ref_mel_max"] = ref_mel.max(axis=0)
            print(f"{'PASS' if ok else 'FAIL'}  {label}: stage rel {st['mel_rel_err']:.2e} log {st['log_abs_err']:.2e} | "
                  f"e2e norm {e2e['mel_norm_err']:.2e} band rel {e2e['mel_band_rel_err']:.2e} log {e2e['log_abs_err']:.2e} | "
                  f"ln range [{logm.min():.4g}, {logm.max():.4g}]")
            for c in checks:
                if not c["pass"] or c["check"].startswith(("P'", "1000", "500", "3000", "two", "noise", "peak", "silence")):
                    print(f"     {'ok ' if c['pass'] else 'BAD'} {c['check']}: expected {c['expected']}, got {c['measured']}")

        # ---- B1: beta ----
        beta_checks = []
        _, p5 = R.reference(R.generate(5))
        power5 = c_pipeline(exe, work, R.generate(5))[0]
        for beta in (0.5, 1e-3):
            m_b, l_b = c_stage(exe, work, power5, beta)
            rm, rl = M.mel_from_power(power5.astype(np.float64), beta)
            st = M.compare_stage(m_b, l_b, rm, rl, beta)
            beta_checks.append(check(f"B1 beta = {beta:g}: M1, L1, Z1", "pass",
                                     f"rel {st['mel_rel_err']:.1e}, log {st['log_abs_err']:.1e}", st["pass"]))
            m_s, l_s = c_stage(exe, work, np.zeros((2, R.BINS), np.float32), beta)
            beta_checks.append(M.silence_check(m_s, l_s, beta) | {"check": f"B1 beta = {beta:g}: silence gives ln(beta) exactly"})
        for beta in (0.0, -1.0, float("nan")):
            rejected = c_stage(exe, work, power5[:1], beta) is None
            beta_checks.append(check(f"B1 beta = {beta:g} rejected by MEL_Init", "rejected",
                                     "rejected" if rejected else "accepted", rejected))
        print("beta:")
        for c in beta_checks:
            print(f"   {'ok ' if c['pass'] else 'BAD'} {c['check']}: {c['measured']}")

    all_ok = all(c["pass"] for c in filt_checks + beta_checks if not c.get("informative")) and all(r["overall_pass"] for r in results)
    print(f"\nMel layer 1: {sum(r['overall_pass'] for r in results)} of {len(results)} signals pass, "
          f"filterbank {'ok' if all(c['pass'] for c in filt_checks if not c.get('informative')) else 'FAIL'}, "
          f"beta {'ok' if all(c['pass'] for c in beta_checks) else 'FAIL'} -> {'PASS' if all_ok else 'FAIL'}")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        meta = {"compiler": compiler, "numpy": np.__version__, "librosa": librosa.__version__,
                "python": sys.version.split()[0], "beta": M.BETA}
        (args.out / "mel_layer1_host.json").write_text(json.dumps(
            {"meta": meta, "filterbank_checks": filt_checks, "beta_checks": beta_checks, "results": results,
             "overall_pass": all_ok}, indent=1, default=float))
        (args.out / "raw").mkdir(exist_ok=True)
        np.savez_compressed(args.out / "raw" / "mel_layer1_host.npz", **raw)
        print(f"wrote {args.out / 'mel_layer1_host.json'} and raw/mel_layer1_host.npz")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
