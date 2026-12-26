# Optional full Windows 11 package. No registration, signing or system changes.
[CmdletBinding()]
param(
    [string]$Exe = "$PSScriptRoot\out\LumaPanel.exe",
    [string]$OutputDirectory = "$PSScriptRoot\out\lighting-msix",
    [ValidateNotNullOrEmpty()][string]$Publisher = 'CN=LouisThanatos02',
    [switch]$Loose
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { throw 'Build LumaPanel.exe first.' }
$binary = (Get-Item -LiteralPath $Exe).FullName
if (Test-Path -LiteralPath $OutputDirectory) {
    throw 'Choose a new output directory. Existing files will not be overwritten.'
}
if (-not $Loose) {
    $sdk = Get-ItemPropertyValue 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' -Name KitsRoot10
    $tool = Get-ChildItem -Path "$sdk\bin\*\x64\makeappx.exe" -File |
        Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
    if (-not $tool) { throw 'Install the Windows SDK with the x64 MakeAppx tool first.' }
}

# Insert the certificate subject as an XML attribute, never as markup.
[xml]$manifest = Get-Content -LiteralPath "$PSScriptRoot\docs\lighting-manifest.xml" -Raw -Encoding UTF8
$manifest.Package.Identity.SetAttribute('Publisher', $Publisher)
$root = (New-Item -ItemType Directory -Path $OutputDirectory).FullName
$manifest.Save("$root\AppxManifest.xml")
$assets = New-Item -ItemType Directory -Path "$root\Assets"
Add-Type -AssemblyName System.Drawing
$icon = [System.Drawing.Icon]::new("$PSScriptRoot\app.ico", 256, 256)
try {
    $source = $icon.ToBitmap()
    try {
        foreach ($size in 44, 50, 150) {
            $image = [System.Drawing.Bitmap]::new($size, $size)
            try {
                $graphics = [System.Drawing.Graphics]::FromImage($image)
                try {
                    $graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                    $graphics.DrawImage($source, 0, 0, $size, $size)
                } finally { $graphics.Dispose() }
                $image.Save("$($assets.FullName)\Logo$size.png", [System.Drawing.Imaging.ImageFormat]::Png)
            } finally { $image.Dispose() }
        }
    } finally { $source.Dispose() }
} finally { $icon.Dispose() }

if ($Loose) {
    Copy-Item -LiteralPath $binary -Destination "$root\LumaPanel.exe"
    Get-Item -LiteralPath "$root\AppxManifest.xml"
    return
}

# Map only the five payload files. Never pack the working directory or the EXE's siblings.
$map = "$root\layout.txt"
$entries = @('[Files]', ('"{0}" "LumaPanel.exe"' -f $binary))
foreach ($name in 'AppxManifest.xml','Assets\Logo44.png','Assets\Logo50.png','Assets\Logo150.png') {
    $entries += '"{0}\{1}" "{1}"' -f $root, $name
}
[IO.File]::WriteAllLines($map, $entries, [Text.UTF8Encoding]::new($true))
$package = "$root\LumaPanel.msix"
& $tool.FullName pack /f $map /p $package /h SHA256 /no
if ($LASTEXITCODE -ne 0) { throw 'MakeAppx package validation or build failed.' }
Get-FileHash -LiteralPath $package -Algorithm SHA256
