param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Calculate', 'Verify', 'VerifyOlder', 'Recalculate', 'Missing', 'CalculateFile', 'VerifyFile')]
    [string]$Action,
    [Parameter(Mandatory = $true)]
    [string]$Target
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$venvPython = Join-Path $project '.venv\Scripts\python.exe'
$pushed = $false
try {
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
        $python = $venvPython
    } else {
        $python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    }
    $targetPath = (Get-Item -LiteralPath $Target -ErrorAction Stop).FullName
    $arguments = switch ($Action) {
        'Calculate'     { 'calculate'; $targetPath; '--verbose' }
        'Verify'        { 'verify'; $targetPath; '--verbose' }
        'VerifyOlder'   { 'verify'; $targetPath; '--months'; '6'; '--verbose' }
        'Missing'       { 'missing'; $targetPath; '--verbose' }
        'Recalculate'   { 'calculate'; $targetPath; '--force'; '--verbose' }
        'CalculateFile' { 'calculate-file'; $targetPath; '--verbose' }
        'VerifyFile'    { 'verify-file'; $targetPath; '--verbose' }
    }
    if ($Action -eq 'Recalculate' -or $Action -eq 'CalculateFile') {
        $answer = Read-Host 'Replace stored checksums with newly calculated values? [y/N]'
        if ($answer -ne 'y') {
            Write-Host 'Cancelled.'
            return
        }
    }
    Push-Location -LiteralPath $project
    $pushed = $true
    & $python -m checksum_tree @arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Checksum Tree exited with code $LASTEXITCODE."
    }
} catch {
    Write-Host "Error: $_"
} finally {
    if ($pushed) { Pop-Location }
    [void](Read-Host 'Press Enter to close')
}
