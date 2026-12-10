param(
    [string]$Fastboot = "fastboot",
    [string]$OutDir = (Join-Path $PSScriptRoot "backup"),
    [switch]$Both
)

$ErrorActionPreference = "Stop"

$fastbootCommand = Get-Command $Fastboot -ErrorAction SilentlyContinue
if (-not $fastbootCommand) {
    throw "fastboot not found: $Fastboot"
}
$Fastboot = $fastbootCommand.Source

$devices = & $Fastboot devices
if (-not ($devices -join "`n" -match "\sfastboot$")) {
    throw "No device in fastboot mode. Output:`n$($devices -join "`n")"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$slots = if ($Both) { @("a", "b") } else { @("") }
foreach ($slot in $slots) {
    $partition = "dtbo$slot"
    $target = Join-Path $OutDir "$partition.img"
    Write-Host "dumping $partition -> $target"
    & $Fastboot fetch $partition $target
    if ($LASTEXITCODE -ne 0) {
        throw "fastboot fetch $partition failed"
    }
}

$manifest = Join-Path $OutDir "SHA256SUMS"
$lines = foreach ($file in Get-ChildItem -LiteralPath $OutDir -File | Where-Object { $_.Name -ne "SHA256SUMS" }) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $($file.Name)"
}
$lines | Set-Content -LiteralPath $manifest -Encoding ascii

Write-Host "backup complete: $OutDir"
Get-Content -LiteralPath $manifest
