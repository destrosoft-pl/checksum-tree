param()

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$assets = Join-Path $project 'assets'
[System.IO.Directory]::CreateDirectory($assets) | Out-Null
$destination = Join-Path $assets 'checksum-tree.ico'

function New-RoundedPath([float]$x, [float]$y, [float]$width, [float]$height, [float]$radius) {
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $diameter = 2 * $radius
    $path.AddArc($x, $y, $diameter, $diameter, 180, 90)
    $path.AddArc(($x + $width - $diameter), $y, $diameter, $diameter, 270, 90)
    $path.AddArc(($x + $width - $diameter), ($y + $height - $diameter), $diameter, $diameter, 0, 90)
    $path.AddArc($x, ($y + $height - $diameter), $diameter, $diameter, 90, 90)
    $path.CloseFigure()
    return $path
}

$canvas = New-Object System.Drawing.Bitmap 1024, 1024
$graphics = [System.Drawing.Graphics]::FromImage($canvas)
try {
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.ScaleTransform(4, 4)
    $background = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#14283F'))
    $teal = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#42DBC2'))
    $gold = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#FFD166'))
    $branch = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#42DBC2')), 10
    $check = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#14283F')), 9
    $branch.StartCap = $branch.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $branch.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
    $check.StartCap = $check.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $check.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
    $outline = New-RoundedPath 8 8 240 240 48
    try {
        $graphics.FillPath($background, $outline)
        $graphics.DrawLine($branch, 112, 74, 112, 100)
        $graphics.DrawLine($branch, 62, 100, 162, 100)
        $graphics.DrawLine($branch, 62, 100, 62, 130)
        $graphics.DrawLine($branch, 162, 100, 162, 130)
        $graphics.FillEllipse($teal, 90, 32, 44, 44)
        $graphics.FillEllipse($teal, 40, 120, 44, 44)
        $graphics.FillEllipse($teal, 140, 120, 44, 44)
        $graphics.FillEllipse($gold, 156, 162, 78, 78)
        $graphics.DrawLine($check, 174, 201, 188, 215)
        $graphics.DrawLine($check, 188, 215, 216, 185)
    } finally {
        $outline.Dispose()
        $background.Dispose()
        $teal.Dispose()
        $gold.Dispose()
        $branch.Dispose()
        $check.Dispose()
    }

    $sizes = @(16, 24, 32, 48, 64, 128, 256)
    $frames = @()
    foreach ($size in $sizes) {
        $frame = New-Object System.Drawing.Bitmap $size, $size
        $resize = [System.Drawing.Graphics]::FromImage($frame)
        $memory = New-Object System.IO.MemoryStream
        try {
            $resize.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
            $resize.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
            $resize.DrawImage($canvas, 0, 0, $size, $size)
            $frame.Save($memory, [System.Drawing.Imaging.ImageFormat]::Png)
            $frames += ,$memory.ToArray()
        } finally {
            $memory.Dispose()
            $resize.Dispose()
            $frame.Dispose()
        }
    }
    $stream = [System.IO.File]::Create($destination)
    $writer = New-Object System.IO.BinaryWriter $stream
    try {
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]$sizes.Count)
        $offset = 6 + 16 * $sizes.Count
        for ($i = 0; $i -lt $sizes.Count; $i++) {
            $dimension = if ($sizes[$i] -eq 256) { 0 } else { $sizes[$i] }
            $writer.Write([byte]$dimension)
            $writer.Write([byte]$dimension)
            $writer.Write([byte]0)
            $writer.Write([byte]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([uint32]$frames[$i].Length)
            $writer.Write([uint32]$offset)
            $offset += $frames[$i].Length
        }
        foreach ($bytes in $frames) { $writer.Write([byte[]]$bytes) }
    } finally {
        $writer.Dispose()
        $stream.Dispose()
    }
} finally {
    $graphics.Dispose()
    $canvas.Dispose()
}
Write-Host "Icon saved to $destination"
