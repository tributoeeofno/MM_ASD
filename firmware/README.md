# Firmware: audio capture + STFT (STM32H747I-DISCO)

This folder contains the on-device front end of the MM_ASD acoustic anomaly detection pipeline. It captures audio from the board's on-board digital MEMS microphone and computes a short-time Fourier transform (STFT). Later stages of the pipeline (features, model inference) build on this STFT output.

## Hardware and toolchain

| Item | Version |
|---|---|
| Board | STM32H747I-DISCO (STM32H747XIHx, dual core: Cortex-M7 @ 400 MHz + Cortex-M4 @ 200 MHz) |
| IDE | STM32CubeIDE 2.2.0 |
| Compiler | GNU Tools for STM32 14.3.rel1 (arm-none-eabi-gcc 14.3.1) |
| Firmware package | STM32CubeH7 V1.13.0 (HAL + BSP); the base is ST's `Examples/BSP` example |
| Audio library | ST PDM-to-PCM filter, prebuilt (`libPDMFilter_CM7_GCC_wc32.a`) |

## Folder layout

```
firmware/
├── Drivers/          ST vendor code: CMSIS, STM32H7xx HAL, board BSP and components
├── Middlewares/      ST audio add-on: PDM filter headers and prebuilt .a libraries
├── Utilities/        ST LCD, font and CPU utilities used by the BSP
├── Projects/STM32H747I-DISCO/Examples/BSP/
│   ├── CM7/          Application code for the Cortex-M7 (main.c, audio_record.c, stft.c/.h, STFT_INTEGRATION.md)
│   ├── CM4/          Application code for the Cortex-M4 (minimal; acquisition and STFT run on CM7)
│   ├── Common/       Shared system_stm32h7xx.c
│   └── STM32CubeIDE/
│       ├── CM7/      BSP_CM7 project: .project, .cproject, linker script, startup, BSP_CM7.launch
│       └── CM4/      BSP_CM4 project: same for the Cortex-M4
├── tests/            Host-side STFT check (test_stft.py, stft_host.c)
├── tools/            fw.ps1 (build/flash/monitor/capture), spectro_view.py (live spectrogram), pcm_check.py
└── HANDOFF.md        Detailed engineering notes: clocks, pins, DMA, design decisions, open issues
```

**Do not flatten or reorganise this layout.** The CubeIDE projects find their sources through relative linked resources such as `PARENT-2-PROJECT_LOC` (up to `Examples/BSP`) and `PARENT-6-PROJECT_LOC` (up to `firmware/`), and through relative include paths like `../../../../../../../Drivers/...`. If you move any of these folders, the projects stop building.

## Building in STM32CubeIDE

1. Open STM32CubeIDE 2.2.0 with a **dedicated** workspace folder outside the repo (for example `C:\Users\<you>\STM32CubeIDE\workspace_mm_asd`). Eclipse refuses to import a project whose name already exists in the workspace. If you have ever imported ST's own `BSP` example, that workspace already contains `BSP_CM7`/`BSP_CM4`.
2. **File → Import → General → Existing Projects into Workspace**. Choose `firmware\Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE` as the root directory and select both **BSP_CM7** and **BSP_CM4**. Leave *Copy projects into workspace* **unchecked**.
3. Build both projects (Debug configuration). The outputs are `STM32CubeIDE\CM7\Debug\BSP_CM7.elf` and `STM32CubeIDE\CM4\Debug\BSP_CM4.elf`. `Debug/` is ignored by Git.
4. To run it on the board, connect the ST-LINK USB port and use the multi-core launch configuration `BSP_CM7.launch`. It downloads both the CM4 and CM7 images.

## VS Code tasks and `tools/fw.ps1`

If you open the **repository root** in VS Code, these tasks are available under *Terminal → Run Task* (`Ctrl+Shift+B` runs Build):

| Task | What it does |
|---|---|
| Firmware: Build | `make` for CM7 and CM4, then converts both to `.hex` |
| Firmware: Flash | Programs CM4 + CM7 over ST-LINK, verifies and resets |
| Firmware: Build + Flash | Both, in that order |
| Firmware: Serial monitor (ST-LINK COM) | Shows the board's `printf` output (finds the ST-LINK COM port automatically, 921600 8N1) |
| Firmware: Live spectrogram (STFT) | Streams the board's STFT frames to the PC and shows them live (see "Live spectrogram") |
| Firmware: Capture PCM (1 s) and analyse | Saves one microphone capture from the board and checks its sample format (see "PCM capture") |

