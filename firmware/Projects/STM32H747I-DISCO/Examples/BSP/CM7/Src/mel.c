#include "mel.h"
#include "mel_fb_slaney128.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

const MEL_FilterBank MEL_FB_SLANEY128 =
{
  "mel128-slaney",
  (uint16_t)MEL_FB_SLANEY128_FILTERS,
  (uint16_t)MEL_FB_SLANEY128_BINS,
  mel_fb_slaney128_start,
  mel_fb_slaney128_length,
  mel_fb_slaney128_offset,
  mel_fb_slaney128_weights
};

static bool MEL_FilterBankValid(const MEL_FilterBank *fb)
{
  uint16_t m;

  if ((fb == NULL) || (fb->n_filters == 0U) || (fb->n_filters > MEL_MAX_FILTERS) ||
      (fb->start == NULL) || (fb->length == NULL) || (fb->offset == NULL) || (fb->weights == NULL))
  {
    return false;
  }
  for (m = 0U; m < fb->n_filters; m++)
  {
    if ((uint32_t)fb->start[m] + fb->length[m] > fb->n_bins)
    {
      return false;
    }
  }
  return true;
}

bool MEL_SetFilterBank(MEL_Handle *h, const MEL_FilterBank *fb)
{
  if ((h == NULL) || !MEL_FilterBankValid(fb))
  {
    return false;
  }
  h->fb = fb;
  memset(h->mel, 0, sizeof(h->mel));
  memset(h->log_mel, 0, sizeof(h->log_mel));
  return true;
}

bool MEL_SetBeta(MEL_Handle *h, float beta)
{
  /* beta > 0 keeps ln(S + beta) finite for S = 0 (silence); !(beta > 0) also rejects NaN. */
  if ((h == NULL) || !(beta > 0.0f) || (beta > 3.0e38f))
  {
    return false;
  }
  h->beta = beta;
  return true;
}

bool MEL_Init(MEL_Handle *h, const MEL_FilterBank *fb, float beta)
{
  if (h == NULL)
  {
    return false;
  }
  memset(h, 0, sizeof(*h));
  return MEL_SetFilterBank(h, fb) && MEL_SetBeta(h, beta);
}

bool MEL_Process(MEL_Handle *h, const float *power, uint16_t n_bins)
{
  const MEL_FilterBank *fb;
  uint16_t m;

  if ((h == NULL) || (h->fb == NULL) || (power == NULL) || (n_bins != h->fb->n_bins))
  {
    return false;
  }
  fb = h->fb;
  for (m = 0U; m < fb->n_filters; m++)
  {
    const float *w = &fb->weights[fb->offset[m]];
    const float *p = &power[fb->start[m]];
    const uint16_t n = fb->length[m];
    float acc = 0.0f;
    uint16_t j;

    for (j = 0U; j < n; j++)
    {
      acc += w[j] * p[j];
    }
    /* Scaling by 2^-30 here, after the sum, gives exactly the same float32 result as scaling
     * each power value first: multiplying by a power of two only changes the exponent. */
    acc *= MEL_INPUT_SCALE;
    h->mel[m] = acc;
    h->log_mel[m] = logf(acc + h->beta);
  }
  h->frames_processed++;
  return true;
}
