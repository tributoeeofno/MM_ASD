#!/usr/bin/env python3
"""Compare the embedded C STFT implementation with a NumPy reference.

Requires NumPy and a host C compiler (cc, gcc, or clang). Optional microphone
input is a raw little-endian signed 16-bit mono PCM file at 16 kHz.
"""

import argparse
import math
import pathlib
import shutil
import subprocess
import tempfile
from typing import Optional

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
N = 1024
HOP = 512
RATE = 16000


def reference(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    window = np.hanning(N).astype(np.float64)
    frames = [samples[start:start + N].astype(np.float64) * window
              for start in range(0, len(samples) - N + 1, HOP)]
    if not frames:
        empty = np.empty((0, N // 2 + 1), dtype=np.float64)
        return empty, empty
    magnitude = np.abs(np.fft.rfft(np.stack(frames), n=N, axis=1))
    return magnitude, magnitude ** 2


def run_embedded(host_exe: pathlib.Path, samples: np.ndarray,
                 work: pathlib.Path) -> np.ndarray:
    pcm_path = work / "input.raw"
    output_path = work / "output.raw"
    samples.astype("<i2").tofile(pcm_path)
    subprocess.run([str(host_exe), str(pcm_path), str(output_path)], check=True)
    values = np.fromfile(output_path, dtype="<f4")
    bins_per_frame = 2 * (N // 2 + 1)
    if values.size % bins_per_frame:
        raise RuntimeError("C output is not a whole number of magnitude/power frames")
    return values.reshape(-1, 2, N // 2 + 1).astype(np.float64)


def report(name: str, samples: np.ndarray, host_exe: pathlib.Path,
           work: pathlib.Path, expected_bin: Optional[int] = None) -> None:
    actual = run_embedded(host_exe, samples, work)
    expected_mag, expected_power = reference(samples)
    expected = np.stack((expected_mag, expected_power), axis=1)
    if actual.shape != expected.shape:
        raise AssertionError(f"{name}: frame shape {actual.shape} != {expected.shape}")
    for index, spectrum_name in enumerate(("magnitude", "power")):
        delta = np.abs(actual[:, index, :] - expected[:, index, :])
        max_abs = float(delta.max()) if delta.size else 0.0
        scale = float(expected[:, index, :].max()) if expected.size else 0.0
        significant = expected[:, index, :] > max(scale * 1e-6, 1e-12)
        max_rel = (float((delta[significant] / expected[:, index, :][significant]).max())
                   if significant.any() else 0.0)
        print(f"{name} {spectrum_name}: {actual.shape[0]} frame(s), "
              f"max_abs={max_abs:.8g}, max_rel_significant={max_rel:.8g}")
        if not np.allclose(actual[:, index, :], expected[:, index, :],
                           rtol=5e-5, atol=0.05):
            raise AssertionError(f"{name} {spectrum_name}: embedded C differs from NumPy")
    if expected_bin is not None and actual.shape[0]:
        dominant = int(np.argmax(actual[0, 0]))
        frequency = dominant * RATE / N
        expected_frequency = expected_bin * RATE / N
        print(f"  dominant bin={dominant} ({frequency:.3f} Hz), "
              f"expected bin={expected_bin} ({expected_frequency:.3f} Hz)")
        if dominant != expected_bin:
            raise AssertionError(f"{name}: dominant bin {dominant} != {expected_bin}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--recording", type=pathlib.Path,
                        help="optional raw s16le mono microphone recording at 16 kHz")
    args = parser.parse_args()
    compiler = next((shutil.which(candidate) for candidate in ("cc", "gcc", "clang")
                     if shutil.which(candidate)), None)
    if compiler is None:
        raise SystemExit("A host C compiler is required (cc, gcc, or clang).")

    with tempfile.TemporaryDirectory(prefix="stft-check-") as temporary:
        work = pathlib.Path(temporary)
        host_exe = work / "stft_host"
        subprocess.run([
            compiler, "-std=c99", "-O2", "-Wall", "-Wextra",
            "-I", str(ROOT / "Projects" / "STM32H747I-DISCO" / "Examples" / "BSP" / "CM7" / "Inc"),
            str(ROOT / "Projects" / "STM32H747I-DISCO" / "Examples" / "BSP" / "CM7" / "Src" / "stft.c"),
            str(ROOT / "tests" / "stft_host.c"), "-lm", "-o", str(host_exe),
        ], check=True)

        silence = np.zeros(3 * N, dtype=np.int16)
        report("silence", silence, host_exe, work)

        t = np.arange(4 * N, dtype=np.float64)
        sine = np.rint(12000 * np.sin(2 * math.pi * 64 * t / N)).astype(np.int16)
        report("single 1000 Hz sine", sine, host_exe, work, expected_bin=64)

        multi = np.rint(8000 * np.sin(2 * math.pi * 40 * t / N) +
                        6000 * np.sin(2 * math.pi * 111 * t / N)).astype(np.int16)
        report("two-tone sine", multi, host_exe, work)

        if args.recording:
            recording = np.fromfile(args.recording, dtype="<i2")
            if recording.size < N:
                raise SystemExit("Recording must contain at least 1024 mono samples.")
            report(f"microphone recording ({args.recording.name})", recording,
                   host_exe, work)
        else:
            print("microphone recording: skipped (provide --recording raw_mono_s16le.raw)")


if __name__ == "__main__":
    main()
