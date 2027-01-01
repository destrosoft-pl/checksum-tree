param([string]$Executable)

$ErrorActionPreference = 'Stop'
if (-not $Executable) {
    $Executable = Join-Path $PSScriptRoot 'checksum-tree.exe'
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
        $Executable = Join-Path $PSScriptRoot '..\..\dist\checksum-tree.exe'
    }
}
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
    throw "Executable not found: $Executable. Build it first or pass -Executable."
}
$Executable = (Resolve-Path -LiteralPath $Executable).Path
$iconDirectory = Join-Path $PSScriptRoot 'menu-icons'
if (-not (Test-Path -LiteralPath $iconDirectory -PathType Container)) {
    $iconDirectory = Join-Path $PSScriptRoot '..\..\assets\menu-icons'
}
if (-not (Test-Path -LiteralPath $iconDirectory -PathType Container)) {
    throw "Menu icon directory not found: $iconDirectory"
}
$iconDirectory = (Resolve-Path -LiteralPath $iconDirectory).Path
$classes = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes')

function Register-ChecksumMenu {
    param([string]$Location, [string]$Target, [array]$Items)
    $menu = $classes.CreateSubKey("$Location\shell\ChecksumTree")
    try {
        $menu.SetValue('MUIVerb', 'Checksum Tree')
        $menu.SetValue('Icon', ('"{0}",0' -f $Executable))
        $menu.SetValue('SubCommands', '')
        foreach ($item in $Items) {
            $verb = $menu.CreateSubKey("shell\$($item.Action)")
            try {
                $verb.SetValue('MUIVerb', $item.Label)
                $icon = Join-Path $iconDirectory "$($item.Action).ico"
                if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) {
                    throw "Menu icon not found: $icon"
                }
                $verb.SetValue('Icon', ('"{0}",0' -f $icon))
                $command = $verb.CreateSubKey('command')
                try {
                    $line = '"{0}" --context-menu {1} "{2}"' -f $Executable, $item.Action, $Target
                    $command.SetValue('', $line)
                } finally {
                    $command.Dispose()
                }
            } finally {
                $verb.Dispose()
            }
        }
    } finally {
        $menu.Dispose()
    }
}

$directoryItems = @(
    @{ Action = 'Calculate'; Label = 'Calculate missing checksums' }
    @{ Action = 'Verify'; Label = 'Verify checksums' }
    @{ Action = 'VerifyOlder3'; Label = 'Verify older than 3 months' }
    @{ Action = 'VerifyOlder'; Label = 'Verify older than 6 months' }
    @{ Action = 'Recalculate'; Label = 'Recalculate all checksums' }
    @{ Action = 'Missing'; Label = 'Count files without checksums' }
    @{ Action = 'Orphaned'; Label = 'Find missing file entries' }
    @{ Action = 'Clean'; Label = 'Clean missing file entries' }
)
$fileItems = @(
    @{ Action = 'CalculateFile'; Label = 'Calculate checksum' }
    @{ Action = 'VerifyFile'; Label = 'Verify checksum' }
)
try {
    foreach ($item in ($directoryItems + $fileItems)) {
        $icon = Join-Path $iconDirectory "$($item.Action).ico"
        if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) {
            throw "Menu icon not found: $icon"
        }
    }
    Register-ChecksumMenu 'Directory' '%1\.' $directoryItems
    Register-ChecksumMenu 'Directory\Background' '%V\.' $directoryItems
    Register-ChecksumMenu '*' '%1' $fileItems
} finally {
    $classes.Dispose()
}
Write-Host 'Checksum Tree context menu installed for the current user.'
