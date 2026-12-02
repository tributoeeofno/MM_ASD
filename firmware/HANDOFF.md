# STM32H747I-DISCO Microphone + STFT Handoff

**Project root:** firmware\ in the MM_ASD repository (C:\Users\T14s Gen 2\Documents\Projects\FYP\MM_ASD\firmware). This is the only working copy. The original folder C:\Users\T14s Gen 2\Documents\STM32_Projects\Microphone_STFT_Integration is a read-only archive.  
**Handoff prepared:** 2026-12-02 (updated 2026-12-02 after the first on-board run)  
**Firmware baseline:** STM32CubeH7 FW package V1.13.0, BSP STM32H747I-DISCO\Examples\BSP

## 1. Hardware and toolchain

- **Board:** STM32H747I-DISCO.
- **MCU target configured by CubeIDE:** STM32H747XIHx (H747 dual-core Cortex-M7/Cortex-M4; confirm exact package/temperature suffix from board marking/BOM if needed).
- **Core projects:** BSP_CM7 and BSP_CM4 under Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE.
- **IDE/toolchain used for the last verified build:** STM32CubeIDE 2.2.0, GNU Tools for STM32 14.3.rel1, arm-none-eabi-gcc.
- **CM7 ABI:** Cortex-M7, -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb.
- **CM4 ABI:** Cortex-M4, -mfpu=fpv4-sp-d16 -mfloat-abi=hard -mthumb.
- **Driver model:** STM32 HAL and ST BSP APIs are used by the application/audio implementation. The firmware package also contains LL drivers, but this application path does not configure peripherals through LL APIs.
- **Compile settings:** CubeIDE Debug uses GNU C11, -O0, -g3, section garbage collection at link, and BSP/HAL compile definitions including USE_HAL_DRIVER, USE_STM32H747I_DISCO, STM32H747xx and the per-core define.

The workspace preserves the firmware-example relative layout because CubeIDE projects use linked resources such as PARENT-2-PROJECT_LOC for BSP source and PARENT-6-PROJECT_LOC for firmware dependencies:

- Drivers\, Middlewares\, Utilities\ at the new project root.
- Projects\STM32H747I-DISCO\Examples\BSP\CM7, CM4, Common, and STM32CubeIDE\CM7|CM4.
- tests\test_stft.py and tests\stft_host.c.

## 2. Clock configuration

The CM7 app sets the main clocks in Projects\STM32H747I-DISCO\Examples\BSP\CM7\Src\main.c, function SystemClock_Config():

- HSE: 25 MHz, RCC_HSE_ON.
- PLL1: PLLM=5, PLLN=160, PLLP=2, PLLQ=4, PLLR=2, PLLFRACN=0, wide VCO, input range 2.
- SYSCLK source: PLL1; SYSCLKDivider=DIV1, AHBCLKDivider=DIV2.
- Result: SYSCLK 400 MHz (CM7); HCLK 200 MHz (CM4/bus matrix); APB3/APB1/APB2/APB4 each divided by 2 (100 MHz).
- Voltage scale: PWR_REGULATOR_VOLTAGE_SCALE1; flash latency: FLASH_LATENCY_4.
- CSI and SYSCFG clocks are enabled before HAL_EnableCompensationCell().

The BSP audio driver configures PLL2 for SAI clocks in Drivers\BSP\STM32H747I-DISCO\stm32h747i_discovery_audio.c. At 16 kHz, the even-rate branch uses PLL2 M=25, N=344, P=7, Q=1, R=1. SAI1 uses RCC_SAI1CLKSOURCE_PLL2; PDM input SAI4A uses RCC_SAI4ACLKSOURCE_PLL2. Do not change these clock values casually: the main clock setup and audio kernel-clock setup serve different domains.

## 3. Pinout and peripheral assignments

Assignments below are from the BSP files in this tree. “Active” means initialized by the selected AudioRecord_demo; other mappings are BSP capabilities or inactive demo paths.

### Active microphone capture

