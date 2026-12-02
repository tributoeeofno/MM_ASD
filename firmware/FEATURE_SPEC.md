# Feature spec: Mel filterbank + biased log after the STFT

> **Status: provisional, pending review.** Written unattended on 2026-12-03 on branch `mel-log-features`.
> Every choice below is recorded with its reason, so it can be changed after review.
> Validation results are in `validation/summary.md` (section "Mel filterbank + log stage").

## 1. Pipeline

```
PDM mic -> PCM int16, 16 kHz, channel 0           (unchanged acquisition path)
  -> STFT: 1024-point FFT, hop 512, symmetric Hann, no centre padding      (stft.c, unchanged)
       P[k] = |X[k]|^2, k = 0..512                   (int16 scale, unnormalised FFT)
  -> Mel:  S[m] = 2^-30 * sum_k W[m,k] P[k],  m = 0..127   (mel.c)
  -> log:  S_L[m] = ln(S[m] + beta),  beta = 1        (mel.c)
```

| Parameter | Value | Source |
|---|---|---|
| Sample rate | 16 000 Hz | brief / Sensors 2024, 24, 7478 (same STM32H747I board) |
| FFT size / window length | 1024 samples (64 ms) | brief / paper |
| Hop | 512 samples (32 ms) | brief / paper |
| Filterbank input | power spectrum \|X\|² | brief / paper |
| Filters | 128 Mel filters, 0–8000 Hz | brief / paper |
| Log | S_L = ln(S + β), β = 1, configurable at run time (`MEL_SetBeta`) | brief / paper |
| Mel scale and normalisation | Slaney scale (`htk=False`), `norm="slaney"` (area-normalised triangles) | librosa defaults, as the brief asked |
| Log base | natural log | brief |
| Arithmetic | float32 | brief |

The paper's parameters were taken from the brief. There is no copy of the paper in the repository, so they were not checked against its text.

## 2. Scaling the power by 1/32768² inside the Mel stage

`stft.c` takes int16 PCM as it is, so its power spectrum is in "int16 units": a full-scale sine has |X| ≈ 32768·N/4. Training pipelines load audio as float in [−1, 1) (librosa, soundfile, torchaudio). Power scales with the square of amplitude, so `P_float = P_int16 / 32768²`.

The factor is applied in `mel.c` once per band, to the filterbank sum (`acc * 2^-30`), and not in `stft.c`:

- **`stft.c` stays the validated version.** The brief forbids changing it, and doing so would invalidate the STFT validation.
- **It is exact.** 32768² = 2³⁰, a power of two, so multiplying by 2⁻³⁰ only changes the float exponent. There is no rounding unless the result is subnormal: the smallest nonzero band of a 1-LSB signal is about 1e-13, far above 1.2e-38. Scaling before or after the sum gives bit-identical results; the host test checks this ("scale-order").
- **It is cheap.** 128 multiplies per frame instead of 513.

β is added after the scaling, so β = 1 means the same thing as in a float [−1, 1) pipeline. Without the scaling, β = 1 would be negligible next to int16-scale powers (up to about 7e13), and the log would be almost unbiased.

## 3. Differences from librosa defaults, and the recipe a training pipeline must use

Two board choices were kept as the brief asked: the symmetric Hann window, and no centre padding. Both differ from librosa's defaults:

| Setting | Board | librosa default | What to set in Python |
|---|---|---|---|
| Window | symmetric Hann, `np.hanning(1024)` (w[0] = w[1023] = 0) | periodic Hann, `scipy.signal.get_window("hann", 1024)` | `window=np.hanning(1024)` |
| Centring | none: frame k (k ≥ 1) covers samples [512(k−1), 512(k−1)+1024) | `center=True`: pads n_fft/2 on each side | `center=False` |
| Pad mode | n/a | `pad_mode="constant"` (librosa ≥ 0.10), used only with centring | irrelevant once `center=False` |
| FFT size | 1024 | `n_fft=2048` | `n_fft=1024, win_length=1024` |
| Hop | 512 | `n_fft // 4` | `hop_length=512` |
| Mel bands | 128 | 128 | `n_mels=128` |
| fmax | 8000 | `sr / 2` = 8000 | `fmax=8000` (explicit) |
| Input scale | int16 / 32768 | float in [−1, 1) | `y = pcm_int16 / 32768.0` |
| Log | ln(S + 1) | (none: `power_to_db` is 10·log10 with a clamp) | `np.log(S + 1.0)`; do **not** use `power_to_db` |

The exact recipe (this is `tests/mel_reference.py: librosa_recipe`, checked by criterion R1 against the float64 reference: max band relative error 8.3e-8, log error 5.4e-8):

```python
import numpy as np, librosa
y = pcm_int16.astype(np.float64) / 32768.0
S = librosa.feature.melspectrogram(
        y=y, sr=16000, n_fft=1024, hop_length=512, win_length=1024,
        window=np.hanning(1024), center=False, power=2.0,
        n_mels=128, fmin=0.0, fmax=8000.0, htk=False, norm="slaney")   # (128, frames)
S_L = np.log(S + 1.0)                                                  # beta = 1
```

Frame alignment: board frame counter k matches librosa column k − 1 when both start from the same first sample. Use `stream_capture.py --mode 0` to record the board's PCM, then apply the recipe to it.

