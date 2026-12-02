<#
.SYNOPSIS
  Build, flash and monitor the STM32H747I-DISCO firmware from the command line.

.DESCRIPTION
  Uses the GNU toolchain, make and STM32_Programmer_CLI bundled with STM32CubeIDE.
  Nothing needs to be on PATH. The script looks for the newest CubeIDE installed
  under C:\ST, or uses the folder in $env:STM32CUBEIDE_DIR if you set it (the folder
  that contains 'plugins').

  Prerequisite: CubeIDE has built BSP_CM7 and BSP_CM4 once, so that their Debug\
  folders contain the generated Makefiles (see firmware\README.md).

.EXAMPLE
  .\firmware\tools\fw.ps1 build
  .\firmware\tools\fw.ps1 flash
  .\firmware\tools\fw.ps1 all          # build + flash
  .\firmware\tools\fw.ps1 monitor      # print the board's printf output; Ctrl+C to stop
  .\firmware\tools\fw.ps1 monitor -Port COM5
  .\firmware\tools\fw.ps1 capture      # save one PCM dump from the board and analyse it
  .\firmware\tools\fw.ps1 capture -Mode 4 -Seconds 10   # save 10 s of output mode 4 (log-Mel): NPY + CSV + JSON
  .\firmware\tools\fw.ps1 all -TestMode   # STFT validation firmware (STFT_TEST_MODE=1)
#>
param(
  [Parameter(Position = 0, Mandatory = $true)]
  [ValidateSet('build', 'flash', 'all', 'monitor', 'capture')]
  [string]$Action,

  [string]$Port = '',
  [int]$Baud = 921600,

  # capture: output mode to save (0 PCM, 1 |X|, 2 |X|^2, 3 Mel, 4 log-Mel) with tools\stream_capture.py.
  # Without -Mode, capture takes the 1 s PCM hex dump analysed by pcm_check.py (as before).
  [ValidateRange(-1, 4)]
  [int]$Mode = -1,
  [double]$Seconds = 5,

  # Build the STFT validation firmware: adds tools\stft_test_mode to the compiler's
  # include path (CPATH), which defines STFT_TEST_MODE 1 in audio_record.c.
  [switch]$TestMode
)

$ErrorActionPreference = 'Stop'
$IdeProjects = Join-Path $PSScriptRoot '..\Projects\STM32H747I-DISCO\Examples\BSP\STM32CubeIDE' | Resolve-Path | ForEach-Object Path
$Cores = @('CM7', 'CM4')

function Find-CubeIde {
  if ($env:STM32CUBEIDE_DIR) { return $env:STM32CUBEIDE_DIR }
  $ide = Get-ChildItem 'C:\ST' -Directory -Filter 'STM32CubeIDE_*' -ErrorAction SilentlyContinue |
         Sort-Object Name -Descending | Select-Object -First 1
  if (-not $ide) { throw "STM32CubeIDE not found under C:\ST. Set STM32CUBEIDE_DIR to the folder that contains 'plugins'." }
  return (Join-Path $ide.FullName 'STM32CubeIDE')
}

function Find-ToolDir([string]$pattern) {
  $plugins = Join-Path (Find-CubeIde) 'plugins'
  $dir = Get-ChildItem $plugins -Directory -Filter $pattern | Sort-Object Name -Descending | Select-Object -First 1
  if (-not $dir) { throw "No CubeIDE plugin matching '$pattern' in $plugins" }
  return (Join-Path $dir.FullName 'tools\bin')
}

function Use-Toolchain {
  $gcc  = Find-ToolDir 'com.st.stm32cube.ide.mcu.externaltools.gnu-tools-for-stm32.*.win32_*'
  $make = Find-ToolDir 'com.st.stm32cube.ide.mcu.externaltools.make.win32_*'
  $env:Path = "$gcc;$make;$env:Path"
}

function Get-Programmer {
  return (Join-Path (Find-ToolDir 'com.st.stm32cube.ide.mcu.externaltools.cubeprogrammer.win32_*') 'STM32_Programmer_CLI.exe')
}

