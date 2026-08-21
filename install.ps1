[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "pyproject.toml")) {
    Write-Error "pyproject.toml was not found. Run this script from a configured IndexTTS project with the API files copied into it."
    exit 1
}

if (Test-Path "uv.toml") {
    Write-Error "uv.toml was found in the project root. Remove local index configuration before running this installer."
    exit 1
}

$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Write-Host "uv was not found. Installing it from astral.sh..."
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression

    $uvPath = Join-Path $HOME ".local\bin\uv.exe"
    if (Test-Path $uvPath) {
        $uv = Get-Command $uvPath
    } else {
        $uv = Get-Command uv -ErrorAction SilentlyContinue
    }
}

if (-not $uv) {
    Write-Error "uv installation completed, but uv could not be found. Add it to PATH and run this script again."
    exit 1
}

& $uv.Source add --optional api "fastapi>=0.116,<1" "uvicorn>=0.35,<1"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $uv.Source lock
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $uv.Source sync --extra api
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "API dependencies installed. Start with .\run_api.ps1 or .\run_api.bat."
