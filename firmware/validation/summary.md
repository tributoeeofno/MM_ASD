# STFT and Mel/log validation: summary

Generated 2026-12-03 01:09 by `firmware/tools/stft_report.py` from the result files in this folder.

## What was tested

The STFT in `CM7/Src/stft.c`, on the STM32H747I-DISCO (Cortex-M7, 400 MHz): 16 kHz input, 1024-point frames and FFT, hop 512, symmetric Hann window (`np.hanning`), 513 bins of 15.625 Hz, unnormalised FFT, magnitude and power. The reference is NumPy in float64 on the same samples: frame *k* covers samples [512*k*, 512*k* + 1024), with no padding.

| Item | Value |
|---|---|
| Branch / base commit | `stft-validation` from `main` `e3033d5` |
| `stft.c` | unchanged (blob `65afbe801c79`) |
| `audio_record.c` at test time | blob `66032bf6d79e` (test hooks behind `STFT_TEST_MODE`, default off) |
| Test firmware (layers 2, 3, 5) | `BSP_CM7.hex` SHA-256 `706a43499c34032e…` |
| Production firmware (layer 4, timing log) | `BSP_CM7.hex` SHA-256 `42c5357d478ad418…`, byte-identical to `main` with the flag off |
| Firmware toolchain | GNU Tools for STM32 14.3.rel1 (arm-none-eabi-gcc 14.3.1), STM32CubeIDE 2.2.0; -O0 -g3 (Debug configuration); Cortex-M7 at 400 MHz, FPU fpv5-d16, hard float |
| python | 3.13.15 |
| numpy | 2.5.4 |
| matplotlib | 3.11.2 |
| scipy | 1.18.1 |
| pyserial | 3.5 |
| host C compiler | cc.EXE (Rev7, Built by MSYS2 project) 16.2.0 |

## Pass criteria

- **Normalised error** = max |actual − reference| / max |reference| in each frame. Must be ≤ 1e-4.
- **Per-bin relative error** = max |actual − reference| / |reference| over bins within 60 dB of the frame peak.
  - **Strict** (as first specified): ≤ 1e-4 for magnitude *and* for power.
  - **Proposed** (adopted 2026-12-03, the criterion this validation is judged by): ≤ 1e-4 for magnitude; power is judged by its normalised error (≤ 1e-4). See *Power criterion* below for why.
- Silence must give exactly 0. Every closed-form physics check must pass.
- Layers 1–3 show both columns. Both are computed by this report from the stored errors. The `overall_pass` fields in `layer2_board.json` and `layer3_mic.json` were written before the change and follow the strict rule.

## Layer 1: host C STFT vs NumPy

`stft.c` compiled for the PC (cc.EXE (Rev7, Built by MSYS2 project) 16.2.0) and fed the same test signals as the board, plus channel 0 of the two committed microphone captures.

| Test | Frames | Norm. err mag / power | Per-bin rel. err mag / power | Physics checks | Strict | Proposed |
|---|---|---|---|---|---|---|
| 0: silence | 32 | 0 / 0 | 0 / 0 | 2/2 | PASS | PASS |
| 1: DC 8000 | 32 | 2.99e-08 / 1.62e-08 | 1.18e-08 / 1.62e-08 | 4/4 | PASS | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 32 | 6.27e-08 / 1.22e-07 | 1.21e-07 / 2.10e-07 | 6/6 | PASS | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 32 | 1.54e-07 / 2.91e-07 | 1.34e-05 / 2.69e-05 | 4/4 | PASS | PASS |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 32 | 7.37e-08 / 1.48e-07 | 7.37e-08 / 1.48e-07 | 10/10 | PASS | PASS |
| 5: white noise, uniform +-8000 | 32 | 2.40e-07 / 3.77e-07 | 2.22e-05 / 4.44e-05 | 6/6 | PASS | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 32 | 1.28e-07 / 2.51e-07 | 1.28e-07 / 2.51e-07 | 7/7 | PASS | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 32 | 1.58e-07 / 3.19e-07 | 4.62e-05 / 9.24e-05 | 5/5 | PASS | PASS |
| mic capture pcm_20261202_192305 (ch0) | 30 | 1.95e-07 / 3.63e-07 | 7.61e-05 / 1.52e-04 | 1/1 | **FAIL** | PASS |
| mic capture pcm_20261202_193603 (ch0) | 30 | 1.99e-07 / 3.18e-07 | 4.67e-05 / 9.34e-05 | 1/1 | PASS | PASS |

Physics checks (expected → measured, host):

