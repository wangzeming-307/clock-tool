param(
    [ValidateSet("cli", "gui", "all")]
    [string]$Target = "all"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Icon = Join-Path $Root "assets\clock_tool_icon.ico"
$IconData = "$Icon;assets"

python -m unittest discover -s tests -v

if ($Target -eq "cli" -or $Target -eq "all") {
    python -m PyInstaller --noconfirm --onefile --icon $Icon --name ClockToolCli clk_tool.py
}

if ($Target -eq "gui" -or $Target -eq "all") {
    python -m PyInstaller --noconfirm --onefile --windowed --icon $Icon --add-data $IconData --name ClockTool clk_gui.py
}

Write-Host "Build artifacts are under dist/"
