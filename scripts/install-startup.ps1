param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\pythonw.exe'
$startup = [Environment]::GetFolderPath('Startup')
$maps = @(
    @{ Name = 'compendium-map'; Port = 8765; App = 'tibia-map'; Sets = 'maps' },
    @{ Name = 'compendium-map-dev'; Port = 8766; App = 'tibia-map-dev'; Sets = 'markers-dev' }
)

if (-not $Remove -and -not (Test-Path $python)) {
    throw "$python not found. Run 'uv sync' first."
}

$shell = New-Object -ComObject WScript.Shell
foreach ($map in $maps) {
    $link = Join-Path $startup "$($map.Name).lnk"
    if ($Remove) {
        Remove-Item $link -ErrorAction SilentlyContinue
        Write-Output "removed: $link"
        continue
    }
    $dist = Join-Path $project "apps\$($map.App)\dist"
    $sets = Join-Path $project "data\geospatial\$($map.Sets)"
    $shortcut = $shell.CreateShortcut($link)
    $shortcut.TargetPath = $python
    $shortcut.Arguments = "-m compendium_tibia map-serve --port $($map.Port) --dist `"$dist`" --sets-dir `"$sets`" --editable"
    $shortcut.WorkingDirectory = $project
    $shortcut.Save()
    Write-Output "created: $link"
}
