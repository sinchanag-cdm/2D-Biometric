# Installs FaceVault for the current Windows user. No admin rights needed.
# Running it again updates the app and keeps registered faces (app\data).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Source = Split-Path -Parent $PSScriptRoot      # the installer folder
$AppSource = Split-Path -Parent $Source         # the project folder around it
# Never copied: another laptop's faces and keys, secrets, unlocked copies, and things this script makes itself.
$Skip = '.git', '.env', 'venv', '.venv', 'data', 'models', 'build', 'dist', 'installer',
    'open_items', 'open_items_demo', 'kept_files'
$Dest = Join-Path $env:LOCALAPPDATA 'FaceVault'
# The face model cannot be loaded from a path with non-English letters.
if ($Dest -match '[^\x00-\x7F]') { $Dest = Join-Path $env:SystemDrive 'FaceVault' }

$UvVersion = '0.14.0'
$UvHash = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'

function Step($text) { Write-Host ''; Write-Host "== $text" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (code $LASTEXITCODE)." } }

try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'FaceVault needs 64-bit Windows 10 or 11.' }
    if (-not (Test-Path (Join-Path $AppSource 'ui\app.py'))) {
        throw 'Some files are missing. Right-click the zip, choose Extract All, and run this from the extracted folder.'
    }
    $running = $false
    try { $running = (New-Object Net.Sockets.TcpClient('127.0.0.1', 8511)).Connected } catch { }
    if ($running) { throw 'FaceVault is open. Close its black window, then run this again.' }

    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Dest 'python'
    $env:UV_CACHE_DIR = Join-Path $Dest 'cache'
    $env:UV_SYSTEM_CERTS = '1'
    $env:UV_HTTP_TIMEOUT = '300'

    Step '1 of 5  Getting the installer tool'
    $Uv = Join-Path $Dest 'uv\uv.exe'
    if (-not (Test-Path $Uv)) {
        $zip = Join-Path $Dest 'uv.zip'
        Invoke-WebRequest -UseBasicParsing -OutFile $zip -Uri "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
        if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $UvHash) { throw 'The download was damaged. Please run this again.' }
        Expand-Archive -Path $zip -DestinationPath (Join-Path $Dest 'uv') -Force
        Remove-Item $zip
    }

    Step '2 of 5  Getting Python 3.13 (only for FaceVault)'
    & $Uv python install --no-bin cpython-3.13-windows-x86_64-none
    Check 'Getting Python'
    $Py = Get-ChildItem (Join-Path $Dest 'python') -Directory -Filter 'cpython-3.13.*' |
        ForEach-Object { Join-Path $_.FullName 'python.exe' } | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Py) { throw 'Python was not found after installing it.' }

    Step '3 of 5  Installing the libraries (the longest step)'
    # --no-deps: the list is complete and pinned. Without it, mediapipe and others
    # pull in two more OpenCV builds that overwrite the right one.
    & $Uv pip install --python $Py --break-system-packages --no-deps -r (Join-Path $PSScriptRoot 'requirements.txt')
    Check 'Installing the libraries'

    Step '4 of 5  Copying FaceVault'
    # Accounts, keys and lists as they were before this version, in case anything goes wrong.
    $Data = Join-Path $Dest 'app\data'
    $Kept = Join-Path $Dest 'data_before_final'
    if ((Test-Path $Data) -and -not (Test-Path $Kept)) {
        $half = "$Kept.part"
        if (Test-Path $half) { Remove-Item $half -Recurse -Force }
        Copy-Item -Path $Data -Destination $half -Recurse -Force
        Rename-Item -Path $half -NewName 'data_before_final'
        Write-Host "A copy of your accounts and keys is in $Kept"
    }
    $AppDest = Join-Path $Dest 'app'
    New-Item -ItemType Directory -Force -Path $AppDest | Out-Null
    Get-ChildItem -LiteralPath $AppSource -Force | Where-Object { $Skip -notcontains $_.Name } |
        Copy-Item -Destination $AppDest -Recurse -Force
    Copy-Item -Path (Join-Path $Source 'setup') -Destination $Dest -Recurse -Force
    Copy-Item -Path (Join-Path $Source 'Set admin PIN.bat') -Destination $Dest -Force

    Step '5 of 5  Getting the face models and checking everything'
    & $Py (Join-Path $Dest 'setup\selftest.py')
    Check 'The final check'

    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
        $link = $shell.CreateShortcut((Join-Path $folder 'FaceVault.lnk'))
        $link.TargetPath = $Py
        $link.Arguments = '"' + (Join-Path $Dest 'setup\launch.py') + '"'
        $link.WorkingDirectory = $Dest
        $link.Description = 'FaceVault'
        $link.Save()
    }
    Remove-Item (Join-Path $Dest 'cache') -Recurse -Force -ErrorAction SilentlyContinue

    Write-Host ''
    Write-Host 'Done. Starting FaceVault now. Next time, use the FaceVault icon on the desktop.' -ForegroundColor Green
    Start-Process $Py -ArgumentList ('"' + (Join-Path $Dest 'setup\launch.py') + '"') -WorkingDirectory $Dest
}
catch {
    Write-Host ''
    Write-Host "FaceVault was not installed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Check the internet connection and run it again. If it still fails, send a photo of this window.'
    exit 1
}