- Digital microphone on board: AUDIO_IN_DEVICE_DIGITAL_MIC (MP34DT01TR).
- Peripheral: SAI4_Block_A in PDM mode.
- SAI4 clock pins: PE4 FS and PE5 SCK, alternate function GPIO_AF8_SAI4.
- PDM clock input: PE2; data input: PC1. The BSP configures the data input with pull-up and uses GPIO_AF10_SAI4 for the PDM data/clock input function.
- DMA: BDMA, BDMA_Channel1, BDMA_REQUEST_SAI4_A, halfword peripheral and memory alignment, circular mode, high priority. IRQ: BDMA_Channel1_IRQn.
- PDM input buffer: recordPDMBuf, 256 uint16_t words = 512 bytes; aligned to 32 bytes and placed in .RAM_D3 (D3 SRAM, address region beginning at 0x38000000). This location matters because BDMA is limited to its accessible memory domain.
- Audio format requested: 16 kHz, 2 channels, 16-bit PCM. PDM filter: decimation factor 64, mic gain 24, output_samples_number = AudioFreq/1000 = 16.

### Active audio playback path in the demo

- BSP audio out: SAI1_Block_A; codec is WM8994, controlled over I2C4 at AUDIO_I2C_ADDRESS=0x34.
- SAI1 pins: PE4 FS, PE5 SCK, PE6 SD, all AF6; PG7 MCLK AF6.
- DMA: DMA2 Stream1, DMA_REQUEST_SAI1_A, halfword alignment for 16-bit, circular mode. IRQ: DMA2_Stream1_IRQn.
- I2C4 codec bus: PD12 SCL, PD13 SDA, AF4, open-drain.
- The demo initializes audio output and selects headphones, then starts playback of RecPlayback; the PCM buffer is filled by the microphone callbacks.

### BSP mappings present but not active as the microphone STFT path

- Analog audio input is declared as SAI1 Block B on PE3, DMA2 Stream4 / DMA_REQUEST_SAI1_B. It is not the selected digital-microphone input.
- BSP COM1 maps USART1 TX PA9 and RX PA10 AF7. The selected demo does not initialize or use COM1/UART.
- The selected demo does not configure SPI or a general-purpose timer. QSPI, SDMMC, camera, and other BSP examples are in the copied BSP tree, but are not selected in the one-entry BSP_examples[] table in CM7 main.c.
- The Wakeup button is PC13 / EXTI13; LEDs are PI12–PI15. The app initializes the LCD through the BSP and waits for the Wakeup button before starting the demo. Since 2026-12-03 (branch mel-log-features), Wakeup pressed while the demo runs steps to the next output mode instead of leaving the demo; it is polled in the main loop (Button_Service, 20 ms debounce), not in an interrupt.
- HAL's default SysTick is used as the 1 ms HAL time base; there is no application-defined timer schedule.

For other board-level display, QSPI, SD, and camera signal mappings, consult their BSP headers and corresponding optional demo before enabling them. The above is the assignment set relevant to the current audio demo.

## 4. Application architecture and data flow

### CM7 application

- CM7\Src\main.c: MPU/cache setup, HAL init, main clock configuration, LCD and button initialization, and demo selection. Only AudioRecord_demo is enabled in BSP_examples[].
- CM7\Src\audio_record.c: initializes two-channel 16 kHz digital mic capture and audio output; starts PDM DMA; supplies BSP_AUDIO_IN_HalfTransfer_CallBack, BSP_AUDIO_IN_TransferComplete_CallBack, and error callback. It converts PDM to PCM through BSP_AUDIO_IN_PDMToPCM().
- Drivers\BSP\STM32H747I-DISCO\stm32h747i_discovery_audio.c/.h: configures SAI, audio DMA, PDM filters, and BSP callbacks. PDM filter implementation is linked from the firmware package's prebuilt CM7 PDM library.
- CM7\Src\stm32h7xx_it.c: interrupt dispatch to HAL/BSP handlers.
- CM7\Src\stft.c and CM7\Inc\stft.h: portable radix-2, 1024-point floating-point STFT. Called from the foreground loop in audio_record.c (Spectrum_Pump), fed from the PCM queue.
- tests\test_stft.py: compares the C implementation against a NumPy reference; tests\stft_host.c is the host harness.
- CM7\STFT_INTEGRATION.md: module/API notes and PCM facts for a later integration step.

### CM4 application

CM4 has its own main.c, interrupt and MSP sources, linker script, startup code, Debug build and ELF. Its CubeIDE project exists to support the dual-core BSP example/launch configuration; microphone acquisition and STFT are CM7 responsibilities.

### PCM callback shape

