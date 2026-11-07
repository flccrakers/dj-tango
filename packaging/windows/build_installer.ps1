# Build dist\TangoMilongaManager-<version>-setup.exe (run on Windows, from any dir).
# Prereqs: Python 3.10+ venv with requirements + pyinstaller, and NSIS (makensis) installed
#   e.g.  winget install NSIS.NSIS
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

$py = if ($env:PYTHON) { $env:PYTHON } else { ".venv\Scripts\python.exe" }
$version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value

& $py -m PyInstaller packaging\dj_tango.spec --clean --noconfirm
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$makensis = (Get-Command makensis -ErrorAction SilentlyContinue).Source
if (-not $makensis) {
  foreach ($p in "$env:ProgramFiles\NSIS\makensis.exe", "${env:ProgramFiles(x86)}\NSIS\makensis.exe") {
    if (Test-Path $p) { $makensis = $p; break }
  }
}
if (-not $makensis) { throw "makensis not found (install NSIS)" }

& $makensis "/DVERSION=$version" packaging\windows\installer.nsi
if ($LASTEXITCODE) { throw "makensis failed" }

$out = "dist\TangoMilongaManager-$version-setup.exe"
(Get-FileHash $out -Algorithm SHA256).Hash.ToLower() + "  " + (Split-Path $out -Leaf) | Set-Content "$out.sha256"
# Optional signing: signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a $out
Write-Host "Built $out"
