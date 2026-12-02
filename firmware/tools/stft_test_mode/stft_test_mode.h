/* Turns on STFT_TEST_MODE in CM7/Src/audio_record.c.
 *
 * This folder is NOT on the project's include path. `fw.ps1 build -TestMode`
 * adds it through the CPATH environment variable for that build only, so the
 * normal build (CubeIDE or `fw.ps1 build`) never sees this file and stays
 * identical to the production firmware. See "Reproduce" in firmware/validation/summary.md.
 */
#ifndef STFT_TEST_MODE_H
#define STFT_TEST_MODE_H

#define STFT_TEST_MODE 1

#endif /* STFT_TEST_MODE_H */
