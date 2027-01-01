param([switch]$SkipInstall)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$environment = Join-Path $project '.build-venv'
$python = Join-Path $environment 'Scripts\python.exe'
$build = Join-Path $project '.build'
$dist = Join-Path $project 'dist'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $systemPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    & $systemPython -m venv $environment
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create build environment.' }
}
if (-not $SkipInstall) {
    & $python -m pip install -r (Join-Path $project 'requirements-build.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to install build dependencies.' }
}
& $python -m PyInstaller --noconfirm --clean --onefile --console --name checksum-tree --paths $project `
    --icon (Join-Path $project 'assets\checksum-tree.ico') `
    --distpath $dist --workpath (Join-Path $build 'work') --specpath $build `
    (Join-Path $project 'checksum_tree\exe_entry.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'install-context-menu.ps1') -Destination $dist -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'uninstall-context-menu.ps1') -Destination $dist -Force
Copy-Item -LiteralPath (Join-Path $project 'assets\menu-icons') -Destination $dist -Recurse -Force
Write-Host "Release files: $dist"
