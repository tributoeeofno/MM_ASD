#include "stft.h"

#include <stdio.h>

int main(int argc, char **argv)
{
  FILE *input;
  FILE *output;
  STFT_Handle stft;
  int16_t samples[STFT_MAX_INPUT_FRAMES];

  if (argc != 3)
  {
    fprintf(stderr, "usage: stft_host input_s16le.raw output_f32le.raw\n");
    return 2;
  }
  input = fopen(argv[1], "rb");
  output = fopen(argv[2], "wb");
  if ((input == NULL) || (output == NULL))
  {
    perror("open");
    if (input != NULL) fclose(input);
    if (output != NULL) fclose(output);
    return 2;
  }

  STFT_Init(&stft);
  for (;;)
  {
    const size_t count = fread(samples, sizeof(samples[0]), STFT_MAX_INPUT_FRAMES, input);
    if (count == 0U)
    {
      break;
    }
    if (STFT_PushMono(&stft, samples, count))
    {
      if (fwrite(stft.magnitude, sizeof(stft.magnitude[0]),
                 STFT_POSITIVE_BINS, output) != STFT_POSITIVE_BINS ||
          fwrite(stft.power, sizeof(stft.power[0]),
                 STFT_POSITIVE_BINS, output) != STFT_POSITIVE_BINS)
      {
        perror("write");
        fclose(input);
        fclose(output);
        return 2;
      }
    }
    if (count < STFT_MAX_INPUT_FRAMES)
    {
      break;
    }
  }

  fclose(input);
  fclose(output);
  return 0;
}
