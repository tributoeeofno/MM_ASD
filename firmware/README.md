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

1. Open STM32CubeIDE 2.2.0 with any workspace folder (keep it outside the repo).
2. **File → Import → General → Existing Projects into Workspace**. Choose `firmware\Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE` as the root directory and select both **BSP_CM7** and **BSP_CM4**. Leave *Copy projects into workspace* **unchecked**.
3. Build both projects (Debug configuration). The outputs are `STM32CubeIDE\CM7\Debug\BSP_CM7.elf` and `STM32CubeIDE\CM4\Debug\BSP_CM4.elf`. `Debug/` is ignored by Git.
4. To run it on the board, connect the ST-LINK USB port and use the multi-core launch configuration `BSP_CM7.launch`. It downloads both the CM4 and CM7 images.

## Host STFT tests

The host test compiles `stft.c` with a desktop C compiler and compares its output against NumPy.

```
python -m pip install numpy
# a host gcc or clang must be on PATH (e.g. MSYS2/MinGW on Windows)
python tests\test_stft.py
```

## Current status

- Both cores (BSP_CM7 and BSP_CM4) compile and link without warnings.
- Not yet run on the board. Recording and playback still need confirming on hardware.
- The microphone → STFT handoff is **not implemented**. `stft.c` is compiled into CM7, but nothing calls it yet. The FFT must run from the main loop, not inside the 1 ms DMA callback.
- The PCM sample signedness and channel order coming out of the PDM filter have **not been verified**.
- The host STFT tests have not been run yet.

See `HANDOFF.md` and `Projects/STM32H747I-DISCO/Examples/BSP/CM7/STFT_INTEGRATION.md` for details.