The tasks call `firmware/tools/fw.ps1`, which you can also run directly:

```powershell
.\firmware\tools\fw.ps1 build      # or: flash | all | monitor | capture [-Port COM3]
```

The script finds the newest STM32CubeIDE under `C:\ST`. To use a different install, set `$env:STM32CUBEIDE_DIR` to the folder that contains `plugins`. If PowerShell refuses to run the script, use `powershell -ExecutionPolicy Bypass -File .\firmware\tools\fw.ps1 build`. Only one program can have the COM port open at a time, so stop the serial monitor before you use another terminal program on that port.

## Serial log output

The CM7 firmware sends `printf` output over USART1 (PA9/PA10), which is wired to the ST-LINK virtual COM port. Windows lists it as "STLink Virtual COM Port (COMx)". Settings: **921600 baud** (`LOG_BAUDRATE` in `CM7/Inc/main.h`), 8N1, no flow control. At reset the board prints a banner with the build time and clock speeds, followed by `[main] ...` status lines. `printf` blocks while it sends, so never call it from an interrupt or audio DMA callback.

The PC can also send single-character commands over the same port. The tools below use them, so you rarely type them yourself:

| Command | At the start screen | While the audio demo runs |
|---|---|---|
| `S` | Starts the demo (same as the Wakeup button) | Starts streaming STFT frames |
| `X` | — | Stops streaming |
| `C` | — | Takes a 1 s PCM capture (same as joystick SEL) |

While the demo runs, the board prints a `[stft] ...` line about every 2 s. It shows the frame count, STFT time, frame send time, queue peak and any dropped audio.

## Live spectrogram

The CM7 runs the STFT continuously while the audio demo runs. The DMA callbacks copy channel 0 of each 1 ms block into a 4096-sample queue. The main loop feeds the queue to `STFT_PushMono` (1024-point Hann window, hop 512), producing 513 bins (0–8 kHz, 15.625 Hz apart) every 32 ms. When streaming is on, each spectrum goes to the PC as a 527-byte binary frame. Each frame has a sync header and sequence number, one byte per bin (dBFS in 0.5 dB steps), and a checksum. The format is documented above `Spectrum_Send()` in `audio_record.c`.

One-time setup, in the project virtual environment:

```powershell
.\.venv\Scripts\python -m pip install -r firmware\tools\requirements.txt
```

Then run *Firmware: Live spectrogram (STFT)*, or:

```powershell
.\.venv\Scripts\python firmware\tools\spectro_view.py                 # live window; close it to stop
.\.venv\Scripts\python firmware\tools\spectro_view.py --save run1.npz # also save every frame
.\.venv\Scripts\python firmware\tools\spectro_view.py --headless 10   # no window: 10 s, then a summary
```

The viewer starts the demo and the stream itself, so you don't need to press Wakeup. It shows a 10 s scrolling spectrogram and the latest spectrum. The board's log lines appear in the terminal. The title counts missing frames (gaps in the sequence numbers) and frames rejected by the checksum. `--save` writes `dbfs` (frames × 513, dBFS), `seq`, `sample_rate`, `hop` and `fft_size` to an `.npz` file. Other options: `--seconds`, `--floor`/`--ceil` (colour range in dBFS) and `--port`.

0 dBFS is a full-scale sine centred on a bin. Values at or below −127.5 dBFS are clipped to −127.5.

Measured on the board (Debug build, `-O0`, 2026-12-02):

| | |
|---|---|
| STFT (window + 1024-point FFT + magnitude) | 2.3 ms per frame |
| Sending one frame at 921600 baud | 6.0 ms |
| Busy time per 32 ms hop while streaming | ~26% |
| Queue peak | 144 of 4096 samples |
| Spectra received / dropped audio | 31.2 per second; 0 missing, 0 ms dropped |

## PCM capture

This tool checks the raw microphone PCM format. It confirmed signed int16, and showed that both channels are identical. It records 1 s of stereo PCM (16 kHz, 16-bit). The DMA callbacks only copy each 1 ms block into a buffer. The firmware then prints per-channel statistics and dumps the raw words as hex between `PCM_BEGIN` and `PCM_END`. The dump takes about 1.5 s, and headphone playback keeps running meanwhile. The STFT restarts on fresh audio after the dump.

1. Stop the serial monitor and the spectrogram viewer, because only one program can have the COM port open.
2. Run *Firmware: Capture PCM (1 s) and analyse*, or `.\firmware\tools\fw.ps1 capture`. The script starts the demo if needed and requests the capture with the `C` command. Joystick SEL on the board also takes a capture.
3. When `[pcm] capturing` appears, tap or scratch near **one** microphone for the next second.