function Set-BuildMode {
  # make cannot see a change of CPATH, so recompile the file that reads the flag
  # whenever the mode differs from the last build (recorded in Debug\.build_mode).
  $mode = if ($TestMode) { 'test' } else { 'normal' }
  $debug = Join-Path $IdeProjects 'CM7\Debug'
  $stamp = Join-Path $debug '.build_mode'
  $last = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { '' }
  if ($last -ne $mode) {
    Remove-Item (Join-Path $debug 'Example\User\CM7\audio_record.o') -ErrorAction SilentlyContinue
  }
  # 'unknown' until this build succeeds, so a failed build forces a recompile next time.
  if (Test-Path $debug) { Set-Content -Path $stamp -Value 'unknown' -Encoding ascii }
  if ($TestMode) {
    $env:CPATH = Join-Path $PSScriptRoot 'stft_test_mode'
    Write-Host '==> STFT_TEST_MODE build (validation firmware, not for normal use)' -ForegroundColor Yellow
  } else {
    Remove-Item Env:\CPATH -ErrorAction SilentlyContinue
  }
  return $stamp, $mode
}

function Invoke-Build {
  Use-Toolchain
  $stamp, $mode = Set-BuildMode
  foreach ($core in $Cores) {
    $debug = Join-Path $IdeProjects "$core\Debug"
    if (-not (Test-Path (Join-Path $debug 'makefile'))) {
      throw "$debug\makefile is missing. Build BSP_$core once in STM32CubeIDE first (see firmware\README.md)."
    }
    Write-Host "==> Building $core" -ForegroundColor Cyan
    & make -j8 -C $debug all
    if ($LASTEXITCODE -ne 0) { throw "make failed for $core (exit $LASTEXITCODE)" }

    # .RAM_D3 is the RAM-only PDM DMA buffer at 0x38000000; the programmer cannot write it to flash.
    & arm-none-eabi-objcopy -O ihex -R .RAM_D3 (Join-Path $debug "BSP_$core.elf") (Join-Path $debug "BSP_$core.hex")
    if ($LASTEXITCODE -ne 0) { throw "objcopy failed for $core" }
  }
  Set-Content -Path $stamp -Value $mode -Encoding ascii
  & arm-none-eabi-size (Join-Path $IdeProjects 'CM7\Debug\BSP_CM7.elf') (Join-Path $IdeProjects 'CM4\Debug\BSP_CM4.elf')
}

function Invoke-Flash {
  $hex7 = Join-Path $IdeProjects 'CM7\Debug\BSP_CM7.hex'
  $hex4 = Join-Path $IdeProjects 'CM4\Debug\BSP_CM4.hex'
  foreach ($h in $hex7, $hex4) { if (-not (Test-Path $h)) { throw "$h not found. Run the build first." } }
  Write-Host '==> Flashing CM4 (0x08100000) and CM7 (0x08000000)' -ForegroundColor Cyan
  # Always program both cores; each .hex carries its own bank address.
  & (Get-Programmer) -c port=SWD mode=UR -w $hex4 -v -w $hex7 -v -rst
  if ($LASTEXITCODE -ne 0) { throw "STM32_Programmer_CLI failed (exit $LASTEXITCODE). Is the board connected?" }
}

function Find-StlinkPort {
  $dev = Get-CimInstance Win32_PnPEntity |
         Where-Object { $_.Name -match 'STLink Virtual COM Port \((COM\d+)\)' } | Select-Object -First 1
  if (-not $dev) { throw 'No ST-LINK virtual COM port found. Is the board connected? Or pass -Port COMx.' }
  [void]($dev.Name -match '\((COM\d+)\)')
  return $Matches[1]
}

function Invoke-Monitor {
  if (-not $Port) { $Port = Find-StlinkPort }
  $sp = New-Object System.IO.Ports.SerialPort $Port, $Baud, 'None', 8, 'One'
  $sp.Open()
  Write-Host "==> $Port @ $Baud 8N1. Press the board's RESET button to see the startup banner. Ctrl+C to stop." -ForegroundColor Cyan
  try {
    while ($true) {
      $text = $sp.ReadExisting()
      if ($text) { Write-Host -NoNewline $text }
      Start-Sleep -Milliseconds 50
    }
  }
  finally { $sp.Close() }
}