Tested with librosa 1.0.0. Other librosa versions were not tested; re-run `tools/gen_mel_table.py --check` after an upgrade.

## 4. API (`CM7/Inc/mel.h`, `CM7/Src/mel.c`)

```c
bool MEL_Init(MEL_Handle *h, const MEL_FilterBank *fb, float beta);  // false if fb invalid or !(beta > 0)
bool MEL_SetFilterBank(MEL_Handle *h, const MEL_FilterBank *fb);
bool MEL_SetBeta(MEL_Handle *h, float beta);
bool MEL_Process(MEL_Handle *h, const float *power, uint16_t n_bins);  // after each STFT frame
const float *MEL_GetMel(h);  const float *MEL_GetLogMel(h);  uint16_t MEL_GetCount(h);
extern const MEL_FilterBank MEL_FB_SLANEY128;
```

- This is pure computation with no HAL. It runs in the main loop after `STFT_PushMono` reports a frame, never in the DMA callback.
- `MEL_FilterBank` is a sparse table: per filter, `start`, `length` and `offset` into one `weights` array. Any filterbank of non-overlapping-per-row weight runs fits this layout. A **second filterbank** (e.g. gammatone) can therefore be added as another `const MEL_FilterBank` and selected with `MEL_SetFilterBank`, with no API change. The handle holds up to `MEL_MAX_FILTERS` (128) outputs.
- β ≤ 0 or NaN is rejected, because ln(S + β) needs S + β > 0 and S ≥ 0. This guarantees there is never −inf or NaN; the host test (Z1/Z2) and every board run check it.

## 5. Filterbank table: generated const table, not computed at init

`tools/gen_mel_table.py` writes `CM7/Inc/mel_fb_slaney128.h` from `librosa.filters.mel(..., dtype=float32)`. `--check` verifies that the committed header still matches librosa.

Why a const table instead of computing the weights at init:

- **Bit-identical to librosa.** The weights are librosa's own float32 values, so the only difference left between board and training is the float32 summation order. Computing them on the MCU with float32 `powf`/`expf` would add a second source of difference, which would need its own validation.
- **No RAM and no init time.** The table lives in flash (4 KB of weights). Computing it at init would need the same 4.8 KB (weights + index arrays) in RAM, plus the Mel-scale code in flash.
- **Reviewable.** The header is plain text, and the generator is about 120 lines.

The cost is that changing a parameter (n_mels, fmax) means re-running the generator. That is acceptable, because the parameters are fixed by the paper.

Table facts: 1009 nonzero weights, 2–24 per filter, no empty filter. Filter 0 starts at bin 1. Bin 512 (Nyquist) is not used by any filter.

## 6. Cost (measured, Debug -O0 build, 2026-12-03)

| | |
|---|---|
| Flash, `mel.o` (code + table) | 5 554 B (weights 4 036 B, index arrays 768 B, code) |
| Static RAM, `mel.o` | 0 B (the 1 KB `MEL_Handle` is a static in `audio_record.c`) |
| Whole CM7 image, default build | text 139 704 B, bss 126 704 B |
| Mel + log time per frame | 120 µs mean and max (STFT 2 326 µs) |

## 7. Runtime output modes (all stages always computed)

| Mode | Name | Payload | Units |
|---|---|---|---|
| 0 | raw PCM | 512 × int16: the newest hop of frame k, samples [512k, 512k+512) | int16 counts |
| 1 | STFT magnitude | 513 × float32 | \|X\|, int16 scale, unnormalised FFT |
| 2 | STFT power | 513 × float32 | \|X\|², same scale |
| 3 | Mel power | 128 × float32 | S, PCM scaled to [−1, 1) |
| 4 | log-Mel (default after reset) | 128 × float32 | ln(S + β) |

The STFT, Mel and log stages run on every frame whatever the mode, so switching modes never changes timing or state. The mode only chooses what is sent and shown. Switch modes by serial command (`M0`..`M4`, `N` = next, `?` = status), or with the **Wakeup button** (PC13), which steps to the next mode. The button is polled in the main loop with a 20 ms debounce and a release latch. The current mode is shown on the LCD and printed as `[mode] N name: ...`.

Stream frame (little-endian), an extension of the earlier format:

```
0  A5 5A 53 46   sync
4  uint32        frame counter (STFT frames since start, from 1; same counter in every mode)
8  uint16        element count
10 uint8         format: 2 = int16, 3 = float32  (1 = old uint8 dB frames, no longer sent)
11 uint8         output mode 0..4                 (was "flags, reserved 0")
12 payload
.. uint16        checksum = sum of bytes 4..end of payload, mod 65536
```

## 8. Out of scope / future work

- **Gammatone filterbank.** Add it as a second `MEL_FilterBank` table (from a generator script, like the Mel table) and select it with `MEL_SetFilterBank`. A gammatone with long tails would make each row longer; the sparse layout still works, but the flash and time cost should be re-measured.
- **Dynamic switching** between filterbanks (e.g. on signal variance, as in the paper). The handle already supports a run-time bank change. The decision logic, and the feature-normalisation consequences for the model, are not designed yet.
- **Twiddle-factor table in `stft.c`** (from the STFT validation): this would cut STFT time and float32 error. It is not done, so `stft.c` stays the tested version.
- **UART throughput for modes 1/2:** 513 floats per frame use 78% of the hop at 921 600 baud (see `validation/MORNING_REPORT.md`).
