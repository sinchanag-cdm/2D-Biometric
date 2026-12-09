# build.ps1 - package Secure Locker into one .exe with PyInstaller.
#
#   powershell -ExecutionPolicy Bypass -File build.ps1
#
# Output: dist\secure-locker.exe   (give this one file to a teammate)
# Runs the full test suite first and stops if anything fails.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".\venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Creating venv..."
    python -m venv venv
}

& $py -m pip install --quiet -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Running tests..."
& $py -m unittest discover -s tests -t .
if ($LASTEXITCODE -ne 0) { throw "tests failed; not building" }

Write-Host "Building..."
# Teammates' modules (face, liveness, storage.db, ui) are picked up
# automatically once they exist, because main.build_vault() imports them.
# Heavy ones (mediapipe, deepface) may later need --collect-all here.
$extra = @()

# Python 3.15+: wheels such as `cryptography` are built for the "abi3t"
# stable ABI and link to python3t.dll, which Python keeps in a separate
# abi3t-compat folder that PyInstaller does not search. Bundle it, or the
# .exe fails with "DLL load failed while importing _rust".
$pyHome = (& $py -c "import sys; print(sys.base_prefix)").Trim()
$compatDll = Join-Path $pyHome "abi3t-compat\python3t.dll"
if (Test-Path $compatDll) {
    Write-Host "Bundling $compatDll"
    $extra += @("--add-binary", "$compatDll;.")
}

& $py -m PyInstaller --noconfirm --clean --onefile --console `
    --name secure-locker @extra `
    main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host ""
Write-Host "Checking that the .exe starts..."
& .\dist\secure-locker.exe --help
if ($LASTEXITCODE -ne 0) { throw "the built .exe does not start" }
Write-Host ""
Write-Host "Built: $(Resolve-Path dist\secure-locker.exe)"
