param([string]$DevRoot = "$PSScriptRoot\.dev")
$ErrorActionPreference='Stop'
$python = Join-Path $DevRoot 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {throw 'Create a virtual environment and install requirements.txt first.'}
Push-Location $PSScriptRoot
try {
    & $python -B -m PyInstaller --noconfirm --distpath .\out --workpath .\build .\LumaPanel.spec
    if ($LASTEXITCODE -ne 0){throw 'Build failed'}
    Get-FileHash -LiteralPath .\out\LumaPanel.exe -Algorithm SHA256
} finally { Pop-Location }