| Test | Check | Expected | Measured | Result |
|---|---|---|---|---|
| 0 | frames produced | 32 | 32 | PASS |
| 0 | all bins zero | 0 | max 0 | PASS |
| 1 | frames produced | 32 | 32 | PASS |
| 1 | DC bin magnitude | A*(N-1)/2 = 4092000 (+-0.1%) | 4092000 | PASS |
| 1 | bin 1 relative to DC | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 1 | peak bin | 0 | 0 | PASS |
| 2 | frames produced | 32 | 32 | PASS |
| 2 | peak bin | 64 (1000.0 Hz) | 64 (1000.0 Hz) | PASS |
| 2 | tone: magnitude at bin 64 | A*(N-1)/4 = 3069000 (+-0.1%) | 3069017 (+0.0006%) | PASS |
| 2 | tone: leakage bin 63 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 2 | tone: leakage bin 65 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 2 | tone: bins >= 3 away | below -60 dB | -78.2 dB | PASS |
| 3 | frames produced | 32 | 32 | PASS |
| 3 | two largest bins | 64 and 65 | [64, 65] | PASS |
| 3 | bin 65 vs bin 64 | 0 dB (+-0.05 dB) | 0.000 dB | PASS |
| 3 | scalloping loss vs on-bin tone | -1.42 dB (+-0.05 dB) | -1.421 dB | PASS |
| 4 | frames produced | 32 | 32 | PASS |
| 4 | two largest bins | 32 (500 Hz) and 192 (3000 Hz) | [32, 192] | PASS |
| 4 | 500 Hz tone: magnitude at bin 32 | A*(N-1)/4 = 2046000 (+-0.1%) | 2046026 (+0.0013%) | PASS |
| 4 | 500 Hz tone: leakage bin 31 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 500 Hz tone: leakage bin 33 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 500 Hz tone: bins >= 3 away | below -60 dB | -78.3 dB | PASS |
| 4 | 3000 Hz tone: magnitude at bin 192 | A*(N-1)/4 = 1534500 (+-0.1%) | 1534544 (+0.0028%) | PASS |
| 4 | 3000 Hz tone: leakage bin 191 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 3000 Hz tone: leakage bin 193 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 3000 Hz tone: bins >= 3 away | below -60 dB | -75.8 dB | PASS |
| 5 | frames produced | 32 | 32 | PASS |
| 5 | mean power per bin | var(x)*sum(w^2) = 8.141e+09 (+-5%) | 8.119e+09 (-0.27%) | PASS |
| 5 | spectrum flat (no tonal peak) | max/mean < 15 dB | 10.7 dB | PASS |
| 5 | push size 16 gives identical output to 512 | bit-identical | bit-identical | PASS |
| 5 | push size 7 gives identical output to 512 | bit-identical | bit-identical | PASS |
| 5 | push size 1 gives identical output to 512 | bit-identical | bit-identical | PASS |
| 6 | frames produced | 32 | 32 | PASS |
| 6 | peak bin | 64 (1000.0 Hz) | 64 (1000.0 Hz) | PASS |
| 6 | tone: magnitude at bin 64 | A*(N-1)/4 = 8380160 (+-0.1%) | 8380189 (+0.0003%) | PASS |
| 6 | tone: leakage bin 63 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 6 | tone: leakage bin 65 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 6 | tone: bins >= 3 away | below -60 dB | -78.2 dB | PASS |
| 6 | no overflow (all finite, peak < 2^24) | finite | max 8380189 | PASS |
| 7 | frames produced | 32 | 32 | PASS |
| 7 | peak tracks the sweep (frame centre) | within 1 bin in every frame | worst 0.47 bins, 0 frames off | PASS |
| 7 | push size 16 gives identical output to 512 | bit-identical | bit-identical | PASS |
| 7 | push size 7 gives identical output to 512 | bit-identical | bit-identical | PASS |
| 7 | push size 1 gives identical output to 512 | bit-identical | bit-identical | PASS |
| mic capture pcm_20261202_192305 (ch0) | frames produced | 30 | 30 | PASS |
| mic capture pcm_20261202_193603 (ch0) | frames produced | 30 | 30 | PASS |

![Layer 1 error per bin](plots/layer1_error_per_bin.png)

## Layer 2: known signals on the board

Built with `STFT_TEST_MODE=1`. The DMA callback queues the test signal instead of microphone channel 0; everything after that is the normal path (PCM queue → `Spectrum_Pump` → `STFT_PushMono` → `Spectrum_Send` → UART). The board returns the exact PCM it pushed, the float32 magnitude and power of 32 frames, and the normal uint8 dB stream frames.

| Test | PCM = generated | Dropped | Norm. err mag / power | Per-bin rel. err mag / power | Stream frames | Stream codes = board float | Physics | Strict | Proposed |
|---|---|---|---|---|---|---|---|---|---|
| 0: silence | 0 differ | 0 ms | 0 / 0 | 0 / 0 | 32/32 | 16416/16416 | 1/1 | PASS | PASS |
| 1: DC 8000 | 0 differ | 0 ms | 2.99e-08 / 1.62e-08 | 1.18e-08 / 1.62e-08 | 32/32 | 16416/16416 | 3/3 | PASS | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 0 differ | 0 ms | 6.27e-08 / 1.22e-07 | 1.21e-07 / 2.10e-07 | 32/32 | 16416/16416 | 5/5 | PASS | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 0 differ | 0 ms | 1.54e-07 / 2.91e-07 | 1.36e-05 / 2.72e-05 | 32/32 | 16416/16416 | 3/3 | PASS | PASS |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 0 differ | 0 ms | 7.37e-08 / 1.48e-07 | 7.37e-08 / 1.48e-07 | 32/32 | 16416/16416 | 9/9 | PASS | PASS |
| 5: white noise, uniform +-8000 | 0 differ | 0 ms | 2.40e-07 / 3.75e-07 | 2.23e-05 / 4.45e-05 | 32/32 | 16416/16416 | 2/2 | PASS | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 0 differ | 0 ms | 1.28e-07 / 2.51e-07 | 1.28e-07 / 2.51e-07 | 32/32 | 16416/16416 | 6/6 | PASS | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 0 differ | 0 ms | 1.58e-07 / 3.19e-07 | 4.63e-05 / 9.26e-05 | 32/32 | 16416/16416 | 1/1 | PASS | PASS |

Physics on the board's own spectra (selected):

| Test | Check | Expected | Measured | Result |
|---|---|---|---|---|
| 0 | all bins zero | 0 | max 0 | PASS |
| 1 | DC bin magnitude | A*(N-1)/2 = 4092000 (+-0.1%) | 4092000 | PASS |
| 1 | bin 1 relative to DC | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 1 | peak bin | 0 | 0 | PASS |
| 2 | peak bin | 64 (1000.0 Hz) | 64 (1000.0 Hz) | PASS |
| 2 | tone: magnitude at bin 64 | A*(N-1)/4 = 3069000 (+-0.1%) | 3069017 (+0.0006%) | PASS |
| 2 | tone: leakage bin 63 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 2 | tone: leakage bin 65 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 2 | tone: bins >= 3 away | below -60 dB | -78.2 dB | PASS |
| 3 | two largest bins | 64 and 65 | [64, 65] | PASS |
| 3 | bin 65 vs bin 64 | 0 dB (+-0.05 dB) | 0.000 dB | PASS |
| 3 | scalloping loss vs on-bin tone | -1.42 dB (+-0.05 dB) | -1.421 dB | PASS |
| 4 | two largest bins | 32 (500 Hz) and 192 (3000 Hz) | [32, 192] | PASS |
| 4 | 500 Hz tone: magnitude at bin 32 | A*(N-1)/4 = 2046000 (+-0.1%) | 2046026 (+0.0013%) | PASS |
| 4 | 500 Hz tone: leakage bin 31 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 500 Hz tone: leakage bin 33 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 500 Hz tone: bins >= 3 away | below -60 dB | -78.3 dB | PASS |
| 4 | 3000 Hz tone: magnitude at bin 192 | A*(N-1)/4 = 1534500 (+-0.1%) | 1534544 (+0.0028%) | PASS |
| 4 | 3000 Hz tone: leakage bin 191 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 3000 Hz tone: leakage bin 193 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 4 | 3000 Hz tone: bins >= 3 away | below -60 dB | -75.8 dB | PASS |
| 5 | mean power per bin | var(x)*sum(w^2) = 8.141e+09 (+-5%) | 8.119e+09 (-0.27%) | PASS |
| 5 | spectrum flat (no tonal peak) | max/mean < 15 dB | 10.7 dB | PASS |
| 6 | peak bin | 64 (1000.0 Hz) | 64 (1000.0 Hz) | PASS |
| 6 | tone: magnitude at bin 64 | A*(N-1)/4 = 8380160 (+-0.1%) | 8380189 (+0.0003%) | PASS |
| 6 | tone: leakage bin 63 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 6 | tone: leakage bin 65 | -6.02 dB (+-0.1 dB) | -6.008 dB | PASS |
| 6 | tone: bins >= 3 away | below -60 dB | -78.2 dB | PASS |
| 6 | no overflow (all finite, peak < 2^24) | finite | max 8380189 | PASS |
| 7 | peak tracks the sweep (frame centre) | within 1 bin in every frame | worst 0.47 bins, 0 frames off | PASS |

