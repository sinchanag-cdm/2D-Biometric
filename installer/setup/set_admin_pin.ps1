# Asks for the PIN of the admin page and saves it in app\.env on this computer.
# Nothing is sent anywhere. Running it again replaces the PIN.
$ErrorActionPreference = 'Stop'
$Name = 'FACEVAULT_ADMIN_PIN'

$Dest = Join-Path $env:LOCALAPPDATA 'FaceVault'
if ($Dest -match '[^\x00-\x7F]') { $Dest = Join-Path $env:SystemDrive 'FaceVault' }

function Ask($text) {
    $secure = Read-Host -Prompt $text -AsSecureString
    return (New-Object Net.NetworkCredential('', $secure)).Password
}

try {
    $App = Join-Path $Dest 'app'
    if (-not (Test-Path (Join-Path $App 'ui'))) { throw 'FaceVault is not installed yet. Run Install FaceVault first.' }
    Write-Host 'Choose a PIN for the admin page: 6 or more letters, numbers or symbols.'
    Write-Host 'Use a different one than your FaceVault password. You see nothing while you type.'
    $pin = Ask 'Admin PIN'
    if ($pin -notmatch '^[\x21-\x7E]{6,64}$' -or $pin -match '["'']') {
        throw 'Use at least 6 characters, without spaces and quotation marks.'
    }
    if ((Ask 'Type it again') -cne $pin) { throw 'The two were not the same.' }

    $file = Join-Path $App '.env'
    $lines = @()
    if (Test-Path $file) { $lines = @(Get-Content -LiteralPath $file | Where-Object { $_ -notmatch "^\s*$Name\s*=" }) }
    $lines += "$Name=$pin"
    [IO.File]::WriteAllLines($file, [string[]]$lines)     # UTF-8 without a mark at the start
    Write-Host ''
    Write-Host 'Saved. Open FaceVault, press Admin on the login page and type this PIN.' -ForegroundColor Green
}
catch {
    Write-Host ''
    Write-Host "The PIN was not saved: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
