# One-command start: checks Python, Ollama and ports, then starts backend + frontend.
# Usage: .\start.ps1 [-Ngrok]   (reads ports from backend/.env; never prints .env values)
param([switch]$Ngrok)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Backend = Join-Path $Root 'backend'

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# simple KEY=VALUE parser, skips blanks and # lines
$cfg = @{}
$envFile = Join-Path $Backend '.env'
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') { $cfg[$Matches[1]] = $Matches[2].Trim('"', "'") }
    }
}
function Cfg($key, $default) {
    $v = [Environment]::GetEnvironmentVariable($key)
    if (-not $v) { $v = $cfg[$key] }
    if ($v) { $v } else { $default }
}
$Port = [int](Cfg 'PORT' 8701)
$FrontPort = [int](Cfg 'FRONTEND_PORT' 5173)
$OllamaUrl = (Cfg 'OLLAMA_URL' 'http://127.0.0.1:11434').TrimEnd('/')
$Model = Cfg 'OLLAMA_MODEL' 'qwen2.5:7b-instruct'
if ((Cfg 'JOB_PROVIDER' 'snapshot') -ne 'snapshot') {
    Write-Host "JOB_PROVIDER in backend\.env is not 'snapshot' - the demo will need internet for job postings. Set JOB_PROVIDER=snapshot for offline use." -ForegroundColor Yellow
}

# 1. Python
$py = Join-Path $Backend '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Fail "backend\.venv not found. Run: cd backend; py -3.13 -m venv .venv; .venv\Scripts\pip install -r requirements.txt" }
$want = (Get-Content (Join-Path $Backend '.python-version') -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $want) { $want = '3.13' }
$have = (& $py -c "import sys; print('%d.%d' % sys.version_info[:2])")
if ($have -ne $want.Trim()) { Fail "backend\.venv is Python $have, need $want. Recreate the venv with Python $want." }

# 2. Ollama + model
try { $tags = Invoke-RestMethod "$OllamaUrl/api/tags" -TimeoutSec 5 }
catch { Fail "Ollama is not responding at $OllamaUrl. Start the Ollama app (or run: ollama serve), then rerun." }
if (-not ($tags.models | Where-Object { $_.name -eq $Model -or $_.name -eq "${Model}:latest" })) {
    Fail "Model '$Model' is not installed. Run: ollama pull $Model"
}

# 3. Ports (never kills anything)
$busy = $false
foreach ($p in $Port, $FrontPort) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) {
        $name = (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName
        Write-Host "Port $p is in use by $name (PID $($c.OwningProcess)). Stop it or change the port in backend\.env." -ForegroundColor Red
        $busy = $true
    }
}
if ($busy) { exit 1 }
if ($Ngrok) {
    $domain = Cfg 'NGROK_DOMAIN' ''
    if (-not $domain) { Fail "NGROK_DOMAIN missing in backend\.env (required for -Ngrok)." }
}

# 4-5. Start backend and frontend, each in its own window (cmd /k keeps a crashed window open)
Start-Process cmd.exe -ArgumentList '/k', ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $Port" -WorkingDirectory $Backend | Out-Null
$front = Join-Path $Root 'frontend'
if (-not (Test-Path (Join-Path $front 'node_modules'))) { Write-Host 'node_modules missing, frontend window will need: npm install' -ForegroundColor Yellow }
Start-Process cmd.exe -ArgumentList '/k', 'npm run dev' -WorkingDirectory $front | Out-Null

# 7. Optional ngrok
if ($Ngrok) { Start-Process ngrok -ArgumentList 'http', "--domain=$domain", $FrontPort | Out-Null }

# 6. Wait for health through Vite's proxy: proves frontend, proxy and backend together (1 poll/s, 120 polls max)
$health = "http://localhost:$FrontPort/api/health"
Write-Host "Waiting for $health ..."
$status = $null
for ($i = 0; $i -lt 120; $i++) {
    try { $status = (Invoke-RestMethod $health -TimeoutSec 2).status; if ($status -eq 'ok') { break } } catch { }
    Start-Sleep -Seconds 1
}
if (-not $status) { Fail "No answer from $health within 120 s. Check the backend and frontend windows." }
if ($status -ne 'ok') { Write-Host "Health status is '$status' (not ok); see $health" -ForegroundColor Yellow }
Start-Process "http://localhost:$FrontPort"
Write-Host "Running: frontend http://localhost:$FrontPort, backend http://127.0.0.1:$Port. Close the two windows to stop."