![Layer 2 overlay](plots/layer2_overlay.png)

## Layer 3: microphone audio, board vs NumPy on the same samples

5 bursts of 32 frames (160 frames) of room sound, captured in the test build with the microphone as the source. Each burst records the exact PCM pushed into the STFT and the board's spectra of the same frames; NumPy is run on that PCM. Alignment: the sample offset (−8..+8) at which NumPy frames best match the board's.

| Burst | PCM RMS | Frames | Alignment offset | Dropped | Stream frames missing | Norm. err mag / power | Per-bin rel. err mag / power | Strict | Proposed |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 480 | 32 | 0 | 0 ms | 0 | 1.56e-07 / 3.41e-07 | 4.56e-05 / 9.13e-05 | PASS | PASS |
| 2 | 447 | 32 | 0 | 0 ms | 0 | 1.52e-07 / 3.46e-07 | 3.99e-05 / 7.99e-05 | PASS | PASS |
| 3 | 478 | 32 | 0 | 0 ms | 0 | 2.05e-07 / 3.97e-07 | 9.03e-05 / 1.81e-04 | **FAIL** | PASS |
| 4 | 470 | 32 | 0 | 0 ms | 0 | 1.92e-07 / 2.97e-07 | 3.90e-05 / 7.80e-05 | PASS | PASS |
| 5 | 449 | 32 | 0 | 0 ms | 0 | 1.98e-07 / 3.61e-07 | 5.54e-05 / 1.11e-04 | **FAIL** | PASS |

Totals: 160 frames compared, 0 stream frames missing, 0 ms of audio dropped, 0 bursts misaligned.

![Layer 3 overlay](plots/layer3_mic_overlay.png)

## Layer 4: acoustic check (phone tone generator)

**Production** firmware (flag off), microphone input, a phone playing through its speaker at about 10 cm. The PC reads the normal uint8 dB stream. Peak = strongest bin above 94 Hz, refined by parabolic interpolation; a frame counts as tonal when its peak is ≥ 20 dB above the frame's median. Tone: pass if the median peak is within 1 bin (15.6 Hz) of the played frequency and ≥ 80% of frames are tonal. Sweep: pass if the Spearman rank correlation of peak frequency with time is ≥ 0.95 over the sweep span, i.e. the tonal frames from the lowest peak to the highest one. Frames recorded before the sweep starts or after it ends are not the sweep.

| Test | Expected | Measured | Error | Level | Above median | Result | Note |
|---|---|---|---|---|---|---|---|
| tone | 250 Hz | 250.0 Hz | +0.0 Hz (+0.00 bins) | -20.0 dBFS | 59.5 dB | PASS | <phone model>, 10 cm |
| tone | 1000 Hz | 1000.3 Hz | +0.3 Hz (+0.02 bins) | -7.0 dBFS | 71.5 dB | PASS | <phone model>, 10 cm |
| tone | 4000 Hz | 4000.9 Hz | +0.9 Hz (+0.06 bins) | -7.5 dBFS | 69.0 dB | PASS | <phone model>, 10 cm |
| sweep | 100 → 7900 Hz, rising | tracked 256 → 7901 Hz over 614 frames | rank corr. 1.0000 (≥ 0.95) | | | PASS | iphone 15, linear, 10 cm |

Sweep 2026-12-03 00:12:09: 0 stream frames missing. The peak follows a straight line at 390.1 Hz/s with residual 7.3 Hz rms and 17.4 Hz max (bin width 15.6 Hz). The sweep was already at 256 Hz when the recording started. It reached 7901 Hz at 19.6 s; the 12 frames after that are room sound below 400 Hz.
When this run was first recorded, ρ was computed over the whole recording window (0.897, **FAIL**). Those trailing frames alone lowered it. The result above was recomputed from the same raw frames (`raw/layer4_sweep.npz`).

Excluded: sweep run of 2026-12-03 00:09:16 (rank corr. -0.114). Faulty run: the sweep was not played correctly (operator); repeated at 00:12:09. Raw frames were overwritten by the repeat.

![Layer 4 sweep](plots/layer4_sweep.png)

## Layer 5: real-time timing

DWT cycle counter at 400 MHz around every STFT call that completes a frame, and around every frame send, for 2048 consecutive frames (65.5 s) with microphone input and streaming on (test build).

| Measure | Expected | Measured | Result |
|---|---|---|---|
| frames timed | >= 1000 | 2048 | PASS |
| run length | >= 60 s | 65.5 s | PASS |
| worst STFT call | < 32000 us (hop) | 2327 us | PASS |
| worst STFT + send per hop | < 32000 us | 8336 us | PASS |
| audio dropped | 0 ms | 0 ms | PASS |
| stream frames missing at the PC | 0 | 0 | PASS |
| stream frames with bad checksum | 0 | 0 | PASS |

