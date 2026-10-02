# PowerShell wrapper to run the Python dev runner from project root.
# Usage: Open PowerShell in project root and run: .\start_dev.ps1

$venv = Join-Path $PSScriptRoot "venv\Scripts\Activate.ps1"
if (Test-Path $venv) { & $venv }
python -u "$PSScriptRoot\dev_runner.py"
