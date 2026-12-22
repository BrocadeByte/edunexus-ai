$ErrorActionPreference = "Stop"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "未找到虚拟环境，请先执行：python -m venv .venv"
}

Set-Location -LiteralPath $PSScriptRoot
Write-Host "启动 ai-agent-service，并注册到 Nacos edunexus-platform-dev..."
& $python -m uvicorn app.main:app --host 0.0.0.0 --port 8094