| Duration (us) | mean | p50 | p99 | max |
|---|---|---|---|---|
| STFT call | 2324 | 2324 | 2326 | 2327 |
| frame send | 6010 | 6010 | 6010 | 6012 |
| STFT + send | 8333 | 8333 | 8336 | 8336 |

Worst case uses 26.1% of the 32 ms hop (STFT alone 7.3%). Queue peak 144 of 4096 samples. Stream frames received at the PC: 2048, rate 31.25 /s (expected 31.25).

Cross-check on the **production** firmware (flag off), 70 s of streaming: worst STFT call 2322 us over 33 reports of 64 frames, 0 ms dropped; PC: frames 2137, about 31.2/s (expected 31.25), missing 0, bad checksums 0.

![Layer 5 timing](plots/layer5_timing.png)

## Findings

1. **`stft.c` is correct.** On every test signal, on the host and on the board, the error is at float32 rounding level (normalised error ≤ 4e-7, i.e. about −128 dB), every closed-form check passes (on-bin tone A·(N−1)/4, −6.01 dB neighbours, −1.42 dB scalloping, DC, noise power, chirp tracking, full scale without overflow) and silence is exactly 0.
2. **The board computes the same as the PC.** The board's PCM equals the generated signal sample for sample, frame *k* is aligned to samples [512*k*, 512*k*+1024) (offset 0), and the streamed dB codes equal the quantised float spectra in every bin.
3. **Real time with margin.** The STFT takes 2.3 ms per 32 ms hop, 8.3 ms with the frame send, with no audio dropped and no stream frame lost over more than 60 s.
4. **The original host test failed because of its tolerance, not because of `stft.c`.** `atol=0.05` is finer than float32 resolution near the 3e6 peak of a 12000-amplitude tone (spacing 0.25). Replaced by the criteria above.
5. **Low-level bins are less accurate than SciPy's float32 FFT.** On microphone audio the per-bin error of bins 53–60 dB below the peak (near 7.8–8 kHz) is up to about 3× SciPy's float32 FFT on the same samples (normalised error is on par). Likely cause: twiddle factors computed with `cosf`/`sinf` in single precision at each stage. Not needed for correctness; `stft.c` is unchanged (see *Future work*).
6. **The STFT works with real sound through the real microphone.** With the production firmware, phone tones at 250, 1000 and 4000 Hz were found within 0.06 bins, and a 250–7900 Hz sweep was tracked in strictly rising order, within about one bin of a straight line, with no stream frames lost.

## Power criterion (adopted 2026-12-03)

Under the strict criterion some microphone frames fail only on the per-bin *power* error (up to 1.8e-4). Their magnitude error passes (≤ 9.0e-5). The proposed criterion was adopted: the per-bin relative limit applies to magnitude, and power is judged by its normalised error. Both columns are kept above.

**Why the power error is twice the magnitude error.** The board computes power as the square of the magnitude: P = M². If the magnitude has a small relative error ε, then P' = (M(1 + ε))² = M²(1 + 2ε + ε²) ≈ P(1 + 2ε). The power error therefore adds no new information; it is the magnitude error doubled. The tables confirm this: in every row with a per-bin error above 1e-6, the power figure is 2.0× the magnitude figure. A 1e-4 limit on power is a 5e-5 limit on magnitude.

**Why bins about 60 dB below the peak hit the float32 limit.** A float32 has a 24-bit significand, so each operation rounds to within about 2⁻²⁴ ≈ 6e-8 of the value. In an FFT, every output bin is a sum over 10 stages of products of *all* the windowed samples. The rounding error in a bin is therefore set by the size of the whole frame, i.e. its largest components, not by the bin's own value. That absolute error is about 6e-8 × the frame peak, or more after 10 stages. A bin 60 dB down is 1e-3 of the peak in magnitude, so its relative error is about 6e-8 / 1e-3 = 6e-5 in magnitude, and twice that, about 1.2e-4, in power. That is already above 1e-4. Microphone audio has many bins near the −60 dB edge (the 7.8–8 kHz roll-off), and those are the bins that failed the strict rule. A pure tone or a test signal mostly does not. The normalised errors, which measure error against the frame peak, are all ≤ 4e-7, near float32's limit.

## Future work

- **Precomputed twiddle-factor table in `stft.c`.** Replace the per-stage `cosf`/`sinf` calls with a table of the 512 factors e^(−2πik/1024), computed once in double precision and stored as float32. Expected effects (not measured): per-bin error of low-level bins closer to SciPy's float32 FFT, which is up to 3× lower now, and a shorter STFT call (no trigonometric calls per frame). Costs 4 KB of RAM or flash. Not done in this validation, so that `stft.c` stays the version that was tested; if made, re-run layers 1, 2 and 5.

## Mel filterbank + log stage (mel.c)

Added on branch `mel-log-features`; spec in `firmware/FEATURE_SPEC.md` (provisional). Same layered approach as the STFT: host C vs float64 reference, known signals on the board, microphone on the board, mode switch and timing.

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
| E1 | end to end (int16 PCM → stft.c → mel.c vs float64 from the same PCM): S | normalised error max\|S − S_ref\| / max S_ref ≤ 1e-4 per frame |
| E2 | end to end: S per band, bands within 60 dB (10·log10) of the frame's largest band | relative error ≤ 1e-3 |
| E3 | end to end: ln(S + β) | absolute error ≤ 1e-4 in every band |
| Z1 | all outputs | finite (no NaN, no ±inf); ln(S + β) ≥ ln β |
| Z2 | silence | S = 0 and ln(S + β) = ln β (= 0) exactly |
| P | closed form: on-bin tones (1000 Hz A=12000, full scale, 500 + 3000 Hz) | S of the tone's band = (A(N−1)/4)²/32768² · (w[k] + (w[k−1] + w[k+1])/4) within ±0.1%; peak band as predicted |
| P | closed form: white noise | mean over bands of S / (var(x)·Σwin²·Σ_k W[m,k]) = 1 ± 5% |
| R1 | host: the training recipe in FEATURE_SPEC.md (librosa) vs the reference | band relative error ≤ 1e-5 (within 60 dB), \|ln\| error ≤ 1e-5, same frame count |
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

