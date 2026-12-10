param(
    [string]$Adb = "C:\Users\xutengfa\Downloads\platform-tools-latest-windows\platform-tools\adb.exe",
    [string]$OutDir = (Join-Path $PSScriptRoot "harvest")
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $Adb)) {
    throw "adb not found: $Adb"
}

$devices = & $Adb devices
if ($devices -notmatch "\sdevice$") {
    throw "No authorized adb device. Output:`n$($devices -join "`n")"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

function Get-Prop([string]$Name) {
    (& $Adb shell "getprop $Name" 2>$null | Out-String).Trim()
}

$model = Get-Prop "ro.product.model"
$device = Get-Prop "ro.product.device"
$platform = Get-Prop "ro.board.platform"
$kernel = (& $Adb shell "uname -r" 2>$null | Out-String).Trim()
$slot = Get-Prop "ro.boot.slot_suffix"
if ([string]::IsNullOrWhiteSpace($slot)) { $slot = "" }

Write-Host "model=$model device=$device platform=$platform kernel=$kernel slot=$slot"

$dwc3 = $null
foreach ($candidate in @(
    "/vendor_dlkm/lib/modules/dwc3-msm.ko",
    "/vendor/lib/modules/dwc3-msm.ko"
)) {
    $found = (& $Adb shell "test -f $candidate && echo yes" 2>$null | Out-String).Trim()
    if ($found -eq "yes") {
        $dwc3 = $candidate
        break
    }
}
if (-not $dwc3) {
    throw "dwc3-msm.ko not found in vendor module directories"
}

Write-Host "pulling $dwc3"
& $Adb pull $dwc3 (Join-Path $OutDir "dwc3-msm.ko") | Out-Null

$boot = "/dev/block/by-name/boot$slot"
$tmp = "/data/local/tmp/usb10g_boot.img"
Write-Host "dumping $boot via su (temporary file: $tmp)"
& $Adb shell "su -c 'dd if=$boot of=$tmp bs=1M'" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "boot dump failed; root/su may be unavailable"
}
& $Adb pull $tmp (Join-Path $OutDir "boot$slot.img") | Out-Null
& $Adb shell "su -c 'rm -f $tmp'" | Out-Null

Write-Host "pulling live device tree"
& $Adb pull /sys/firmware/fdt (Join-Path $OutDir "fdt") | Out-Null

$manifest = Join-Path $OutDir "SHA256SUMS"
$lines = foreach ($file in Get-ChildItem -LiteralPath $OutDir -File | Where-Object { $_.Name -ne "SHA256SUMS" }) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $($file.Name)"
}
$lines | Set-Content -LiteralPath $manifest -Encoding ascii

Write-Host "harvest complete: $OutDir"
Get-Content -LiteralPath $manifest