At 16 kHz, each PDM half/full callback covers 1 ms: 16 output sample frames per channel. The PDM input buffer is 256 halfwords, split into two 128-halfword regions. The callback converts each region and advances playbackPtr by 32 halfwords (16 frames × two channels) in the 4096-frame ring buffer RecPlayback.

The BSP's PDM conversion loops over channels and calls the prebuilt PDM_Filter() with output pointers offset by channel index. The intended PCM interface is two-channel 16-bit data. Measured on the board on 2026-12-02 (fw.ps1 capture, 1 s at 16 kHz): the PCM is **signed int16** (mean about 5, offset-binary reading 59x rougher), and **ch0 and ch1 are bit-identical** (16000 of 16000 frames). Both PDM byte lanes therefore carry the same bitstream, so in practice the input is mono. Use channel 0. Stereo or direction-of-arrival processing is not possible as configured. Whether the board has one microphone on PC1, or two that both drive the same clock edge, is unconfirmed: check UM2411 and the schematic.

Evidence: the two 1 s captures this conclusion is based on are committed in firmware\captures (each a hex dump .txt from fw.ps1 capture plus the .wav that pcm_check.py made from it). Re-run the analysis with `python firmware\tools\pcm_check.py firmware\captures\<file>.txt --wav <somewhere else>.wav` (without --wav it overwrites the committed .wav).

| Capture | Level (ch0 RMS, peak) | Signedness | ch0 == ch1 |
|---|---|---|---|
| pcm_20261202_192305 | -35.8 dBFS, peak 2251 | signed int16; offset-binary reading 58.7x rougher | 16000 of 16000 frames, correlation 1.000 at lag 0 |
| pcm_20261202_193603 | -30.5 dBFS, peak 6831 | signed int16; offset-binary reading 33.2x rougher | 16000 of 16000 frames, correlation 1.000 at lag 0 |

## 5. STFT design and integration constraints

- Constants in stft.h: frame/FFT length 1024, hop 512, positive bins 513, nominal sample rate 16000 Hz, maximum push 512 input frames/call.
- STFT_Init() zeros state and creates a symmetric Hann window matching NumPy hanning (endpoints zero).
- STFT_PushMono() accepts signed int16_t PCM. STFT_PushInterleaved() selects one channel from signed interleaved PCM frames. Each performs FFT work synchronously and can return true when a spectrum is ready.
- Output arrays: magnitude and power for bins 0–512. The forward FFT is unnormalized; there is no one-sided doubling, division by N, Mel filterbank, log compression, or dynamic filter selection.
- The handle contains frame, window and FFT work arrays plus magnitude/power arrays; allocate it in static/long-lived storage, not on a small stack.
- Never call either push function from a DMA callback. The callback's acquisition deadline is 1 ms, and the STFT call runs the full FFT. Implemented 2026-12-02 in audio_record.c: PcmBlock_Ready() (DMA callback context) copies channel 0 of each 1 ms block into PcmQueue, a 4096-sample single-producer/single-consumer ring with free-running head/tail indices and a __DMB() before publishing the head. If the queue is full the block is dropped and counted. The foreground loop's Spectrum_Pump() feeds contiguous chunks of at most 512 samples to STFT_PushMono(). On each spectrum it optionally sends a binary frame to the PC (Spectrum_Send) and keeps DWT cycle-count timing statistics, printed as [stft] lines every 64 frames. Measured at -O0: STFT 2.3 ms per frame, frame send 6.0 ms at 921600 baud, queue peak 144 of 4096, no dropped audio.

## 6. Design decisions and hardware considerations

1. **Keep the vendor BSP acquisition path:** the copied demo's PDM DMA and conversion callbacks remain in place; STFT is isolated as a separate module until its input format and handoff are confirmed.
2. **D3 SRAM for PDM DMA:** recordPDMBuf is placed in .RAM_D3 because the BSP comment states BDMA used by SAI4 must use this memory domain.
3. **Explicit D-cache maintenance:** the CM7 invalidates cache for DMA-written PDM data before CPU conversion, then cleans cache for CPU-written PCM used by output DMA. Buffers are 32-byte aligned. Do not remove or move this maintenance without re-evaluating cache-line ownership and DMA visibility.
4. **No FFT in interrupt context:** avoids extending the audio DMA callback with the 1024-point floating-point FFT.
5. **Portable STFT implementation:** no CMSIS-DSP dependency was introduced; this keeps the module host-testable but means performance should be measured on target before real-time use.
6. **Preserve dual-core project and relative links:** both CM7 and CM4 projects plus firmware dependencies are retained so startup/link resources resolve in the expected CubeIDE layout.