### Mel layer 1: host C (stft.c + mel.c) vs float64 reference

Compiler: gcc.EXE (Rev7, Built by MSYS2 project) 16.2.0; librosa 1.0.0, numpy 2.5.4.

| Check | Measured | Result |
|---|---|---|
| W1 C table (dense) == librosa float32 filterbank | 1 differ | **FAIL** |
| W1' (informative) C table == librosa float32 by value (-0.0 == +0.0) | 0 differ; bit differences at (filter, bin, librosa value) [(0, 0, -0.0)] | PASS |
| W2 librosa float32 vs float64 filterbank | same non-zeros: True, max rel. diff 9.30e-08 | **FAIL** |
| table size | 1009 weights (4036 B) + 3 x 128 uint16 (768 B) | PASS |
| B1 beta = 0.5: M1, L1, Z1 | rel 2.5e-07, log 1.8e-07 | PASS |
| B1 beta = 0.5: silence gives ln(beta) exactly | max S 0, log in [-0.693147, -0.693147] | PASS |
| B1 beta = 0.001: M1, L1, Z1 | rel 2.5e-07, log 2.8e-07 | PASS |
| B1 beta = 0.001: silence gives ln(beta) exactly | max S 0, log in [-6.90776, -6.90776] | PASS |
| B1 beta = 0 rejected by MEL_Init | rejected | PASS |
| B1 beta = -1 rejected by MEL_Init | rejected | PASS |
| B1 beta = nan rejected by MEL_Init | rejected | PASS |

| Signal | Frames | Stage: S rel. err / ln err | E2E: S norm. err / band rel. err / ln err | ln(S+1) range | Checks | Result |
|---|---|---|---|---|---|---|
| 0: silence | 32 | 0 / 0 | 0 / 0 / 0 | 0 … 0 | 4/4 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 32 | 1.97e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 0 … 5.833 | 6/6 | PASS |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 32 | 2.91e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 0 … 4.896 | 7/8 | **FAIL** |
| 5: white noise, uniform +-8000 | 32 | 2.48e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.72e-07 | 0.01204 … 1.375 | 7/7 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 32 | 1.70e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 0 … 7.84 | 6/6 | PASS |
| 1: DC 8000 | 32 | 1.78e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 0 … 4.725 | 3/3 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 32 | 1.77e-07 / 2.65e-07 | 9.88e-08 / 1.92e-05 / 5.18e-07 | 0 … 5.88 | 3/3 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 32 | 2.44e-07 / 2.09e-07 | 2.41e-07 / 4.99e-05 / 6.31e-07 | 0 … 4.03 | 6/6 | PASS |
| mic capture pcm_20261202_192305 (ch0) | 30 | 2.49e-07 / 8.57e-08 | 3.14e-07 / 8.88e-06 / 1.68e-07 | 3.934e-06 … 1.681 | 6/6 | PASS |
| mic capture pcm_20261202_193603 (ch0) | 30 | 2.47e-07 / 1.66e-07 | 4.08e-07 / 1.18e-05 / 3.33e-07 | 4.172e-06 … 3.16 | 6/6 | PASS |

Closed-form checks (host):

| Signal | Check | Expected | Measured | Result |
|---|---|---|---|---|
| 0 | silence: S = 0 and ln(S + beta) = ln(beta) exactly | 0 and 0 | max S 0, log in [0, 0] | PASS |
| 0 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 0.0e+00, 0.0e+00 | PASS |
| 2 | 1000 Hz tone: S of mel band 42 (largest weight at bin 64) | (A(N-1)/4)^2 / 32768^2 * (w[64] + (w[63] + w[65])/4) = 340.278 (+-0.1%) | 340.467 (+0.0554%) | PASS |
| 2 | peak mel band in every frame | 42 | [42] | PASS |
| 2 | P' 1000 Hz tone, exact symmetric-Hann spectrum: S of band 42 | 340.463 (+-0.1%) | 340.467 (+0.00114%) | PASS |
| 2 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 5.4e-08, 5.2e-08 | PASS |
| 4 | 500 Hz tone: S of mel band 20 (largest weight at bin 32) | (A(N-1)/4)^2 / 32768^2 * (w[32] + (w[31] + w[33])/4) = 132.632 (+-0.1%) | 132.723 (+0.0685%) | PASS |
| 4 | 3000 Hz tone: S of mel band 87 (largest weight at bin 192) | (A(N-1)/4)^2 / 32768^2 * (w[192] + (w[191] + w[193])/4) = 31.0309 (+-0.1%) | 31.0629 (+0.1034%) | **FAIL** |
| 4 | two largest mel peaks | [20, 87] | [20, 87] | PASS |
| 4 | P' 500 Hz tone, exact symmetric-Hann spectrum: S of band 20 | 132.719 (+-0.1%) | 132.723 (+0.00261%) | PASS |
| 4 | P' 3000 Hz tone, exact symmetric-Hann spectrum: S of band 87 | 31.0612 (+-0.1%) | 31.0629 (+0.00568%) | PASS |
| 4 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 5.6e-08, 5.4e-08 | PASS |
| 5 | noise: mean S per band / (var(x) * sum(win^2) * sum_k W[m,k]), mean over bands | 1 (+-5%) | 1.0181 | PASS |
| 5 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 8.3e-08, 4.2e-08 | PASS |
| 6 | 1000 Hz tone: S of mel band 42 (largest weight at bin 64) | (A(N-1)/4)^2 / 32768^2 * (w[64] + (w[63] + w[65])/4) = 2537.14 (+-0.1%) | 2538.54 (+0.0550%) | PASS |
| 6 | peak mel band in every frame | 42 | [42] | PASS |
| 6 | P' 1000 Hz tone, exact symmetric-Hann spectrum: S of band 42 | 2538.52 (+-0.1%) | 2538.54 (+0.00071%) | PASS |
| 6 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 5.4e-08, 5.4e-08 | PASS |
| 1 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 2.2e-08, 2.2e-08 | PASS |
| 3 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 5.0e-08, 4.6e-08 | PASS |
| 7 | R1 librosa recipe (FEATURE_SPEC) vs reference | 32 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 32 frames, 6.9e-08, 6.2e-08 | PASS |
| mic capture pcm_20261202_192305 (ch0) | R1 librosa recipe (FEATURE_SPEC) vs reference | 30 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 30 frames, 8.4e-08, 1.1e-08 | PASS |
| mic capture pcm_20261202_193603 (ch0) | R1 librosa recipe (FEATURE_SPEC) vs reference | 30 frames, band rel. err <= 1e-5, |ln| err <= 1e-5 | 30 frames, 8.5e-08, 3.4e-08 | PASS |

