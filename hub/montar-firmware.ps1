# Compila o programa dos tallys e coloca em hub\firmware_bin, que vai junto com o hub.
# Precisa de: pip install platformio intelhex
$ErrorActionPreference = 'Stop'
$python = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
if (-not (Test-Path $python)) { $python = 'python' }
$firmware = Join-Path $PSScriptRoot '..\firmware'
$boards = 'd1_mini', 'esp32c3_supermini', 'esp32dev'
$version = (Select-String -Path "$firmware\src\version.h" -Pattern '#define TALLY_VERSION "([\d.]+)"').Matches[0].Groups[1].Value

$targets = $boards | ForEach-Object { '-e'; $_ }
& $python -m platformio run -d $firmware @targets
if ($LASTEXITCODE) { throw 'A compilação do firmware falhou.' }

$out = "$PSScriptRoot\firmware_bin"
New-Item -ItemType Directory -Force $out | Out-Null
$files = [ordered]@{}
foreach ($board in $boards) {
    Copy-Item "$firmware\.pio\build\$board\firmware.bin" "$out\$board.bin"
    $files[$board] = "$board.bin"
}
@{ version = $version; boards = $files } | ConvertTo-Json -Compress | Set-Content "$out\firmware.json" -NoNewline
"Programa dos tallys $version em $out"
