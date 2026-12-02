#ifndef STFT_H
#define STFT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define STFT_FRAME_LENGTH       1024U
#define STFT_FFT_SIZE           1024U
#define STFT_HOP_LENGTH         512U
#define STFT_POSITIVE_BINS      513U
#define STFT_SAMPLE_RATE_HZ     16000U
#define STFT_MAX_INPUT_FRAMES   STFT_HOP_LENGTH

typedef struct
{
  float magnitude[STFT_POSITIVE_BINS];
  float power[STFT_POSITIVE_BINS];
  uint32_t frames_processed;
  uint16_t samples_in_frame;
  bool frame_ready;
  float frame[STFT_FRAME_LENGTH];
  float window[STFT_FRAME_LENGTH];
  float fft_real[STFT_FFT_SIZE];
  float fft_imag[STFT_FFT_SIZE];
} STFT_Handle;

void STFT_Init(STFT_Handle *handle);
void STFT_Reset(STFT_Handle *handle);

/*
 * Submit at most 512 mono signed PCM samples from a stable buffer. This call
 * performs an FFT when a frame completes, so call it from the main loop/task,
 * never from a DMA callback. Returns true when a new spectrum was produced.
 * On later frames, the first 512 samples are retained as the 50% overlap.
 */
bool STFT_PushMono(STFT_Handle *handle, const int16_t *pcm, size_t sample_count);

/* Select one channel from signed 16-bit interleaved PCM (sample frames). */
bool STFT_PushInterleaved(STFT_Handle *handle,
                          const int16_t *pcm,
                          size_t frame_count,
                          size_t channel_count,
                          size_t channel_index);

const float *STFT_GetMagnitude(const STFT_Handle *handle);
const float *STFT_GetPower(const STFT_Handle *handle);

#ifdef __cplusplus
}
#endif

#endif /* STFT_H */