## 7. Problems, attempted approaches, and hardware quirks

### Build/linker issue

The first generated Make link attempt in the copied tree returned the generic Error -1; direct Arm GCC linking with the copied linker script succeeded. The generated link rules were corrected in the copy only to use -T"../STM32H747XIHX_FLASH.ld", relative to each core's Debug directory. Clean Make builds for both cores subsequently succeeded. The original failure's full compiler stderr was not saved, so there is no lower-level linker diagnostic to quote.

The actual CubeIDE .cproject linker setting still points to the project-root linker script. The relative Make path is correct when the generated Makefile runs from its Debug directory. If CubeIDE regenerates the Makefiles and the failure returns, compare the emitted -T argument and current working directory first.

### Debug launch log path (resolved)

BSP_CM7.launch and BSP_CM4.launch used to set an ST-Link GDB server log path inside the original STM32Cube firmware repository. In the MM_ASD copy, both `log_file` values are now empty (logging was disabled anyway). If you turn on GDB server logging, choose a path under the ignored Debug\ folder. Do not save debug logs into the STM32Cube firmware repository.

### Hardware-specific facts and unresolved checks

- BDMA memory reachability and CM7 D-cache coherency are the main hardware constraints evidenced by the source.
- No separate hardware defect/fix has been recorded in this integration work.
- On 2026-12-02 both cores were flashed to the board and run. The LCD starts, and the AudioRecord demo plays the digital microphones back to the headphones. This confirms the PDM/SAI4/BDMA capture, D3 buffer placement, cache maintenance and SAI1 playback on hardware.
- PCM format verified 2026-12-02: signed int16, and both channels identical (effectively mono; use ch0). The capture tool is fw.ps1 capture with tools\pcm_check.py; see README "PCM capture".
- The CM7 ELF contains a loadable `.RAM_D3` segment at 0x38000000 (RAM, not flash). For STM32_Programmer_CLI, flash a .hex made with `objcopy -R .RAM_D3` (see section 9).
- Factory option bytes were confirmed on this board: BCM7=1, BCM4=1, BOOT_CM7_ADD0=0x08000000, BOOT_CM4_ADD0=0x08100000, RDP level 0.

### Approaches not used / not successful

- The initial generated Make link did not complete; the Make link-script path was adjusted as above.
- Python STFT tests were not run because Python was unavailable in the build environment. The test script also needs NumPy and a host C compiler (cc, gcc, or clang); availability of those packages has not been established.
- No attempt was made to put FFT work into the DMA callback, alter the PDM acquisition path, or change clock/DMA/linker-script contents.

## 8. Current status

### Working / verified

- Complete BSP example and required firmware dependency directories are copied into the new project.
- CM7 and CM4 compile and link with the normal generated Make build after clean (0 warnings).
- Microphone -> STFT runs in real time on the board (2026-12-02): the PCM queue, foreground STFT and spectrum streaming to the PC (tools\spectro_view.py) work, with 31.2 frames/s received, 0 missing, 0 bad checksums and 0 ms of dropped audio.
- Mel filterbank + biased log (2026-12-03, branch mel-log-features): CM7\Src\mel.c / CM7\Inc\mel.h, 128 Slaney Mel filters on |X|^2, ln(S + 1), run on every frame in the main loop (0.12 ms). Spec: FEATURE_SPEC.md (provisional). Validated on the host and on the board: validation\summary.md.
- Runtime output modes 0..4 (raw PCM, |X|, |X|^2, Mel, log-Mel; default 4): serial M0..M4 / N / ?, the Wakeup button, LCD display. The stream frame header carries the mode, a frame counter and the element count (format in audio_record.c above Stream_Send, and FEATURE_SPEC.md).
- CubeIDE: CM7\Src\mel.c is a linked resource in STM32CubeIDE\CM7\.project (Example/User/CM7/mel.c). The gitignored Debug makefiles were regenerated by hand on this machine; on a fresh checkout, build once in CubeIDE so it regenerates them with mel.c.
- Both cores flashed with STM32_Programmer_CLI and verified. The board runs: the LCD starts, and microphone → headphone playback works (2026-12-02).
- The launch configurations' GDB log path is cleared.

