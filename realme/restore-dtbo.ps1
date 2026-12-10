param(
    [Parameter(Mandatory = $true)][string]$Image,
    [string]$Fastboot = "fastboot"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $Image)) {
    throw "backup image not found: $Image"
}

$fastbootCommand = Get-Command $Fastboot -ErrorAction SilentlyContinue
if (-not $fastbootCommand) {
    throw "fastboot not found: $Fastboot"
}
$Fastboot = $fastbootCommand.Source

$devices = & $Fastboot devices
if (-not ($devices -join "`n" -match "\sfastboot$")) {
    throw "No device in fastboot mode. Output:`n$($devices -join "`n")"
}

$hash = (Get-FileHash -LiteralPath $Image -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "image:  $Image"
Write-Host "sha256: $hash"

& $Fastboot flash dtbo $Image
if ($LASTEXITCODE -ne 0) {
    throw "fastboot flash dtbo failed; the slot may still hold the patched image"
}

Write-Host "flashed dtbo; reboot with: fastboot reboot"
