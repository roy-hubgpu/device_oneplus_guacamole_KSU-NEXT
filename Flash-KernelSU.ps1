# Repack stock ColorOS 17 boot.img with compiled KernelSU-Next kernel and flash or test-boot via fastboot.
param(
  [string]$KernelPath,
  [string]$StockBoot = 'D:\OnePlus7Pro-ColorOS17.0.1.201(los20261011-r2)\ColorOS17.0.1.201(los20261011-r2)\images\boot.img',
  [switch]$TestBootOnly,
  [switch]$ConfirmDevice
)

$ErrorActionPreference = 'Stop'
$PlatformDir = 'D:\OnePlus7Pro-ColorOS17.0.1.201(los20261011-r2)\ColorOS17.0.1.201(los20261011-r2)'
$env:Path = "$PlatformDir;$PSScriptRoot;" + $env:Path

function Die([string]$Message) {
  Write-Host "ERROR: $Message" -ForegroundColor Red
  exit 1
}

function Invoke-Tool {
  param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [string[]]$ArgList = @(),
    [switch]$Stream
  )
  $prevErr = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $lines = [System.Collections.Generic.List[string]]::new()
  $rc = 1
  try {
    & $Exe @ArgList 2>&1 | ForEach-Object {
      $line = "$_"
      $null = $lines.Add($line)
      if ($Stream) { Write-Host $line }
    }
    $rc = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevErr
  }
  return [pscustomobject]@{
    Code  = $rc
    Lines = $lines.ToArray()
    Text  = ($lines -join "`n")
  }
}

function Get-FastbootVar([string]$Name) {
  $res = Invoke-Tool 'fastboot.exe' @('getvar', $Name)
  $escaped = [regex]::Escape($Name)
  if ($res.Text -match "(?m)^(?:\(bootloader\)\s*)?${escaped}:\s*(\S+)") {
    return $Matches[1]
  }
  return ''
}

Set-Location -LiteralPath $PSScriptRoot

if (-not $KernelPath) {
  foreach ($cand in @('out\Image', 'out\Image.gz')) {
    if (Test-Path -LiteralPath $cand) {
      $KernelPath = $cand
      break
    }
  }
}
if (-not $KernelPath -or -not (Test-Path -LiteralPath $KernelPath)) {
  Die "Compiled kernel not found. Place 'Image' (or 'Image.gz') in $PSScriptRoot\out\ or pass -KernelPath <file>."
}
if (-not (Test-Path -LiteralPath $StockBoot)) {
  Die "Stock boot image not found: $StockBoot"
}

$py = $null
foreach ($c in @('python', 'py')) {
  if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break }
}
if (-not $py) { Die 'Python is required to run scripts\repack_boot.py.' }

New-Item -ItemType Directory -Path "$PSScriptRoot\out" -Force | Out-Null
$OutBoot = "$PSScriptRoot\out\boot-ksun.img"
$repackArgs = if ($py -eq 'py') { @('-3', 'scripts\repack_boot.py', $StockBoot, $KernelPath, $OutBoot) } else { @('scripts\repack_boot.py', $StockBoot, $KernelPath, $OutBoot) }
$rp = Invoke-Tool $py $repackArgs -Stream
if ($rp.Code -ne 0) { Die 'repack_boot.py failed.' }

$outItem = Get-Item -LiteralPath $OutBoot
if ($outItem.Length -lt 32MB -or $outItem.Length -gt 96MB) {
  Die "Unexpected repacked boot image size: $($outItem.Length) bytes."
}

if (-not $env:ANDROID_ADB_SERVER_PORT) {
  $adbPids = @(Get-Process -Name 'adb' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
  $candPorts = [System.Collections.Generic.List[int]]::new()
  if ($adbPids.Count -gt 0) {
    $conns = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $adbPids -contains $_.OwningProcess }
    foreach ($c in $conns) {
      if (-not $candPorts.Contains([int]$c.LocalPort)) { $candPorts.Add([int]$c.LocalPort) }
    }
  }
  if (-not $candPorts.Contains(5037)) { $candPorts.Add(5037) }
  foreach ($p in $candPorts) {
    $chk = Invoke-Tool 'adb.exe' @('-P', "$p", 'devices')
    if ($chk.Text -match '(?m)^\S+\s+device\b') {
      $env:ANDROID_ADB_SERVER_PORT = "$p"
      break
    }
  }
}

$adbState = Invoke-Tool 'adb.exe' @('get-state')
if ($adbState.Code -eq 0 -and $adbState.Text -match 'device') {
  Write-Host 'Phone detected in Android ADB mode; rebooting to bootloader ...'
  $rb = Invoke-Tool 'adb.exe' @('reboot', 'bootloader') -Stream
  if ($rb.Code -ne 0) { Die 'adb reboot bootloader failed.' }
}

Write-Host 'Waiting for fastboot ...'
$fbReady = $false
for ($i = 0; $i -lt 60; $i++) {
  if ((Invoke-Tool 'fastboot.exe' @('devices')).Text -match 'fastboot') {
    $fbReady = $true
    break
  }
  Start-Sleep 2
}
if (-not $fbReady) { Die 'No phone in fastboot mode.' }
Start-Sleep 3

$product = Get-FastbootVar 'product'
if ($product -ne 'msmnile') {
  Write-Host "WARNING: fastboot product is '$product', expected 'msmnile'." -ForegroundColor Yellow
  if (-not $ConfirmDevice -and (Read-Host 'Type YES to continue anyway') -ne 'YES') { Die 'Stopped.' }
}

$slot = Get-FastbootVar 'current-slot'
if ($slot -ne 'a' -and $slot -ne 'b') { Die "Unknown active slot '$slot'." }

if ($TestBootOnly) {
  Write-Host "One-time test boot (slot _$slot untouched) using $OutBoot ..."
  $tb = Invoke-Tool 'fastboot.exe' @('boot', $OutBoot) -Stream
  if ($tb.Code -ne 0) { Die 'fastboot boot failed.' }
  Write-Host 'Test boot started! If everything boots cleanly, run Flash-KernelSU.bat without -TestBootOnly to flash permanently.'
  exit 0
}

Write-Host "Flashing boot_$slot with $OutBoot ..."
$fl = Invoke-Tool 'fastboot.exe' @('flash', "boot_$slot", $OutBoot) -Stream
if ($fl.Code -ne 0) { Die "fastboot flash boot_$slot failed." }

Write-Host 'Rebooting ...'
$rbs = Invoke-Tool 'fastboot.exe' @('reboot') -Stream
if ($rbs.Code -ne 0) { Die 'fastboot reboot failed.' }

Write-Host 'Done! Install KernelSU-Next Manager APK on the phone to manage root and modules.'
