# STFT module in the BSP project

This CM7 BSP project is based on STM32CubeH7 V1.13.0. The active BSP demo is AudioRecord_demo in CM7/Src/main.c. Its PDM acquisition, cache maintenance and PDM-to-PCM conversion are unchanged. Since 2026-12-02 the DMA callbacks also copy channel 0 of each 1 ms block into a PCM queue (PcmBlock_Ready in audio_record.c). The foreground loop feeds the queue to STFT_PushMono and streams each spectrum to the PC; see the Live spectrogram section of firmware/README.md. Measured on the board: signed int16 PCM, both channels identical (mono).

## PCM source facts for a later phase

The BSP configures the digital microphone for 16 kHz, two channels and 16-bit output. The PDM filter uses decimation 64 and mic gain 24. Its output_samples_number is 16 at 16 kHz. The existing half/full transfer callbacks each convert one millisecond of PDM data and advance RecPlayback by 32 uint16_t words, corresponding to 16 two-channel PCM frames. The converter configures two output channels and writes each channel from its channel offset. Verify the actual sample signedness and channel order before connecting the STFT input; the PDM filter implementation is a prebuilt library and its public header does not document signedness.

## STFT API

The module is in CM7/Inc/stft.h and CM7/Src/stft.c. Allocate STFT_Handle in static storage and call STFT_Init. STFT_PushMono accepts up to 512 signed int16_t PCM samples per call. STFT_PushInterleaved accepts up to 512 interleaved sample frames and an explicit channel index. Calls perform FFT processing, so a future integration must call them from the main loop/task using an owned PCM copy, not from a DMA callback.

The module uses a symmetric Hann window and a 1024-point forward FFT. It returns 513 bins. Magnitude is sqrt(real^2 + imag^2); power is magnitude squared. The forward transform is unnormalized, with no one-sided doubling, division by N or logarithmic scaling. The project does not include CMSIS-DSP, so stft.c uses the portable radix-2 implementation already developed.

## Software checks

Run tests/test_stft.py with Python, NumPy and a host C compiler to compare silence, a 1000 Hz bin-centred sine, a two-tone signal, and optionally a raw signed 16-bit mono recording at 16 kHz. The script reports maximum absolute and significant-bin relative errors for magnitude and power. Hardware validation and actual PCM signedness/channel-order checks remain outstanding.
