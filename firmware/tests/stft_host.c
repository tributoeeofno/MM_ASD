#include "stft.h"

#include <stdio.h>
#include <stdlib.h>

/* usage: stft_host input_s16le.raw output_f32le.raw [chunk]
 * Pushes the input in chunks of `chunk` samples (1..512, default 512); the board
 * pushes whatever the PCM queue holds, usually 16 samples at a time. */
int main(int argc, char **argv)
{
  FILE *input;
  FILE *output;
  STFT_Handle stft;
  int16_t samples[STFT_MAX_INPUT_FRAMES];
  size_t chunk = STFT_MAX_INPUT_FRAMES;

  if ((argc != 3) && (argc != 4))
  {
    fprintf(stderr, "usage: stft_host input_s16le.raw output_f32le.raw [chunk 1..512]\n");
    return 2;
  }
  if (argc == 4)
  {
    long c = strtol(argv[3], NULL, 10);
    if ((c < 1) || (c > (long)STFT_MAX_INPUT_FRAMES))
    {
      fprintf(stderr, "chunk must be 1..%u\n", (unsigned)STFT_MAX_INPUT_FRAMES);
      return 2;
    }
    chunk = (size_t)c;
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
    const size_t count = fread(samples, sizeof(samples[0]), chunk, input);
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
    if (count < chunk)
    {
      break;
    }
  }

  fclose(input);
  fclose(output);
  return 0;
}
