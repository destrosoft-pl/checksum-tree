$ErrorActionPreference = 'Stop'
$classes = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software\Classes', $true)
if ($null -eq $classes) {
    Write-Host 'No context menu entries found.'
    return
}
try {
    foreach ($location in @('Directory', 'Directory\Background', '*')) {
        $classes.DeleteSubKeyTree("$location\shell\ChecksumTree", $false)
    }
} finally {
    $classes.Dispose()
}
Write-Host 'Checksum Tree context menu removed.'
