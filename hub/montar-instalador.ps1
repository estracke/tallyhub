# Gera hub\instalador\HubDeTally-Instalar-<versão>.exe.
# Precisa de: pip install pyinstaller platformio certifi   e   winget install JRSoftware.InnoSetup
$ErrorActionPreference = 'Stop'
$python = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
if (-not (Test-Path $python)) { $python = 'python' }
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 não encontrado.' }

& "$PSScriptRoot\montar-firmware.ps1"

# Sem o certifi o instalador sairia sem os certificados, e alguns computadores não achariam atualização.
& $python -c "import certifi"
if ($LASTEXITCODE) { throw 'Falta o certifi: pip install certifi' }

& $python -m PyInstaller --noconfirm --clean --windowed --log-level WARN --name HubDeTally --collect-data certifi `
    --add-data "$PSScriptRoot\pagina.html;." --add-data "$PSScriptRoot\tally.ico;." --icon "$PSScriptRoot\tally.ico" --add-data "$PSScriptRoot\firmware_bin;firmware_bin" --paths "$PSScriptRoot" `
    --distpath "$PSScriptRoot\dist" --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" `
    "$PSScriptRoot\app.py"
if ($LASTEXITCODE) { throw 'PyInstaller falhou.' }

$version = (Select-String -Path "$PSScriptRoot\atualiza.py" -Pattern '^VERSION = "([\d.]+)"').Matches[0].Groups[1].Value
& $iscc /Qp "/DAppVersion=$version" "$PSScriptRoot\instalador.iss"
if ($LASTEXITCODE) { throw 'Inno Setup falhou.' }
$setup = "$PSScriptRoot\instalador\HubDeTally-Instalar-$version.exe"
# O hub instalado lê este arquivo para saber se há versão nova.
@{ version = $version; sha256 = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower() } |
    ConvertTo-Json -Compress | Set-Content "$PSScriptRoot\instalador\versao.json" -NoNewline
# Os hubs até a 1.2.0 procuram o nome antigo, sem versão. Só a 1.3 precisa levar essa cópia.
if ($version -like '1.3.*') { Copy-Item $setup "$PSScriptRoot\instalador\HubDeTally-Instalar.exe" }
Get-Item $setup
