param()

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$destination = Join-Path $project 'assets\menu-icons'
[System.IO.Directory]::CreateDirectory($destination) | Out-Null

function Draw-Stroke([System.Drawing.Pen]$pen, [float[]]$points) {
    for ($i = 0; $i -lt $points.Length - 2; $i += 2) {
        $graphics.DrawLine($pen, $points[$i], $points[$i + 1], $points[$i + 2], $points[$i + 3])
    }
}

function Draw-Document {
    Draw-Stroke $light @(17, 12, 38, 12, 48, 22, 48, 51, 17, 51, 17, 12)
    Draw-Stroke $light @(38, 12, 38, 22, 48, 22)
}

function Write-Icon([System.Drawing.Bitmap]$canvas, [string]$path) {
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
    $stream = [System.IO.File]::Create($path)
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
}

$actions = @('Calculate', 'Verify', 'VerifyOlder3', 'VerifyOlder', 'Recalculate',
             'Missing', 'Orphaned', 'Clean', 'CalculateFile', 'VerifyFile')
foreach ($action in $actions) {
    $canvas = New-Object System.Drawing.Bitmap 256, 256
    $graphics = [System.Drawing.Graphics]::FromImage($canvas)
    $background = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml('#14283F'))
    $light = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#DCEAF5')), 4
    $teal = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#42DBC2')), 5
    $gold = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#FFD166')), 5
    $red = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml('#FF817D')), 5
    $outline = New-Object System.Drawing.Drawing2D.GraphicsPath
    try {
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $graphics.ScaleTransform(4, 4)
        foreach ($pen in @($light, $teal, $gold, $red)) {
            $pen.StartCap = $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
            $pen.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
        }
        $outline.AddArc(2, 2, 22, 22, 180, 90)
        $outline.AddArc(40, 2, 22, 22, 270, 90)
        $outline.AddArc(40, 40, 22, 22, 0, 90)
        $outline.AddArc(2, 40, 22, 22, 90, 90)
        $outline.CloseFigure()
        $graphics.FillPath($background, $outline)
        switch ($action) {
            'Calculate' {
                Draw-Stroke $teal @(25, 16, 20, 48)
                Draw-Stroke $teal @(42, 16, 37, 48)
                Draw-Stroke $teal @(15, 26, 49, 26)
                Draw-Stroke $teal @(13, 39, 47, 39)
            }
            'Verify' { Draw-Stroke $teal @(14, 33, 27, 46, 50, 19) }
            { $_ -in @('VerifyOlder3', 'VerifyOlder') } {
                $graphics.DrawEllipse($gold, 11, 11, 42, 42)
                $font = New-Object System.Drawing.Font 'Segoe UI', 25, ([System.Drawing.FontStyle]::Bold), ([System.Drawing.GraphicsUnit]::Pixel)
                $brush = New-Object System.Drawing.SolidBrush $gold.Color
                $format = New-Object System.Drawing.StringFormat
                try {
                    $format.Alignment = $format.LineAlignment = [System.Drawing.StringAlignment]::Center
                    $number = if ($action -eq 'VerifyOlder3') { '3' } else { '6' }
                    $graphics.DrawString($number, $font, $brush, (New-Object System.Drawing.RectangleF 12, 10, 40, 42), $format)
                } finally {
                    $format.Dispose()
                    $brush.Dispose()
                    $font.Dispose()
                }
            }
            'Recalculate' {
                $graphics.DrawArc($teal, 13, 13, 38, 38, 35, 285)
                Draw-Stroke $gold @(37, 13, 50, 15, 46, 27)
            }
            'Missing' {
                Draw-Stroke $gold @(13, 19, 17, 23, 23, 15)
                Draw-Stroke $light @(30, 19, 49, 19)
                Draw-Stroke $light @(16, 32, 21, 32)
                Draw-Stroke $light @(30, 32, 49, 32)
                Draw-Stroke $light @(16, 45, 21, 45)
                Draw-Stroke $light @(30, 45, 49, 45)
            }
            'Orphaned' {
                Draw-Document
                Draw-Stroke $red @(24, 36, 40, 36)
            }
            'Clean' {
                Draw-Stroke $light @(15, 20, 49, 20)
                Draw-Stroke $gold @(25, 15, 39, 15)
                Draw-Stroke $light @(19, 24, 22, 50, 42, 50, 45, 24)
                Draw-Stroke $gold @(28, 29, 28, 43)
                Draw-Stroke $gold @(36, 29, 36, 43)
            }
            'CalculateFile' {
                Draw-Document
                Draw-Stroke $teal @(25, 36, 40, 36)
                Draw-Stroke $teal @(32, 29, 32, 44)
            }
            'VerifyFile' {
                Draw-Document
                Draw-Stroke $teal @(23, 36, 30, 43, 42, 29)
            }
        }
        Write-Icon $canvas (Join-Path $destination "$action.ico")
    } finally {
        $outline.Dispose()
        $red.Dispose()
        $gold.Dispose()
        $teal.Dispose()
        $light.Dispose()
        $background.Dispose()
        $graphics.Dispose()
        $canvas.Dispose()
    }
}
Write-Host "Menu icons saved to $destination"
