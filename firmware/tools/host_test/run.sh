#!/bin/sh
# Compila e roda os testes de tally_logic.h. Precisa de g++ e do ArduinoJson 7
# (baixado pelo "pio run"; ou aponte ARDUINOJSON_DIR para a pasta src/ da biblioteca).
set -e
here=$(cd "$(dirname "$0")" && pwd)
fw="$here/../.."
json="${ARDUINOJSON_DIR:-$fw/.pio/libdeps/d1_mini/ArduinoJson/src}"
out=$(mktemp -d)
g++ -std=c++17 -Wall -Wextra -Werror -I"$fw/src" -isystem "$json" "$here/test_tally_logic.cpp" -o "$out/test"
"$out/test"
