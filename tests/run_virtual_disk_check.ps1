# Tests DiskWizard on throwaway virtual disks. Windows asks for administrator rights.
# Results go to tests\virtual-disk-check.log. Optional: names of single tests.
$check = Join-Path $PSScriptRoot 'virtual_disk_check.py'
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) { $python = 'C:\Python314\python.exe' }
Remove-Item (Join-Path $PSScriptRoot 'virtual-disk-check.log') -ErrorAction SilentlyContinue
Start-Process $python -Verb RunAs -ArgumentList (@('-B', "`"$check`"") + $args)
