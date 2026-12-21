# Install Start menu (and optional Desktop) shortcuts for Freefall Console.
# No administrator rights, no registry edits, no keys or config written.
param([switch]$NoDesktop)
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$launchers = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cmd' -File)
if ($launchers.Count -eq 0) { throw "No .cmd launcher found in $PSScriptRoot" }
$launcher = $launchers[0].FullName

$shell = New-Object -ComObject WScript.Shell
$programs = Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'
$startLink = Join-Path $programs 'Freefall Console.lnk'
$sc = $shell.CreateShortcut($startLink)
$sc.TargetPath = $launcher
$sc.WorkingDirectory = $root
$sc.Description = 'Visual model configuration for Freefall on Windows'
$sc.Save()
Write-Host "Start menu shortcut: $startLink"

if (-not $NoDesktop) {
    $deskLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Freefall Console.lnk'
    $sc2 = $shell.CreateShortcut($deskLink)
    $sc2.TargetPath = $launcher
    $sc2.WorkingDirectory = $root
    $sc2.Description = 'Visual model configuration for Freefall on Windows'
    $sc2.Save()
    Write-Host "Desktop shortcut: $deskLink"
}
Write-Host 'Done. API keys stay in memory and are never written by the console.'