The script saves the dump to `firmware/captures/pcm_<time>.txt`, which Git ignores. It then runs `tools/pcm_check.py`, which needs only Python's standard library. The report shows:

- **Signedness:** int16 or offset-binary. The correct reading is the smooth one; the wrong one wraps at every zero crossing.
- **Channels:** each channel's level, whether the two channels are copies, the correlation and delay between them, and which channel was louder (so which PDM byte lane carries the microphone you tapped).
- **WAV:** a `.wav` file next to the capture, so you can listen to it.

## Command-line build and flash

This needs no CubeIDE GUI, but **CubeIDE must have built both projects once** (steps 1–3 above). That build writes the Makefiles into each `Debug\` folder, and `Debug\` is not in Git. Run the build again in CubeIDE whenever you add or remove source files, so the Makefiles stay current.

The tools come bundled with CubeIDE. Adjust the plugin folder names if your CubeIDE version differs. Run this in PowerShell from the repository root:

```powershell
$plug = 'C:\ST\STM32CubeIDE_2.2.0\STM32CubeIDE\plugins'
$env:Path = "$plug\com.st.stm32cube.ide.mcu.externaltools.gnu-tools-for-stm32.14.3.rel1.win32_1.0.100.202602081740\tools\bin;" +
            "$plug\com.st.stm32cube.ide.mcu.externaltools.make.win32_2.2.200.202604021615\tools\bin;$env:Path"
$prog = "$plug\com.st.stm32cube.ide.mcu.externaltools.cubeprogrammer.win32_2.2.500.202603051304\tools\bin\STM32_Programmer_CLI.exe"
$ide  = (Resolve-Path 'firmware\Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE').Path

# 1. Build both cores
make -C "$ide\CM7\Debug" all
make -C "$ide\CM4\Debug" all

# 2. Convert to .hex. -R .RAM_D3 drops the RAM-only DMA buffer section at 0x38000000,
#    which the programmer cannot write to flash.
arm-none-eabi-objcopy -O ihex -R .RAM_D3 "$ide\CM7\Debug\BSP_CM7.elf" "$ide\CM7\Debug\BSP_CM7.hex"
arm-none-eabi-objcopy -O ihex -R .RAM_D3 "$ide\CM4\Debug\BSP_CM4.elf" "$ide\CM4\Debug\BSP_CM4.hex"

# 3. Check the connection (should report Device ID 0x450), then flash both cores, verify and reset
& $prog -c port=SWD mode=UR
& $prog -c port=SWD mode=UR -w "$ide\CM4\Debug\BSP_CM4.hex" -v -w "$ide\CM7\Debug\BSP_CM7.hex" -v -rst
```

Always flash **both** cores: CM7 goes to bank 1 (0x08000000) and CM4 to bank 2 (0x08100000). Both cores boot with the board's factory option bytes (BCM7 = BCM4 = 1). Check them with `& $prog -c port=SWD -ob displ`.

After a reset, the LCD shows the BSP demo screen. Press **Wakeup** to start the audio record demo, and listen on headphones.

## Host STFT tests

The host test compiles `stft.c` with a desktop C compiler and compares its output against NumPy.

```
python -m pip install numpy
# a host gcc or clang must be on PATH (e.g. MSYS2/MinGW on Windows)
python tests\test_stft.py
```

## Current status

- Both cores (BSP_CM7 and BSP_CM4) compile and link without warnings.
- **Runs on the board** (verified 2026-12-02). Both cores were flashed with STM32_Programmer_CLI, the LCD starts, and microphone → headphone playback works in the AudioRecord demo.
- Serial logging and commands over the ST-LINK virtual COM port (USART1, 921600 8N1) work on the board.
- PCM format verified on the board: **signed int16**, and both channels are identical (effectively mono). Channel 0 is used.
- **Microphone → STFT runs in real time on the board.** The DMA callbacks copy into a queue, and the main loop runs the STFT. Frames stream to the PC (`tools/spectro_view.py`) with no loss: STFT 2.3 ms, about 26% busy while streaming.
- The host STFT tests (`tests/test_stft.py`, comparing `stft.c` against NumPy) have not been run yet.

See `HANDOFF.md` and `Projects/STM32H747I-DISCO/Examples/BSP/CM7/STFT_INTEGRATION.md` for details.
