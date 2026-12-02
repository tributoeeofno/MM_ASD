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
| Firmware: Serial monitor (ST-LINK COM) | Shows the board's `printf` output (finds the ST-LINK COM port automatically, 115200 8N1) |
| Firmware: Capture PCM (1 s) and analyse | Saves one microphone capture from the board and checks its sample format (see "PCM capture") |

The tasks call `firmware/tools/fw.ps1`, which you can also run directly:

```powershell
.\firmware\tools\fw.ps1 build      # or: flash | all | monitor | capture [-Port COM3]
```

The script finds the newest STM32CubeIDE under `C:\ST`. To use a different install, set `$env:STM32CUBEIDE_DIR` to the folder that contains `plugins`. If PowerShell refuses to run the script, use `powershell -ExecutionPolicy Bypass -File .\firmware\tools\fw.ps1 build`. Only one program can have the COM port open at a time, so stop the serial monitor before you use another terminal program on that port.

## Serial log output

The CM7 firmware sends `printf` output over USART1 (PA9/PA10), which is wired to the ST-LINK virtual COM port. Windows lists it as "STLink Virtual COM Port (COMx)". Settings: 115200 baud, 8N1, no flow control. At reset the board prints a banner with the build time and clock speeds, followed by `[main] ...` status lines. `printf` blocks while it sends, so never call it from an interrupt or audio DMA callback.

## PCM capture

This tool checks the format of the microphone PCM before the STFT is wired in. When the AudioRecord demo starts, it waits 1 s and records 1 s of stereo PCM (16 kHz, 16-bit). The DMA callbacks only copy each 1 ms block into a buffer. The firmware then prints per-channel statistics and dumps the raw words as hex between `PCM_BEGIN` and `PCM_END`. The dump takes about 12 s at 115200 baud, and headphone playback keeps running meanwhile. Press joystick **SEL** to record again.

1. Stop the serial monitor, because only one program can have the COM port open.
2. Run *Firmware: Capture PCM (1 s) and analyse*, or `.\firmware\tools\fw.ps1 capture`.
3. Press joystick SEL on the board, or press RESET and then the Wakeup button. Then tap or scratch near **one** microphone for the next second.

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
- Serial logging over the ST-LINK virtual COM port (USART1, 115200 8N1) works on the board.
- The microphone → STFT handoff is **not implemented**. `stft.c` is compiled into CM7, but nothing calls it yet. The FFT must run from the main loop, not inside the 1 ms DMA callback.
- The PCM sample signedness and channel order coming out of the PDM filter have **not been verified**.
- The host STFT tests have not been run yet.

See `HANDOFF.md` and `Projects/STM32H747I-DISCO/Examples/BSP/CM7/STFT_INTEGRATION.md` for details.
