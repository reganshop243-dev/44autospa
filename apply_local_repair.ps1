$ErrorActionPreference = 'Stop'
$obsoleteFiles = @(
    'wash\migrations\0008_sync_fields.py',
    'wash\migrations\0009_sync_fill_uuids.py',
    'wash\migrations\0010_sync_unique_queue.py',
    'wash\migrations\0011_merge_0009_syncconflict_0010_sync_unique_queue.py',
    'wash\sync.py',
    'wash\sync\engine.py',
    'wash\sync\mixin.py',
    'wash\sync\state.py',
    'wash\sync\worker.py',
    'wash\tests_sync.py'
)
foreach ($relativePath in $obsoleteFiles) {
    $fullPath = Join-Path $PSScriptRoot $relativePath
    if (Test-Path -LiteralPath $fullPath -PathType Leaf) {
        Remove-Item -LiteralPath $fullPath -Force
        Write-Host "Removed obsolete file: $relativePath"
    }
}
Write-Host ''
Write-Host 'Local source repair cleanup completed. No database files were changed.' -ForegroundColor Green