function Get-Python {
  # The project venv if there is one, else python on PATH.
  $venv = Join-Path $PSScriptRoot '..\..\.venv\Scripts\python.exe'
  if (Test-Path $venv) { return (Resolve-Path $venv).Path }
  return 'python'
}

function Invoke-StreamCapture {
  $argv = @((Join-Path $PSScriptRoot 'stream_capture.py'), '--mode', $Mode, '--seconds', $Seconds, '--baud', $Baud)
  if ($Port) { $argv += @('--port', $Port) }
  Write-Host "==> Capturing output mode $Mode for $Seconds s" -ForegroundColor Cyan
  & (Get-Python) @argv
  if ($LASTEXITCODE -ne 0) { throw "stream_capture.py failed or frames were missing (exit $LASTEXITCODE)" }
}

function Invoke-Capture {
  if ($Mode -ge 0) { Invoke-StreamCapture; return }
  if (-not $Port) { $Port = Find-StlinkPort }
  $dir = Join-Path $PSScriptRoot '..\captures'
  New-Item -ItemType Directory -Force $dir | Out-Null
  $file = Join-Path (Resolve-Path $dir).Path ("pcm_{0:yyyyMMdd_HHmmss}.txt" -f (Get-Date))

  $sp = New-Object System.IO.Ports.SerialPort $Port, $Baud, 'None', 8, 'One'
  $sp.ReadTimeout = 500
  $sp.NewLine = "`n"
  $sp.Open()
  $sp.DiscardInBuffer()   # drop log lines buffered while the port was closed
  Write-Host "==> $Port @ $Baud. Asking the board for a capture (joystick SEL also works)." -ForegroundColor Cyan
  Write-Host '    When "[pcm] capturing" appears, make a sound near ONE microphone for 1 s. Ctrl+C to give up.' -ForegroundColor Cyan
  $lines = New-Object System.Collections.Generic.List[string]
  $inDump = $false
  $started = $false
  # 'S' starts the demo if the board is at its start screen; then 'X' makes sure
  # spectrum streaming is off and 'C' requests the capture (repeated until it starts).
  $sp.Write('S')
  $clock = [System.Diagnostics.Stopwatch]::StartNew()
  $nextCmd = 1500
  try {
    while ($true) {
      if (-not $started -and $clock.ElapsedMilliseconds -ge $nextCmd) {
        $sp.Write('X'); Start-Sleep -Milliseconds 100; $sp.Write('C'); $nextCmd += 4000
      }
      try { $line = $sp.ReadLine().TrimEnd("`r") } catch [System.TimeoutException] { continue }
      if ($line.StartsWith('[pcm] capturing')) { $started = $true }
      if ($line.StartsWith('PCM_BEGIN')) {
        $lines.Clear(); $inDump = $true
        Write-Host '    receiving dump...' -ForegroundColor Cyan
      }
      if ($inDump) { $lines.Add($line) }
      elseif ($line -match '^(\[|===|SYSCLK)') { Write-Host $line }   # log lines only, no binary
      if ($inDump -and $line -eq 'PCM_END') { break }
    }
  }
  finally { $sp.Close() }

  Set-Content -Path $file -Value $lines -Encoding ascii
  Write-Host "==> saved $file" -ForegroundColor Cyan
  & (Get-Python) (Join-Path $PSScriptRoot 'pcm_check.py') $file
  if ($LASTEXITCODE -ne 0) { throw "pcm_check.py failed (exit $LASTEXITCODE)" }
}

switch ($Action) {
  'build'   { Invoke-Build }
  'flash'   { Invoke-Flash }
  'all'     { Invoke-Build; Invoke-Flash }
  'monitor' { Invoke-Monitor }
  'capture' { Invoke-Capture }
}
