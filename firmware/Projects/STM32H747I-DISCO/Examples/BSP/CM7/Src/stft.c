#include "stft.h"

#include <math.h>
#include <string.h>

#define STFT_PI 3.14159265358979323846f

static void STFT_Compute(STFT_Handle *handle)
{
  uint32_t i;
  uint32_t j = 0U;

  for (i = 0U; i < STFT_FFT_SIZE; ++i)
  {
    handle->fft_real[i] = handle->frame[i] * handle->window[i];
    handle->fft_imag[i] = 0.0f;
  }

  /* In-place radix-2 decimation-in-time complex FFT. */
  for (i = 1U; i < STFT_FFT_SIZE; ++i)
  {
    uint32_t bit = STFT_FFT_SIZE >> 1U;
    while ((j & bit) != 0U)
    {
      j ^= bit;
      bit >>= 1U;
    }
    j ^= bit;
    if (i < j)
    {
      float temp = handle->fft_real[i];
      handle->fft_real[i] = handle->fft_real[j];
      handle->fft_real[j] = temp;
      temp = handle->fft_imag[i];
      handle->fft_imag[i] = handle->fft_imag[j];
      handle->fft_imag[j] = temp;
    }
  }

  for (uint32_t length = 2U; length <= STFT_FFT_SIZE; length <<= 1U)
  {
    const uint32_t half = length >> 1U;
    const float angle_step = -2.0f * STFT_PI / (float)length;
    for (uint32_t k = 0U; k < half; ++k)
    {
      const float angle = angle_step * (float)k;
      const float wr = cosf(angle);
      const float wi = sinf(angle);
      for (uint32_t base = 0U; base < STFT_FFT_SIZE; base += length)
      {
        const uint32_t even = base + k;
        const uint32_t odd = even + half;
        const float odd_r = handle->fft_real[odd] * wr - handle->fft_imag[odd] * wi;
        const float odd_i = handle->fft_real[odd] * wi + handle->fft_imag[odd] * wr;
        const float even_r = handle->fft_real[even];
        const float even_i = handle->fft_imag[even];
        handle->fft_real[even] = even_r + odd_r;
        handle->fft_imag[even] = even_i + odd_i;
        handle->fft_real[odd] = even_r - odd_r;
        handle->fft_imag[odd] = even_i - odd_i;
      }
    }
  }

  for (i = 0U; i < STFT_POSITIVE_BINS; ++i)
  {
    const float real = handle->fft_real[i];
    const float imag = handle->fft_imag[i];
    const float power = real * real + imag * imag;
    handle->power[i] = power;
    handle->magnitude[i] = sqrtf(power);
  }
  handle->frame_ready = true;
  ++handle->frames_processed;

  /* Retain samples 512..1023 for the next frame. */
  for (i = 0U; i < STFT_HOP_LENGTH; ++i)
  {
    handle->frame[i] = handle->frame[i + STFT_HOP_LENGTH];
  }
  handle->samples_in_frame = STFT_HOP_LENGTH;
}

void STFT_Init(STFT_Handle *handle)
{
  if (handle == NULL)
  {
    return;
  }
  memset(handle, 0, sizeof(*handle));
  for (uint32_t i = 0U; i < STFT_FRAME_LENGTH; ++i)
  {
    /* Symmetric Hann, matching numpy.hanning: endpoints are exactly zero. */
    handle->window[i] = 0.5f - 0.5f * cosf((2.0f * STFT_PI * (float)i) /
                                           (float)(STFT_FRAME_LENGTH - 1U));
  }
}

void STFT_Reset(STFT_Handle *handle)
{
  if (handle != NULL)
  {
    memset(handle->frame, 0, sizeof(handle->frame));
    memset(handle->fft_real, 0, sizeof(handle->fft_real));
    memset(handle->fft_imag, 0, sizeof(handle->fft_imag));
    memset(handle->magnitude, 0, sizeof(handle->magnitude));
    memset(handle->power, 0, sizeof(handle->power));
    handle->frames_processed = 0U;
    handle->samples_in_frame = 0U;
    handle->frame_ready = false;
  }
}

bool STFT_PushMono(STFT_Handle *handle, const int16_t *pcm, size_t sample_count)
{
  if ((handle == NULL) || (pcm == NULL) || (sample_count > STFT_MAX_INPUT_FRAMES) ||
      (handle->samples_in_frame > STFT_FRAME_LENGTH))
  {
    return false;
  }

  bool new_frame = false;
  for (size_t i = 0U; i < sample_count; ++i)
  {
    if (handle->samples_in_frame >= STFT_FRAME_LENGTH)
    {
      return false;
    }
    handle->frame[handle->samples_in_frame++] = (float)pcm[i];
    if (handle->samples_in_frame == STFT_FRAME_LENGTH)
    {
      STFT_Compute(handle);
      new_frame = true;
    }
  }
  return new_frame;
}

bool STFT_PushInterleaved(STFT_Handle *handle,
                          const int16_t *pcm,
                          size_t frame_count,
                          size_t channel_count,
                          size_t channel_index)
{
  if ((handle == NULL) || (pcm == NULL) || (frame_count > STFT_MAX_INPUT_FRAMES) ||
      (channel_count == 0U) || (channel_index >= channel_count) ||
      ((frame_count != 0U) && (channel_count > (SIZE_MAX / frame_count))))
  {
    return false;
  }

  bool new_frame = false;
  for (size_t i = 0U; i < frame_count; ++i)
  {
    if (handle->samples_in_frame >= STFT_FRAME_LENGTH)
    {
      return false;
    }
    handle->frame[handle->samples_in_frame++] =
        (float)pcm[(i * channel_count) + channel_index];
    if (handle->samples_in_frame == STFT_FRAME_LENGTH)
    {
      STFT_Compute(handle);
      new_frame = true;
    }
  }
  return new_frame;
}

const float *STFT_GetMagnitude(const STFT_Handle *handle)
{
  return (handle != NULL && handle->frame_ready) ? handle->magnitude : NULL;
}

const float *STFT_GetPower(const STFT_Handle *handle)
{
  return (handle != NULL && handle->frame_ready) ? handle->power : NULL;
}
