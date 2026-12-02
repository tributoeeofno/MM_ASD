/**
  ******************************************************************************
  * @file    BSP/CM7/Src/audio_record.c
  * @author  MCD Application Team
  * @brief   This example describes how to use DFSDM HAL API to realize
  *          audio recording.
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2019 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */

/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "stft.h"
#include <math.h>

/** @addtogroup BSP_Examples
  * @{
  */

/* Private typedef -----------------------------------------------------------*/

/* Private define ------------------------------------------------------------*/
/* Audio frequency */
extern AUDIO_ErrorTypeDef AUDIO_Start(uint32_t audio_start_address, uint32_t audio_file_size);
#define AUDIO_FREQUENCY            16000U
#define AUDIO_IN_PDM_BUFFER_SIZE  (uint32_t)(128*AUDIO_FREQUENCY/16000*2)
#define AUDIO_NB_BLOCKS    ((uint32_t)4)
#define AUDIO_BLOCK_SIZE   ((uint32_t)0xFFFE)
/* Size of the recorder buffer */
#define RECORD_BUFFER_SIZE        4096
/* Private macro -------------------------------------------------------------*/
/* Private variables ---------------------------------------------------------*/
/* Define record Buf at D3SRAM @0x38000000 since the BDMA for SAI4 use only this memory */
#if defined ( __CC_ARM )  /* !< ARM Compiler */
  ALIGN_32BYTES (uint16_t recordPDMBuf[AUDIO_IN_PDM_BUFFER_SIZE]) __attribute__((section(".RAM_D3")));

#elif defined ( __ICCARM__ )  /* !< ICCARM Compiler */
  #pragma location=0x38000000
ALIGN_32BYTES (uint16_t recordPDMBuf[AUDIO_IN_PDM_BUFFER_SIZE]);
#elif defined ( __GNUC__ )  /* !< GNU Compiler */
  ALIGN_32BYTES (uint16_t recordPDMBuf[AUDIO_IN_PDM_BUFFER_SIZE]) __attribute__((section(".RAM_D3")));
#endif
static uint32_t AudioFreq[9] = {8000 ,11025, 16000, 22050, 32000, 44100, 48000, 96000, 192000};
ALIGN_32BYTES (uint16_t  RecPlayback[2*RECORD_BUFFER_SIZE]);
ALIGN_32BYTES (uint16_t  PlaybackBuffer[2*RECORD_BUFFER_SIZE]);

/* PCM capture for verifying sample format on hardware (signedness, channel order).
 * The DMA callbacks only copy each 1 ms PCM block into PcmCapture while armed;
 * all analysis and UART output happen in the foreground (PcmCapture_Run). */
#define PCM_FRAMES_PER_CB   (AUDIO_FREQUENCY/1000U)   /* 16 stereo frames per callback */
#define PCM_CAPTURE_FRAMES  16000U                    /* 1 s at 16 kHz, multiple of 16 */
static uint16_t PcmCapture[2U*PCM_CAPTURE_FRAMES];    /* raw interleaved words, uninterpreted */
static volatile uint32_t PcmCaptureFrames;
static volatile uint8_t  PcmCaptureArmed;
static void PcmCapture_Feed(const uint16_t *pcm);
static void PcmCapture_Run(void);

/* PCM queue: DMA callbacks -> foreground. Channel 0 only: both channels carry the
 * same microphone (measured 2026-12-02, see HANDOFF.md). Single producer (ISR),
 * single consumer (foreground); free-running indices, size is a power of two. */
#define PCM_QUEUE_SAMPLES   4096U                     /* 256 ms at 16 kHz */
static int16_t PcmQueue[PCM_QUEUE_SAMPLES];
static volatile uint32_t PcmQueueHead;                /* written only by the ISR */
static volatile uint32_t PcmQueueTail;                /* written only by the foreground */
static volatile uint32_t PcmQueueDropped;             /* 1 ms blocks lost because the queue was full */
static void PcmBlock_Ready(const uint16_t *pcm);

/* STFT running in the foreground, spectra streamed to the PC as binary frames
 * (format in Spectrum_Send; decoded by firmware/tools/spectro_view.py). */
static STFT_Handle Stft;
static uint8_t SpectrumStreamOn;
static void Spectrum_Reset(void);
static void Spectrum_Pump(void);

