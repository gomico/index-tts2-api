# Start the IndexTTS API from this project, forwarding all API arguments safely.
Set-Location $PSScriptRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv was not found on PATH. Install uv, then run this script again."
    exit 1
}

& uv run --extra api api_server.py @args
exit $LASTEXITCODE
