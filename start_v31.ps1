$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $old = Read-Host 'Paste the FULL path of your working Version 1 project folder (not the ZIP)'
    $old = $old.Trim().Trim('"')
    $python = Join-Path $old '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Version 1 Python environment not found. Check the path or run setup.bat and enable_ai.bat here.' }
    if (-not (Test-Path .env)) {
        $oldEnv = Join-Path $old '.env'
        if (Test-Path -LiteralPath $oldEnv) { Copy-Item -LiteralPath $oldEnv -Destination .env }
    }
}
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Separate ports and a new data folder prevent interference with V1/V2.
foreach ($port in @(8003,8504)) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "Port $port already has a listener. Close the old V3.1 server windows, then try again." }
}
$env:EDIA_API_URL = 'http://127.0.0.1:8003'
$env:EDIA_DATA_DIR = Join-Path $PSScriptRoot 'data'
& $python -m backend.bootstrap
if ($LASTEXITCODE -ne 0) { throw 'Account setup failed. Run the launcher again.' }
$backend = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','backend.v3:app','--host','127.0.0.1','--port','8003' -WorkingDirectory $PSScriptRoot -PassThru
$ready = $false
for ($i=0; $i -lt 60; $i++) {
    if ($backend.HasExited) { throw 'Backend exited. Run the manual command in README to see the error.' }
    try { $null = Invoke-RestMethod 'http://127.0.0.1:8003/health' -TimeoutSec 2; $ready = $true; break } catch { Start-Sleep -Seconds 1 }
}
if (-not $ready) { throw 'Backend did not respond. Check its terminal before restarting.' }
Start-Process -FilePath $python -ArgumentList '-m','streamlit','run','frontend/app.py','--server.address','127.0.0.1','--server.port','8504' -WorkingDirectory $PSScriptRoot
Write-Host 'V3.1 launched. Keep both server windows open. Open http://127.0.0.1:8504'