uint32_t VolumeLevel = 80;
uint32_t  InState = 0;
uint32_t  OutState = 0;
uint32_t *AudioFreq_ptr;
uint16_t playbackBuf[RECORD_BUFFER_SIZE*2];
BSP_AUDIO_Init_t  AudioInInit;
BSP_AUDIO_Init_t  AudioOutInit;
/* Pointer to record_data */
uint32_t playbackPtr;
uint32_t AudioBufferOffset;
/* Private function prototypes -----------------------------------------------*/
typedef enum {
  BUFFER_OFFSET_NONE = 0,
  BUFFER_OFFSET_HALF,
  BUFFER_OFFSET_FULL,
}BUFFER_StateTypeDef;
/* Private functions ---------------------------------------------------------*/

/**
  * @brief Test Audio record.
  *   The main objective of this test is to check the hardware connection of the
  *   Audio peripheral.
  * @param  None
  * @retval None
*/
void AudioRecord_demo(void)
{
   uint32_t channel_nbr = 2;

  uint32_t x_size, y_size;

  BSP_LCD_GetXSize(0, &x_size);
  BSP_LCD_GetYSize(0, &y_size);

  /* Clear the LCD */
  UTIL_LCD_Clear(UTIL_LCD_COLOR_WHITE);
  /* Set Audio Demo description */
  UTIL_LCD_FillRect(0, 0, x_size, 90, UTIL_LCD_COLOR_BLUE);
  UTIL_LCD_SetTextColor(UTIL_LCD_COLOR_WHITE);
  UTIL_LCD_SetBackColor(UTIL_LCD_COLOR_BLUE);
  UTIL_LCD_SetFont(&Font24);
  UTIL_LCD_DisplayStringAt(0, 0, (uint8_t *)"AUDIO RECORD SAI PDM EXAMPLE", CENTER_MODE);
  UTIL_LCD_SetFont(&Font16);
  UTIL_LCD_DisplayStringAt(0, 24,  (uint8_t *)"Press User button for next menu", CENTER_MODE);
  /* Set the LCD Text Color */
  UTIL_LCD_DrawRect(10, 100, x_size - 20, y_size - 110, UTIL_LCD_COLOR_BLUE);
  UTIL_LCD_DrawRect(11, 101, x_size - 22, y_size - 112, UTIL_LCD_COLOR_BLUE);

  AudioFreq_ptr = AudioFreq+2; /* AUDIO_FREQUENCY_16K; */

  AudioOutInit.Device = AUDIO_OUT_DEVICE_AUTO;
  AudioOutInit.ChannelsNbr = channel_nbr;
  AudioOutInit.SampleRate = *AudioFreq_ptr;
  AudioOutInit.BitsPerSample = AUDIO_RESOLUTION_16B;
  AudioOutInit.Volume = VolumeLevel;

  AudioInInit.Device = AUDIO_IN_DEVICE_DIGITAL_MIC;
  AudioInInit.ChannelsNbr = channel_nbr;
  AudioInInit.SampleRate = *AudioFreq_ptr;
  AudioInInit.BitsPerSample = AUDIO_RESOLUTION_16B;
  AudioInInit.Volume = VolumeLevel;

  BSP_JOY_Init(JOY1, JOY_MODE_GPIO, JOY_ALL);

  /* Initialize Audio Recorder with 2 channels to be used */
  BSP_AUDIO_IN_Init(1, &AudioInInit);
  BSP_AUDIO_IN_GetState(1, &InState);

  //BSP_AUDIO_OUT_Init(0, &AudioOutInit);

  //BSP_AUDIO_OUT_SetDevice(0, AUDIO_OUT_DEVICE_HEADPHONE);
  if (BSP_AUDIO_OUT_Init(0, &AudioOutInit)!=BSP_ERROR_NONE)
  {
	  Error_Handler();
  }

  if (BSP_AUDIO_OUT_SetDevice(0, AUDIO_OUT_DEVICE_HEADPHONE)!=BSP_ERROR_NONE)
  {
	  Error_Handler();
  }

  /* Start Recording */
  UTIL_LCD_DisplayStringAt(0, 190, (uint8_t *)"Start Recording ", CENTER_MODE);
  //BSP_AUDIO_IN_RecordPDM(1, (uint8_t*)&recordPDMBuf, 2*AUDIO_IN_PDM_BUFFER_SIZE);

  if (BSP_AUDIO_IN_RecordPDM(1, (uint8_t*)&recordPDMBuf, 2*AUDIO_IN_PDM_BUFFER_SIZE)!=BSP_ERROR_NONE){
	 Error_Handler();
  }


  /* Play the recorded buffer*/
  UTIL_LCD_DisplayStringAt(0, 220, (uint8_t *)"Play the recorded buffer... ", CENTER_MODE);
  //BSP_AUDIO_OUT_Play(0, (uint8_t*)&RecPlayback[0], 2*RECORD_BUFFER_SIZE);

  if (BSP_AUDIO_OUT_Play(0, (uint8_t*)&RecPlayback[0], 2*RECORD_BUFFER_SIZE)!=BSP_ERROR_NONE){
	  Error_Handler();
  }

  /* STFT runs continuously from here. Serial commands from the PC:
   * 'S' start streaming spectra, 'X' stop, 'C' PCM capture (same as joystick SEL). */
  Spectrum_Reset();
  printf("[stft] running: %u-point frames, hop %u, %u bins. Send 'S' to stream, 'X' to stop, 'C' to capture PCM\r\n",
         (unsigned)STFT_FRAME_LENGTH, (unsigned)STFT_HOP_LENGTH, (unsigned)STFT_POSITIVE_BINS);
  UTIL_LCD_DisplayStringAt(0, 260, (uint8_t *)"STFT running; SEL: capture PCM", CENTER_MODE);

  while (1)
  {
    int cmd = Log_GetChar();

    Spectrum_Pump();

    if ((cmd == 'S') && (SpectrumStreamOn == 0U))
    {
      SpectrumStreamOn = 1U;
      printf("[stft] streaming on\r\n");
    }
    else if ((cmd == 'X') && (SpectrumStreamOn != 0U))
    {
      SpectrumStreamOn = 0U;
      printf("[stft] streaming off\r\n");
    }
    if ((cmd == 'C') || (BSP_JOY_GetState(JOY1, JOY_SEL) == (int32_t)JOY_SEL))
    {
      while (BSP_JOY_GetState(JOY1, JOY_SEL) == (int32_t)JOY_SEL) {}
      PcmCapture_Run();
      Spectrum_Reset(); /* the dump stalled the foreground: restart from fresh audio */
    }
    if (CheckForUserInput() > 0)
    {
      ButtonState = 0;
      SpectrumStreamOn = 0U;
      BSP_AUDIO_OUT_Stop(0);
      BSP_AUDIO_OUT_DeInit(0);
      BSP_AUDIO_IN_Stop(1);
      BSP_AUDIO_IN_DeInit(1);
      return;
    }
  }
}

