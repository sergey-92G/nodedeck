# Локальный запуск в текущем терминале. Остановка: Ctrl+C.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}
Push-Location $Root
try {
    & $Python run.py
    $ExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $ExitCode