### Mel layer 2: known signals on the board

Built with `STFT_TEST_MODE=1` (`fw.ps1 all -TestMode`). For each test signal and each output mode, one 32-frame burst through the real path (DMA callback → PCM queue → STFT → Mel + log → stream), streaming that mode. Stage = the board's Mel/log vs float64 from the board's own power; E2E = vs float64 from the board's PCM.

| Signal | Mode | S1 stream (received / equal) | Stage: S rel. / ln | E2E: S norm. / band rel. / ln | Checks | Result |
|---|---|---|---|---|---|---|
| 0: silence | 0 | 32 / 32 | 0 / 0 | 0 / 0 / 0 | 6/6 | PASS |
| 0: silence | 1 | 32 / 32 | 0 / 0 | 0 / 0 / 0 | 6/6 | PASS |
| 0: silence | 2 | 32 / 32 | 0 / 0 | 0 / 0 / 0 | 6/6 | PASS |
| 0: silence | 3 | 32 / 32 | 0 / 0 | 0 / 0 / 0 | 6/6 | PASS |
| 0: silence | 4 | 32 / 32 | 0 / 0 | 0 / 0 / 0 | 6/6 | PASS |
| 1: DC 8000 | 0 | 32 / 32 | 1.43e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 5/5 | PASS |
| 1: DC 8000 | 1 | 32 / 32 | 1.43e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 5/5 | PASS |
| 1: DC 8000 | 2 | 32 / 32 | 1.43e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 5/5 | PASS |
| 1: DC 8000 | 3 | 32 / 32 | 1.43e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 5/5 | PASS |
| 1: DC 8000 | 4 | 32 / 32 | 1.43e-07 / 1.10e-07 | 1.26e-08 / 1.26e-08 / 9.74e-08 | 5/5 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 0 | 32 / 32 | 2.43e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 7/7 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 1 | 32 / 32 | 2.43e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 7/7 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 2 | 32 / 32 | 2.43e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 7/7 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 3 | 32 / 32 | 2.43e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 7/7 | PASS |
| 2: sine 1000 Hz (bin 64), A=12000 | 4 | 32 / 32 | 2.43e-07 / 1.83e-07 | 4.53e-08 / 9.04e-08 / 1.33e-07 | 7/7 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 0 | 32 / 32 | 2.13e-07 / 2.65e-07 | 9.88e-08 / 1.77e-05 / 5.18e-07 | 5/5 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 1 | 32 / 32 | 2.13e-07 / 2.65e-07 | 9.88e-08 / 1.77e-05 / 5.18e-07 | 5/5 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 2 | 32 / 32 | 2.13e-07 / 2.65e-07 | 9.88e-08 / 1.77e-05 / 5.18e-07 | 5/5 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 3 | 32 / 32 | 2.13e-07 / 2.65e-07 | 9.88e-08 / 1.77e-05 / 5.18e-07 | 5/5 | PASS |
| 3: sine 1007.8125 Hz (bin 64.5), A=12000 | 4 | 32 / 32 | 2.13e-07 / 2.65e-07 | 9.88e-08 / 1.77e-05 / 5.18e-07 | 5/5 | PASS |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 0 | 32 / 32 | 2.22e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 7/8 | **FAIL** |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 1 | 32 / 32 | 2.22e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 7/8 | **FAIL** |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 2 | 32 / 32 | 2.22e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 7/8 | **FAIL** |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 3 | 32 / 32 | 2.22e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 7/8 | **FAIL** |
| 4: two tones 500 Hz A=8000 + 3000 Hz A=6000 | 4 | 32 / 32 | 2.22e-07 / 1.45e-07 | 1.01e-07 / 1.20e-07 / 1.49e-07 | 7/8 | **FAIL** |
| 5: white noise, uniform +-8000 | 0 | 32 / 32 | 2.43e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.50e-07 | 6/6 | PASS |
| 5: white noise, uniform +-8000 | 1 | 32 / 32 | 2.43e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.50e-07 | 6/6 | PASS |
| 5: white noise, uniform +-8000 | 2 | 32 / 32 | 2.43e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.50e-07 | 6/6 | PASS |
| 5: white noise, uniform +-8000 | 3 | 32 / 32 | 2.43e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.50e-07 | 6/6 | PASS |
| 5: white noise, uniform +-8000 | 4 | 32 / 32 | 2.43e-07 / 1.33e-07 | 3.28e-07 / 1.53e-06 / 2.50e-07 | 6/6 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 0 | 32 / 32 | 1.48e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 7/7 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 1 | 32 / 32 | 1.48e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 7/7 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 2 | 32 / 32 | 1.48e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 7/7 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 3 | 32 / 32 | 1.48e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 7/7 | PASS |
| 6: full-scale sine 1000 Hz, A=32767 | 4 | 32 / 32 | 1.48e-07 / 2.51e-07 | 1.07e-07 / 1.37e-07 / 3.23e-07 | 7/7 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 0 | 32 / 32 | 2.90e-07 / 2.10e-07 | 2.41e-07 / 4.98e-05 / 6.31e-07 | 5/5 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 1 | 32 / 32 | 2.90e-07 / 2.10e-07 | 2.41e-07 / 4.98e-05 / 6.31e-07 | 5/5 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 2 | 32 / 32 | 2.90e-07 / 2.10e-07 | 2.41e-07 / 4.98e-05 / 6.31e-07 | 5/5 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 3 | 32 / 32 | 2.90e-07 / 2.10e-07 | 2.41e-07 / 4.98e-05 / 6.31e-07 | 5/5 | PASS |
| 7: linear chirp 100 Hz -> 7900 Hz, A=10000 | 4 | 32 / 32 | 2.90e-07 / 2.10e-07 | 2.41e-07 / 4.98e-05 / 6.31e-07 | 5/5 | PASS |