/**
  * @brief Calculates the remaining file size and new position of the pointer.
  * @param  None
  * @retval None
  */
void  BSP_AUDIO_IN_TransferComplete_CallBack(uint32_t Instance)
{
    if(Instance == 1U)
  {
    /* Invalidate Data Cache to get the updated content of the SRAM*/
    SCB_InvalidateDCache_by_Addr((uint32_t *)&recordPDMBuf[AUDIO_IN_PDM_BUFFER_SIZE/2], AUDIO_IN_PDM_BUFFER_SIZE*2);

    BSP_AUDIO_IN_PDMToPCM(Instance, (uint16_t*)&recordPDMBuf[AUDIO_IN_PDM_BUFFER_SIZE/2], &RecPlayback[playbackPtr]);
    PcmBlock_Ready(&RecPlayback[playbackPtr]);

    /* Clean Data Cache to update the content of the SRAM */
    SCB_CleanDCache_by_Addr((uint32_t*)&RecPlayback[playbackPtr], AUDIO_IN_PDM_BUFFER_SIZE/4);

    playbackPtr += AUDIO_IN_PDM_BUFFER_SIZE/4/2;
    if(playbackPtr >= RECORD_BUFFER_SIZE)
      playbackPtr = 0;
  }
  else
  {
    AudioBufferOffset = BUFFER_OFFSET_FULL;
  }

}

/**
  * @brief  Manages the DMA Half Transfer complete interrupt.
  * @param  None
  * @retval None
  */
void BSP_AUDIO_IN_HalfTransfer_CallBack(uint32_t Instance)
{
    if(Instance == 1U)
  {
    /* Invalidate Data Cache to get the updated content of the SRAM*/
    SCB_InvalidateDCache_by_Addr((uint32_t *)&recordPDMBuf[0], AUDIO_IN_PDM_BUFFER_SIZE*2);

    BSP_AUDIO_IN_PDMToPCM(Instance, (uint16_t*)&recordPDMBuf[0], &RecPlayback[playbackPtr]);
    PcmBlock_Ready(&RecPlayback[playbackPtr]);

    /* Clean Data Cache to update the content of the SRAM */
    SCB_CleanDCache_by_Addr((uint32_t*)&RecPlayback[playbackPtr], AUDIO_IN_PDM_BUFFER_SIZE/4);

    playbackPtr += AUDIO_IN_PDM_BUFFER_SIZE/4/2;
    if(playbackPtr >= RECORD_BUFFER_SIZE)
    {
      playbackPtr = 0;
    }
  }
  else
  {
    AudioBufferOffset = BUFFER_OFFSET_HALF;
  }

}

