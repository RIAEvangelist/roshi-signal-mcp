<#
.SYNOPSIS
  Setup helper for the Signal Desktop Antigravity Plugin & CLI (Windows).
.PARAMETER InstallPlugin
  Copy this plugin into ~/.gemini/config/plugins/signal-desktop for Antigravity auto-discovery.
.PARAMETER InstallSignalCli
  Download and install the latest native Linux signal-cli binary into WSL2 Ubuntu (~/.local/bin/signal-cli)
  to enable sending messages without needing Java on Windows.
.PARAMETER WslDistro
  WSL distribution name to install signal-cli into (default: Ubuntu).
#>
param(
    [switch]$InstallPlugin,
    [switch]$InstallSignalCli,
    [string]$WslDistro = "Ubuntu"
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot

Write-Host "==> Checking Python..." -ForegroundColor Cyan
$py = Get-Command python -ErrorAction Stop
Write-Host "    Found: $($py.Source)"

if ($InstallPlugin) {
    $Target = Join-Path $env:USERPROFILE ".gemini\config\plugins\signal-desktop"
    Write-Host "==> Installing Antigravity plugin to $Target ..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    $Items = @(
        "plugin.json",
        "mcp_config.json",
        "pyproject.toml",
        "README.md",
        "LICENSE",
        "bootstrap_mcp.py",
        "run_mcp.py",
        "signal-cli-tool.ps1",
        "setup.ps1",
        "assets",
        "rules",
        "skills",
        "signal_mcp"
    )
    foreach ($item in $Items) {
        $src = Join-Path $RepoRoot $item
        $dst = Join-Path $Target $item
        if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
        Copy-Item -Recurse -Force $src $dst
    }
    # Clean any __pycache__ inside installed plugin
    Get-ChildItem -Path $Target -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "    Plugin installed!" -ForegroundColor Green
}

Write-Host "==> Pre-warming Python environment (sqlcipher3, cryptography, mcp, qrcode)..." -ForegroundColor Cyan
$VenvDir = Join-Path $env:USERPROFILE ".cache\signal-desktop-mcp\venv"
if (-not (Test-Path (Join-Path $VenvDir "Scripts\python.exe"))) {
    python -m venv $VenvDir
}
& (Join-Path $VenvDir "Scripts\python.exe") -m pip install --quiet --upgrade pip
& (Join-Path $VenvDir "Scripts\python.exe") -m pip install --quiet sqlcipher3 cryptography mcp "qrcode[pil]"
"ok" | Set-Content -Path (Join-Path $VenvDir ".deps_ready_v1") -Encoding ASCII
Write-Host "    Python environment ready at $VenvDir" -ForegroundColor Green

if ($InstallSignalCli) {
    Write-Host "==> Installing latest native signal-cli in WSL ($WslDistro)..." -ForegroundColor Cyan
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/AsamK/signal-cli/releases/latest" -Headers @{"User-Agent"="signal-desktop-mcp"}
    $asset = $release.assets | Where-Object { $_.name -like "*-Linux-native.tar.gz" } | Select-Object -First 1
    if (-not $asset) {
        throw "Could not find a Linux-native tarball in signal-cli release $($release.tag_name)"
    }
    $url = $asset.browser_download_url
    Write-Host "    Downloading $($asset.name)..."
    wsl -d $WslDistro -- bash -c "set -e; mkdir -p ~/.local/bin; cd /tmp; curl -fsSL -o signal-cli-native.tar.gz '$url'; tar -xzf signal-cli-native.tar.gz -C ~/.local/bin; rm -f signal-cli-native.tar.gz; chmod +x ~/.local/bin/signal-cli; ~/.local/bin/signal-cli --version"
    Write-Host "    signal-cli installed in WSL!" -ForegroundColor Green
}

Write-Host ""
Write-Host "All set! Next steps:" -ForegroundColor Green
Write-Host "  - In Antigravity, ask: 'List my Signal Desktop chats'"
Write-Host "  - To enable sending messages, run: .\signal-cli-tool.ps1 link --open --wait"
