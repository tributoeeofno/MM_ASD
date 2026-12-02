#include "mel.h"
#include "stft.h"

#include <stdio.h>
#include <stdlib.h>

/* Host harness for mel.c (firmware/tests/test_mel.py).
 *
 *   mel_host weights out.f32
 *       dense filterbank (n_filters x n_bins float32) rebuilt from the sparse table
 *   mel_host power  in_power.f32 out.f32 [beta]
 *       mel stage alone: input is whole frames of n_bins float32 power values;
 *       output per frame: n_filters mel, then n_filters log-mel (float32)
 *   mel_host pcm    in_s16le.raw out.f32 [beta] [chunk]
 *       whole pipeline as on the board: stft.c then mel.c; output per frame:
 *       513 power, n_filters mel, n_filters log-mel (float32)
 */
static int fail(const char *msg)
{
  fprintf(stderr, "%s\n", msg);
  return 2;
}

int main(int argc, char **argv)
{
  static MEL_Handle mel;
  static STFT_Handle stft;
  const MEL_FilterBank *fb = &MEL_FB_SLANEY128;
  FILE *in = NULL, *out = NULL;
  float beta = MEL_DEFAULT_BETA;

  if (argc < 3)
  {
    return fail("usage: mel_host weights|power|pcm ... (see mel_host.c)");
  }
  if ((argc >= 5) && (argv[1][0] != 'w'))
  {
    beta = strtof(argv[4], NULL);
  }
  if (!MEL_Init(&mel, fb, beta))
  {
    return fail("MEL_Init rejected the filterbank or beta");
  }

  if (argv[1][0] == 'w')
  {
    static float dense[MEL_MAX_FILTERS][STFT_POSITIVE_BINS];
    uint16_t m, j;
    out = fopen(argv[2], "wb");
    if (out == NULL) { return fail("cannot open output"); }
    for (m = 0U; m < fb->n_filters; m++)
    {
      for (j = 0U; j < fb->length[m]; j++)
      {
        dense[m][fb->start[m] + j] = fb->weights[fb->offset[m] + j];
      }
    }
    fwrite(dense, sizeof(dense[0]), fb->n_filters, out);
    fclose(out);
    return 0;
  }

  if (argc < 4) { return fail("missing file names"); }
  in = fopen(argv[2], "rb");
  out = fopen(argv[3], "wb");
  if ((in == NULL) || (out == NULL)) { return fail("cannot open input/output"); }

  if (argv[1][1] == 'o')  /* "power" */
  {
    static float power[STFT_POSITIVE_BINS];
    while (fread(power, sizeof(float), fb->n_bins, in) == fb->n_bins)
    {
      if (!MEL_Process(&mel, power, fb->n_bins)) { return fail("MEL_Process failed"); }
      fwrite(mel.mel, sizeof(float), fb->n_filters, out);
      fwrite(mel.log_mel, sizeof(float), fb->n_filters, out);
    }
  }
  else                    /* "pcm" */
  {
    int16_t samples[STFT_MAX_INPUT_FRAMES];
    size_t chunk = STFT_MAX_INPUT_FRAMES, count;
    if (argc >= 6)
    {
      long c = strtol(argv[5], NULL, 10);
      if ((c < 1) || (c > (long)STFT_MAX_INPUT_FRAMES)) { return fail("chunk must be 1..512"); }
      chunk = (size_t)c;
    }
    STFT_Init(&stft);
    while ((count = fread(samples, sizeof(int16_t), chunk, in)) > 0U)
    {
      if (STFT_PushMono(&stft, samples, count))
      {
        if (!MEL_Process(&mel, STFT_GetPower(&stft), STFT_POSITIVE_BINS)) { return fail("MEL_Process failed"); }
        fwrite(STFT_GetPower(&stft), sizeof(float), STFT_POSITIVE_BINS, out);
        fwrite(mel.mel, sizeof(float), fb->n_filters, out);
        fwrite(mel.log_mel, sizeof(float), fb->n_filters, out);
      }
      if (count < chunk) { break; }
    }
  }
  fclose(in);
  fclose(out);
  return 0;
}