/**
  * @brief  Audio IN Error callback function
  * @param  None
  * @retval None
  */
void BSP_AUDIO_IN_Error_CallBack(uint32_t Instance)
{
  /* Stop the program with an infinite loop */
  Error_Handler();
}

/**
  * @brief  Copy one callback's PCM block into the capture buffer while armed.
  *         Runs in DMA interrupt context: copy only, no processing or printf.
  * @param  pcm  PCM_FRAMES_PER_CB interleaved stereo frames just converted
  * @retval None
  */
static void PcmCapture_Feed(const uint16_t *pcm)
{
  uint32_t n;

  if (PcmCaptureArmed == 0U)
  {
    return;
  }
  n = PcmCaptureFrames;
  memcpy(&PcmCapture[2U*n], pcm, 2U*PCM_FRAMES_PER_CB*sizeof(uint16_t));
  n += PCM_FRAMES_PER_CB;
  PcmCaptureFrames = n;
  if (n >= PCM_CAPTURE_FRAMES)
  {
    PcmCaptureArmed = 0U;
  }
}

/**
  * @brief  Hand one converted 1 ms block to the foreground. DMA interrupt context:
  *         copies only (capture buffer when armed, channel 0 into the PCM queue).
  * @param  pcm  PCM_FRAMES_PER_CB interleaved stereo frames (signed int16)
  */
static void PcmBlock_Ready(const uint16_t *pcm)
{
  uint32_t head = PcmQueueHead, i;

  PcmCapture_Feed(pcm);

  if ((head - PcmQueueTail) > (PCM_QUEUE_SAMPLES - PCM_FRAMES_PER_CB))
  {
    PcmQueueDropped++;
    return;
  }
  for (i = 0U; i < PCM_FRAMES_PER_CB; i++)
  {
    PcmQueue[(head + i) & (PCM_QUEUE_SAMPLES - 1U)] = (int16_t)pcm[2U*i];
  }
  __DMB(); /* samples are written before the new head is published */
  PcmQueueHead = head + PCM_FRAMES_PER_CB;
}

/* Spectrum frame sent to the PC (little-endian), 527 bytes:
 *   0  sync     A5 5A 53 46 ("\xA5\x5A" "SF"; 0xA5 never occurs in the text log)
 *   4  uint32   sequence number (STFT frames since Spectrum_Reset, starts at 1)
 *   8  uint16   bin count (513: 0 Hz .. 8 kHz in 15.625 Hz steps)
 *   10 uint8    format, 1 = uint8 per bin: dBFS = value/2 - 127.5 (0 = -127.5 dBFS or below)
 *   11 uint8    flags, reserved (0)
 *   12 uint8[513] bins
 *   525 uint16  checksum: sum of bytes 4..524, modulo 65536
 * 0 dBFS is the magnitude of a full-scale sine centred on a bin:
 * 32768 * sum(Hann window) / 2 = 32768 * 511.5 / 2. */
#define SPECTRUM_SYNC_LEN    4U
#define SPECTRUM_HDR_LEN     12U
#define SPECTRUM_FRAME_LEN   (SPECTRUM_HDR_LEN + STFT_POSITIVE_BINS + 2U)
#define SPECTRUM_FULL_SCALE  (32768.0f * 511.5f / 2.0f)
#define SPECTRUM_STATS_EVERY 64U   /* about every 2 s */

static uint8_t  SpectrumFrame[SPECTRUM_FRAME_LEN];
static uint32_t SpectrumSeq;
static uint32_t StatCount, StatStftMax, StatStftSum, StatTxMax, StatQueuePeak, StatDroppedLast;

static uint32_t Cycles_ToUs(uint32_t cycles)
{
  return cycles / (SystemCoreClock / 1000000U);
}

