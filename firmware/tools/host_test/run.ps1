# Compila e roda os testes de tally_logic.h no Windows. Precisa de g++ e do ArduinoJson 7
# (baixado pelo "pio run"; ou aponte ARDUINOJSON_DIR para a pasta src/ da biblioteca).
$ErrorActionPreference = 'Stop'
$fw = Resolve-Path "$PSScriptRoot\..\.."
$json = if ($env:ARDUINOJSON_DIR) { $env:ARDUINOJSON_DIR } else { "$fw\.pio\libdeps\d1_mini\ArduinoJson\src" }
$exe = Join-Path ([IO.Path]::GetTempPath()) 'test_tally_logic.exe'
g++ -std=c++17 -Wall -Wextra -Werror -static "-I$fw\src" -isystem "$json" "$PSScriptRoot\test_tally_logic.cpp" -o $exe
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $exe
exit $LASTEXITCODE