### Not yet verified or implemented

- Python/NumPy/C-host STFT tests remain unrun (tests\test_stft.py paths are now fixed for this layout).
- STFT numerical correctness on the target has not been compared with a reference (the host test compares stft.c compiled for the PC). The spectrogram looks plausible (room noise, taps).
- PCM format confirmed: signed int16, both channels identical (mono). The microphone count on the PDM line is not confirmed from documentation.
- printf logging to the ST-LINK virtual COM port is implemented: CM7 main.c, Log_Init(), USART1 PA9/PA10, 921600 8N1 (LOG_BAUDRATE in main.h) with the 8-byte RX FIFO enabled. The PC sends single-byte commands, polled by Log_GetChar(): S (start the demo, or start streaming), X (stop streaming), C (PCM capture), M followed by a digit 0..4 (set the output mode), N (next mode), ? (status). Binary frames go out through Log_Write(). It works on the board, and the host shows the port as "STLink Virtual COM Port (COM3)". Do not call printf from ISR/DMA callbacks, because it blocks.

## 9. Build, flash, and debug

### CubeIDE

1. Import/open the CM7 and CM4 projects from Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE\CM7 and CM4 (retain their locations relative to the new project root).
2. Build BSP_CM7 and BSP_CM4. The generated outputs are CM7\Debug\BSP_CM7.elf and CM4\Debug\BSP_CM4.elf.
3. For on-board execution, connect ST-LINK over SWD, build both cores, and use the CM7 multi-core launch configuration. The launch configuration is set up to download/load symbols for both core ELFs.
4. For debugging, use CubeIDE Debug on BSP_CM7.launch; it stops at main and uses ST-LINK GDB Server. Confirm the project names in the launch's load list remain BSP_CM4 and BSP_CM7.

### Command-line build and flash (PowerShell)

See firmware\README.md, section "Command-line build and flash", for the full verified steps. In short:

- CubeIDE must build each project once, so that it writes the Makefiles into CM7\Debug and CM4\Debug. Debug\ is gitignored, so a fresh clone has none.
- After that, `make -C <core>\Debug all` with the CubeIDE-bundled make and arm-none-eabi-gcc on PATH, then `arm-none-eabi-objcopy -O ihex -R .RAM_D3`, then `STM32_Programmer_CLI -c port=SWD mode=UR -w BSP_CM4.hex -v -w BSP_CM7.hex -v -rst`.

To run the host comparison when dependencies are installed:

    python -m pip install numpy
    python .\tests\test_stft.py

The Python test script invokes a host C compiler itself; install/use gcc or clang on PATH as well. These are host tests, separate from the STM32 cross build.

Always program both cores: CM7 to bank 1 (0x08000000) and CM4 to bank 2 (0x08100000). Do not assume that programming CM7 alone starts the CM4 image. The STM32_Programmer_CLI procedure in README.md was validated on the board on 2026-12-02.

## 10. Useful source locations

- CM7 app/main and clock: Projects\STM32H747I-DISCO\Examples\BSP\CM7\Src\main.c
- Mic/PDM/DMA callbacks and ring buffer: Projects\STM32H747I-DISCO\Examples\BSP\CM7\Src\audio_record.c
- STFT interface/algorithm: Projects\STM32H747I-DISCO\Examples\BSP\CM7\Inc\stft.h, CM7\Src\stft.c
- Mel + log: CM7\Inc\mel.h, CM7\Src\mel.c, generated table CM7\Inc\mel_fb_slaney128.h (tools\gen_mel_table.py)
- Board audio pin/DMA mapping: Drivers\BSP\STM32H747I-DISCO\stm32h747i_discovery_audio.h
- SAI/PDM implementation and PLL2 setup: Drivers\BSP\STM32H747I-DISCO\stm32h747i_discovery_audio.c
- PDM-to-PCM converter configuration: same file, BSP_AUDIO_IN_PDMToPCM_Init() and BSP_AUDIO_IN_PDMToPCM()
- Linker scripts: Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE\CM7\STM32H747XIHX_FLASH.ld and CM4 equivalent.
- STFT host tests: tests\test_stft.py, tests\stft_host.c. Mel host tests: tests\test_mel.py, tests\mel_host.c, tests\mel_reference.py.