static void Spectrum_Reset(void)
{
  /* DWT cycle counter for timing (the M7 DWT needs the lock-access key) */
  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->LAR = 0xC5ACCE55U;
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;

  STFT_Init(&Stft);
  SpectrumSeq = 0U;
  StatCount = StatStftMax = StatStftSum = StatTxMax = StatQueuePeak = 0U;
  StatDroppedLast = PcmQueueDropped;
  PcmQueueTail = PcmQueueHead; /* discard audio queued while the foreground was busy */
}

static void Spectrum_Send(void)
{
  const float *mag = STFT_GetMagnitude(&Stft);
  uint32_t i, sum = 0U;
  uint8_t *p = SpectrumFrame;

  p[0] = 0xA5U; p[1] = 0x5AU; p[2] = 'S'; p[3] = 'F';
  p[4] = (uint8_t)SpectrumSeq;         p[5] = (uint8_t)(SpectrumSeq >> 8);
  p[6] = (uint8_t)(SpectrumSeq >> 16); p[7] = (uint8_t)(SpectrumSeq >> 24);
  p[8] = (uint8_t)STFT_POSITIVE_BINS;  p[9] = (uint8_t)(STFT_POSITIVE_BINS >> 8);
  p[10] = 1U;
  p[11] = 0U;
  for (i = 0U; i < STFT_POSITIVE_BINS; i++)
  {
    float q = 0.0f;
    if (mag[i] > 0.0f)
    {
      q = 2.0f * (20.0f * log10f(mag[i] / SPECTRUM_FULL_SCALE) + 127.5f) + 0.5f;
    }
    p[SPECTRUM_HDR_LEN + i] = (q <= 0.0f) ? 0U : (q >= 255.0f) ? 255U : (uint8_t)q;
  }
  for (i = SPECTRUM_SYNC_LEN; i < SPECTRUM_HDR_LEN + STFT_POSITIVE_BINS; i++)
  {
    sum += p[i];
  }
  p[SPECTRUM_HDR_LEN + STFT_POSITIVE_BINS]      = (uint8_t)sum;
  p[SPECTRUM_HDR_LEN + STFT_POSITIVE_BINS + 1U] = (uint8_t)(sum >> 8);

  Log_Write(SpectrumFrame, SPECTRUM_FRAME_LEN);
}

/**
  * @brief  Foreground: move queued PCM into the STFT; on each new spectrum, send it
  *         (if streaming) and keep timing statistics, printed every ~2 s.
  */
static void Spectrum_Pump(void)
{
  uint32_t tail = PcmQueueTail;
  uint32_t avail = PcmQueueHead - tail;

  __DMB(); /* read the head before the samples it covers */
  if (avail > StatQueuePeak)
  {
    StatQueuePeak = avail;
  }

  while (avail > 0U)
  {
    uint32_t idx = tail & (PCM_QUEUE_SAMPLES - 1U);
    uint32_t n = avail;
    uint32_t t0, dt;

    if (n > (PCM_QUEUE_SAMPLES - idx)) { n = PCM_QUEUE_SAMPLES - idx; } /* contiguous part */
    if (n > STFT_MAX_INPUT_FRAMES)     { n = STFT_MAX_INPUT_FRAMES; }

    t0 = DWT->CYCCNT;
    if (STFT_PushMono(&Stft, &PcmQueue[idx], n))
    {
      dt = DWT->CYCCNT - t0;
      SpectrumSeq++;
      StatCount++;
      StatStftSum += dt;
      if (dt > StatStftMax) { StatStftMax = dt; }

      if (SpectrumStreamOn != 0U)
      {
        t0 = DWT->CYCCNT;
        Spectrum_Send();
        dt = DWT->CYCCNT - t0;
        if (dt > StatTxMax) { StatTxMax = dt; }
      }

      if (StatCount >= SPECTRUM_STATS_EVERY)
      {
        uint32_t dropped = PcmQueueDropped;
        printf("[stft] frame %lu | stft avg %lu us max %lu us | send max %lu us | queue peak %lu of %lu | dropped %lu ms\r\n",
               (unsigned long)SpectrumSeq,
               (unsigned long)Cycles_ToUs(StatStftSum / StatCount),
               (unsigned long)Cycles_ToUs(StatStftMax),
               (unsigned long)Cycles_ToUs(StatTxMax),
               (unsigned long)StatQueuePeak, (unsigned long)PCM_QUEUE_SAMPLES,
               (unsigned long)(dropped - StatDroppedLast));
        StatCount = StatStftMax = StatStftSum = StatTxMax = StatQueuePeak = 0U;
        StatDroppedLast = dropped;
      }
    }
    tail += n;
    avail -= n;
    PcmQueueTail = tail;
  }
}