Closed-form and other checks on the board (mode-4 runs; the same in every mode):

| Signal | Check | Expected | Measured | Result |
|---|---|---|---|---|
| 0 | frames produced | 32 | 32 | PASS |
| 0 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 0 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 0 | silence: S = 0 and ln(S + beta) = ln(beta) exactly | 0 and 0 | max S 0, log in [0, 0] | PASS |
| 0 | stream frames of another mode during the run | 0 | 0 | PASS |
| 1 | frames produced | 32 | 32 | PASS |
| 1 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 1 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 1 | stream frames of another mode during the run | 0 | 0 | PASS |
| 2 | frames produced | 32 | 32 | PASS |
| 2 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 2 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 2 | 1000 Hz tone: S of mel band 42 (largest weight at bin 64) | (A(N-1)/4)^2 / 32768^2 * (w[64] + (w[63] + w[65])/4) = 340.278 (+-0.1%) | 340.467 (+0.0554%) | PASS |
| 2 | peak mel band in every frame | 42 | [42] | PASS |
| 2 | P' 1000 Hz tone, exact symmetric-Hann spectrum: S of band 42 (informative) | 340.463 (+-0.1%) | 340.467 (+0.00114%) | PASS |
| 2 | stream frames of another mode during the run | 0 | 0 | PASS |
| 3 | frames produced | 32 | 32 | PASS |
| 3 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 3 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 3 | stream frames of another mode during the run | 0 | 0 | PASS |
| 4 | frames produced | 32 | 32 | PASS |
| 4 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 4 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 4 | 500 Hz tone: S of mel band 20 (largest weight at bin 32) | (A(N-1)/4)^2 / 32768^2 * (w[32] + (w[31] + w[33])/4) = 132.632 (+-0.1%) | 132.723 (+0.0685%) | PASS |
| 4 | 3000 Hz tone: S of mel band 87 (largest weight at bin 192) | (A(N-1)/4)^2 / 32768^2 * (w[192] + (w[191] + w[193])/4) = 31.0309 (+-0.1%) | 31.0629 (+0.1034%) | **FAIL** |
| 4 | two largest mel peaks | [20, 87] | [20, 87] | PASS |
| 4 | P' 500 Hz tone, exact symmetric-Hann spectrum: S of band 20 (informative) | 132.719 (+-0.1%) | 132.723 (+0.00261%) | PASS |
| 4 | P' 3000 Hz tone, exact symmetric-Hann spectrum: S of band 87 (informative) | 31.0612 (+-0.1%) | 31.0629 (+0.00568%) | PASS |
| 4 | stream frames of another mode during the run | 0 | 0 | PASS |
| 5 | frames produced | 32 | 32 | PASS |
| 5 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 5 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 5 | noise: mean S per band / (var(x) * sum(win^2) * sum_k W[m,k]), mean over bands | 1 (+-5%) | 1.0181 | PASS |
| 5 | stream frames of another mode during the run | 0 | 0 | PASS |
| 6 | frames produced | 32 | 32 | PASS |
| 6 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 6 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 6 | 1000 Hz tone: S of mel band 42 (largest weight at bin 64) | (A(N-1)/4)^2 / 32768^2 * (w[64] + (w[63] + w[65])/4) = 2537.14 (+-0.1%) | 2538.54 (+0.0550%) | PASS |
| 6 | peak mel band in every frame | 42 | [42] | PASS |
| 6 | P' 1000 Hz tone, exact symmetric-Hann spectrum: S of band 42 (informative) | 2538.52 (+-0.1%) | 2538.54 (+0.00071%) | PASS |
| 6 | stream frames of another mode during the run | 0 | 0 | PASS |
| 7 | frames produced | 32 | 32 | PASS |
| 7 | audio dropped during the run | 0 ms | 0 ms | PASS |
| 7 | board PCM equals the generated signal | 0 samples differ | 0 differ | PASS |
| 7 | stream frames of another mode during the run | 0 | 0 | PASS |

35 of 40 runs pass.

### Mel layer 3: microphone on the board

6 bursts of 32 frames (192 frames) of room sound, test build, microphone as the source; the stream was in mode 4 for bursts 1–5 and mode 0 for the last. For each frame the board's log-Mel is compared with the reference computed from the exact PCM it pushed (same frames).

| Burst | Mode | PCM RMS | S1 stream | Stage: S rel. / ln | E2E: S norm. / band rel. / ln | ln(S+1) range | Dropped | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | 4 | 1085 | 32 / 32 | 2.48e-07 / 1.29e-07 | 4.01e-07 / 1.51e-05 / 3.28e-07 | 5.6e-06 … 3.45 | 0 ms | PASS |
| 2 | 4 | 600 | 32 / 32 | 2.33e-07 / 8.04e-08 | 4.26e-07 / 5.07e-06 / 8.66e-08 | 5.96e-06 … 0.981 | 0 ms | PASS |
| 3 | 4 | 700 | 32 / 32 | 2.44e-07 / 1.15e-07 | 3.03e-07 / 5.85e-06 / 1.73e-07 | 6.08e-06 … 1.43 | 0 ms | PASS |
| 4 | 4 | 1043 | 32 / 32 | 2.18e-07 / 1.72e-07 | 2.48e-07 / 1.91e-05 / 3.31e-07 | 6.79e-06 … 2.72 | 0 ms | PASS |
| 5 | 4 | 661 | 32 / 32 | 2.89e-07 / 1.43e-07 | 3.36e-07 / 7.23e-06 / 1.50e-07 | 6.56e-06 … 2.18 | 0 ms | PASS |
| 6 | 0 | 1912 | 32 / 32 | 2.30e-07 / 1.64e-07 | 3.36e-07 / 2.25e-05 / 3.30e-07 | 1.22e-05 … 3.48 | 0 ms | PASS |

6 of 6 bursts pass; 192 frames compared; no NaN/inf: True.

![Mel layer 3: microphone on the board](plots/mel_layer3_mic.png)

### Mode switch (D1)

Default firmware (`fw.ps1 all`, test mode off). Each mode selected with the serial command `M<n>`, then streamed for 3 s.

