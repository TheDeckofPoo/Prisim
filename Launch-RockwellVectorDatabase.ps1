# Rockwell Vector Database - CLI launcher (no GUI window)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

function Find-Python {
    foreach ($cmd in @('py', 'python', 'python3')) {
        try {
            $v = & $cmd --version 2>&1
            if ($LASTEXITCODE -eq 0 -or ($v -match 'Python')) { return $cmd }
        } catch {}
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host 'ERROR: Python not found. Install from https://python.org' -ForegroundColor Red
    exit 1
}

$req = Join-Path $repoRoot 'rockwell-vector-db\requirements.txt'
Write-Host 'Installing vector DB dependencies...' -ForegroundColor Cyan
& $python -m pip install -q -r $req
if ($LASTEXITCODE -ne 0) {
    Write-Host 'ERROR: pip install failed.' -ForegroundColor Red
    exit 1
}

$entry = Join-Path $repoRoot 'Rockwell-Vector-Database.py'
$prismBat = Join-Path $repoRoot 'desktop\Launch-PRISM.bat'

if (-not $args -or $args.Count -eq 0) {
    Write-Host ''
    Write-Host 'Rockwell Vector Database (CLI only - no window)' -ForegroundColor Green
    Write-Host "For the visual dashboard, run: desktop\Launch-PRISM.bat" -ForegroundColor Cyan
    Write-Host ''
    & $python $entry stats
    Write-Host ''
    Write-Host 'CLI examples:' -ForegroundColor Yellow
    Write-Host '  Launch-RockwellVectorDatabase.bat index'
    Write-Host '  Launch-RockwellVectorDatabase.bat search RT_Splitter'
    Write-Host ''
    $choice = Read-Host 'Menu: [1] Search  [2] Re-index  [3] Stats  [Enter] Exit'
    switch ($choice) {
        '1' {
            $q = Read-Host 'Search query'
            if ($q.Trim()) { & $python $entry search $q.Trim() }
        }
        '2' { & $python $entry index }
        '3' { & $python $entry stats }
    }
    exit $LASTEXITCODE
}

if ($args[0] -eq 'search' -or $args[0] -eq 'context') {
    $query = ($args[1..($args.Length - 1)] -join ' ').Trim()
    if (-not $query) {
        Write-Host "Usage: Launch-RockwellVectorDatabase.bat $($args[0]) `"your query`"" -ForegroundColor Yellow
        exit 1
    }
    & $python $entry $args[0] $query
    exit $LASTEXITCODE
}

& $python $entry @args
exit $LASTEXITCODE