static uint32_t isqrt64(uint64_t x)
{
  uint64_t r = 0U, bit = 1ULL << 62;

  while (bit > x) { bit >>= 2; }
  while (bit != 0U)
  {
    if (x >= r + bit) { x -= r + bit; r = (r >> 1) + bit; }
    else              { r >>= 1; }
    bit >>= 2;
  }
  return (uint32_t)r;
}

/**
  * @brief  Capture 1 s of PCM, print per-channel statistics, then dump the raw
  *         words as hex between PCM_BEGIN / PCM_END for firmware/tools/pcm_check.py.
  *         Blocks the foreground for about 12 s (UART at 115200); audio keeps running.
  * @retval None
  */
static void PcmCapture_Run(void)
{
  static const char hexdig[] = "0123456789ABCDEF";
  char line[2U*PCM_FRAMES_PER_CB*4U + 3U];
  uint32_t ch, i, f, p;

  printf("[pcm] capturing %lu frames (1 s), make a sound near ONE microphone now\r\n",
         (unsigned long)PCM_CAPTURE_FRAMES);
  UTIL_LCD_DisplayStringAt(0, 260, (uint8_t *)"Capturing PCM (1 s)...     ", CENTER_MODE);

  PcmCaptureFrames = 0U;
  PcmCaptureArmed = 1U;
  while (PcmCaptureArmed != 0U) {}

  UTIL_LCD_DisplayStringAt(0, 260, (uint8_t *)"Sending PCM over UART...   ", CENTER_MODE);

  /* Statistics for both interpretations of each channel. With the PDM filter's
   * high-pass enabled, signed data has a mean near 0; offset-binary near 32768. */
  for (ch = 0U; ch < 2U; ch++)
  {
    int64_t  s_sum = 0;
    uint64_t u_sum = 0U, s_sq = 0U;
    int32_t  s_min = 32767, s_max = -32768;

    for (i = 0U; i < PCM_CAPTURE_FRAMES; i++)
    {
      uint16_t w = PcmCapture[2U*i + ch];
      int32_t  s = (int16_t)w;
      s_sum += s;
      u_sum += w;
      s_sq  += (uint64_t)((int64_t)s * s);
      if (s < s_min) { s_min = s; }
      if (s > s_max) { s_max = s; }
    }
    printf("[pcm] ch%lu as int16: mean %ld min %ld max %ld rms %lu | as uint16: mean %lu\r\n",
           (unsigned long)ch, (long)(s_sum / (int32_t)PCM_CAPTURE_FRAMES),
           (long)s_min, (long)s_max,
           (unsigned long)isqrt64(s_sq / PCM_CAPTURE_FRAMES),
           (unsigned long)(u_sum / PCM_CAPTURE_FRAMES));
  }
  for (i = 0U, p = 0U; i < PCM_CAPTURE_FRAMES; i++)
  {
    if (PcmCapture[2U*i] == PcmCapture[2U*i + 1U]) { p++; }
  }
  printf("[pcm] frames with ch0 == ch1: %lu of %lu\r\n",
         (unsigned long)p, (unsigned long)PCM_CAPTURE_FRAMES);

  /* Raw dump: one line per callback block (16 frames = 32 words), 4 hex digits per word. */
  printf("PCM_BEGIN rate=%lu channels=2 frames=%lu format=u16hex\r\n",
         (unsigned long)AUDIO_FREQUENCY, (unsigned long)PCM_CAPTURE_FRAMES);
  for (f = 0U; f < PCM_CAPTURE_FRAMES; f += PCM_FRAMES_PER_CB)
  {
    p = 0U;
    for (i = 0U; i < 2U*PCM_FRAMES_PER_CB; i++)
    {
      uint16_t w = PcmCapture[2U*f + i];
      line[p++] = hexdig[(w >> 12) & 0xFU];
      line[p++] = hexdig[(w >> 8) & 0xFU];
      line[p++] = hexdig[(w >> 4) & 0xFU];
      line[p++] = hexdig[w & 0xFU];
    }
    line[p++] = '\r';
    line[p++] = '\n';
    line[p]   = '\0';
    fputs(line, stdout);
  }
  printf("PCM_END\r\n");
  printf("[pcm] done. Press joystick SEL to capture again.\r\n");
  UTIL_LCD_DisplayStringAt(0, 260, (uint8_t *)"SEL: capture PCM again     ", CENTER_MODE);
}
/**
  * @}
  */

