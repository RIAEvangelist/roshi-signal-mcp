param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsList
)

$LocalPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$CachePy = Join-Path $env:USERPROFILE ".cache\signal-desktop-mcp\venv\Scripts\python.exe"

if (Test-Path $LocalPy) {
    $Python = $LocalPy
} elseif (Test-Path $CachePy) {
    $Python = $CachePy
} else {
    Write-Host "Python environment not initialized yet. Running setup.ps1..." -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot "setup.ps1")
    $Python = $CachePy
}

$env:PYTHONPATH = $PSScriptRoot
& $Python -m signal_mcp.cli @ArgsList