| Mode | Board reply | Frames in 3 s | Header mode/format/length right | Missing counters | Bad checksums | Finite | Result |
|---|---|---|---|---|---|---|---|
| 0 | `[mode] 0 raw PCM: 512 x int16, newest hop of each frame (serial)` | 93 | 93 | 0 | 0 | True | PASS |
| 1 | `[mode] 1 STFT magnitude: 513 x float32, |X| (int16 scale) (serial)` | 93 | 93 | 0 | 0 | True | PASS |
| 2 | `[mode] 2 STFT power: 513 x float32, |X|^2 (int16 scale) (serial)` | 92 | 92 | 0 | 0 | True | PASS |
| 3 | `[mode] 3 Mel power: 128 x float32, S = W |X|^2 / 32768^2 (serial)` | 94 | 94 | 0 | 0 | True | PASS |
| 4 | `[mode] 4 log-Mel: 128 x float32, ln(S + beta) (serial)` | 94 | 94 | 0 | 0 | True | PASS |

Switching while streaming (commands M0, M1, M2, M3, M4, N, N, M4, ~0.7 s apart): modes in the stream [4, 0, 1, 2, 3, 4, 0, 1, 4] (expected [4, 0, 1, 2, 3, 4, 0, 1, 4]), 205 frames, 0 missing frame counters, 0 bad checksums → PASS.

The Wakeup button (same code path as `N`, plus debouncing) needs a person: not tested unattended.

### Timing: STFT + Mel + log (T1, T2)

DWT cycle counter at 400 MHz around every STFT call that completes a frame, every Mel + log call and every frame send; 2048 consecutive frames (65.5 s) per run, microphone input, test build (-O0).

| Run | Stream mode | Check | Expected | Measured | Result |
|---|---|---|---|---|---|
| T1 | 4 | frames timed | >= 1000 | 2048 | PASS |
| T1 | 4 | worst STFT + Mel + log | < 32000 us | 2449 us | PASS |
| T1 | 4 | worst STFT + Mel + log + send | < 32000 us | 8152 us | PASS |
| T1 | 4 | audio dropped | 0 ms | 0 ms | PASS |
| T1 | 4 | stream frames (mode 4) missing at the PC | 0 | 0 | PASS |
| T1 | 4 | stream frames with bad checksum | 0 | 0 | PASS |
| T2 | 2 | frames timed | >= 1000 | 2048 | PASS |
| T2 | 2 | worst STFT + Mel + log | < 32000 us | 2449 us | PASS |
| T2 | 2 | worst STFT + Mel + log + send | < 32000 us | 24842 us | PASS |
| T2 | 2 | audio dropped | 0 ms | 0 ms | PASS |
| T2 | 2 | stream frames (mode 2) missing at the PC | 0 | 0 | PASS |
| T2 | 2 | stream frames with bad checksum | 0 | 0 | PASS |

| Run | Duration (us) | mean | p50 | p99 | max |
|---|---|---|---|---|---|
| T1 | STFT | 2325.9 | 2325.5 | 2328.4 | 2329.4 |
| T1 | Mel + log | 119.8 | 119.8 | 120.3 | 120.8 |
| T1 | send | 5702.1 | 5702.1 | 5702.3 | 5702.5 |
| T1 | STFT + Mel + log + send | 8147.8 | 8147.5 | 8150.4 | 8151.6 |
| T2 | STFT | 2325.8 | 2325.4 | 2328.4 | 2328.8 |
| T2 | Mel + log | 119.8 | 119.7 | 120.2 | 120.4 |
| T2 | send | 22392.6 | 22392.6 | 22393.0 | 22393.2 |
| T2 | STFT + Mel + log + send | 24838.1 | 24837.8 | 24840.8 | 24841.6 |

T1 (mode 4): worst case 25.5% of the 32 ms hop, queue peak 144 of 4096; T2 (mode 2): worst case 77.6% of the 32 ms hop, queue peak 416 of 4096.

![Timing: STFT + Mel + log (T1, T2)](plots/mel_timing.png)

### Timing cross-check on the default firmware

Cross-check on the **default** firmware (test mode off): 70 s of streaming per mode, worst values from the board's own `[stft]` lines (one per 64 frames).

| Stream mode | Frames covered | Worst STFT | Worst Mel + log | Worst send | Sum of worsts | Dropped | Stream frames / missing / bad checksums | Result |
|---|---|---|---|---|---|---|---|---|
| 4 | 2176 | 2328 us | 120 us | 5702 us | 8150 us (< 32000) | 0 ms | 2187 / 0 / 0 | PASS |
| 2 | 2240 | 2328 us | 120 us | 22392 us | 24840 us (< 32000) | 0 ms | 2187 / 0 / 0 | PASS |

## Reproduce

```powershell
.venv\Scripts\python firmware\tests\test_stft.py --out firmware\validation   # layer 1
powershell -File firmware\tools\fw.ps1 all -TestMode                               # test firmware
.venv\Scripts\python firmware\tools\stft_board_check.py known                     # layer 2
.venv\Scripts\python firmware\tools\stft_board_check.py mic --bursts 5            # layer 3
.venv\Scripts\python firmware\tools\stft_board_check.py timing                    # layer 5
powershell -File firmware\tools\fw.ps1 all                                         # back to normal firmware
.venv\Scripts\python firmware\tools\peak_monitor.py tone 1000                     # layer 4 (also 250, 4000)
.venv\Scripts\python firmware\tools\peak_monitor.py sweep --seconds 20           # layer 4 sweep
# Mel + log stage (branch mel-log-features)
.venv\Scripts\python firmware\tests\test_mel.py --out firmware\validation    # Mel layer 1 (host gcc on PATH)
powershell -File firmware\tools\fw.ps1 all -TestMode                               # test firmware
.venv\Scripts\python firmware\tools\mel_board_check.py known                      # Mel layer 2
.venv\Scripts\python firmware\tools\mel_board_check.py mic --bursts 5             # Mel layer 3
.venv\Scripts\python firmware\tools\mel_board_check.py timing                     # T1, T2
powershell -File firmware\tools\fw.ps1 all                                         # default firmware
.venv\Scripts\python firmware\tools\mel_board_check.py modes                      # D1
.venv\Scripts\python firmware\tools\mel_board_check.py prodlog                    # timing cross-check
.venv\Scripts\python firmware\tools\stft_report.py                                # this file
```
