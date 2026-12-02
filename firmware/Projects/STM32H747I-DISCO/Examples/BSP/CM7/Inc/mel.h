#ifndef MEL_H
#define MEL_H

/*
 * Filterbank + biased log stage after the STFT (firmware/FEATURE_SPEC.md).
 *
 *   S[m]   = (1/32768^2) * sum_k W[m,k] * P[k]     P = STFT power |X|^2 (int16-scaled input)
 *   S_L[m] = ln(S[m] + beta)                         beta > 0, default 1
 *
 * The 1/32768^2 factor makes the features equal to those computed from PCM scaled to [-1, 1):
 * power scales with the square of the amplitude, and 2^-30 is a power of two, so the scaling is
 * exact in float32 and stft.c is left unchanged.
 *
 * The filterbank is a sparse table (MEL_FilterBank). MEL_FB_SLANEY128 (librosa Slaney, 128 filters,
 * 0..8 kHz) is the only one today; another bank with the same layout (e.g. gammatone) can be added
 * as a second table and selected with MEL_SetFilterBank, without changing this API.
 *
 * Pure computation, no HAL: call MEL_Process from the main loop after each STFT frame, never from
 * an interrupt or DMA callback. Host-testable (firmware/tests/mel_host.c).
 */
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MEL_MAX_FILTERS      128U
#define MEL_DEFAULT_BETA     1.0f
/* 1 / 32768^2 = 2^-30: int16 power -> power of PCM scaled to [-1, 1) */
#define MEL_INPUT_SCALE      9.31322574615478515625e-10f

/* Sparse filterbank: filter m covers bins start[m] .. start[m] + length[m] - 1 and uses the
 * weights weights[offset[m]] .. weights[offset[m] + length[m] - 1]. */
typedef struct
{
  const char     *name;
  uint16_t        n_filters;   /* <= MEL_MAX_FILTERS */
  uint16_t        n_bins;      /* input spectrum length it expects (513) */
  const uint16_t *start;
  const uint16_t *length;
  const uint16_t *offset;
  const float    *weights;
} MEL_FilterBank;

extern const MEL_FilterBank MEL_FB_SLANEY128;

typedef struct
{
  const MEL_FilterBank *fb;
  float    beta;
  uint32_t frames_processed;
  float    mel[MEL_MAX_FILTERS];      /* S, filterbank power */
  float    log_mel[MEL_MAX_FILTERS];  /* ln(S + beta) */
} MEL_Handle;

/* Returns false (and leaves the handle unusable) if fb is invalid or beta is not > 0. */
bool MEL_Init(MEL_Handle *h, const MEL_FilterBank *fb, float beta);
bool MEL_SetFilterBank(MEL_Handle *h, const MEL_FilterBank *fb);
bool MEL_SetBeta(MEL_Handle *h, float beta);

/* power: n_bins STFT power values (STFT_GetPower). Returns false if n_bins does not match. */
bool MEL_Process(MEL_Handle *h, const float *power, uint16_t n_bins);

static inline const float *MEL_GetMel(const MEL_Handle *h)    { return h->mel; }
static inline const float *MEL_GetLogMel(const MEL_Handle *h) { return h->log_mel; }
static inline uint16_t     MEL_GetCount(const MEL_Handle *h)  { return h->fb->n_filters; }

#ifdef __cplusplus
}
#endif

#endif /* MEL_H */
