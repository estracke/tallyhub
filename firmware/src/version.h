#pragma once
// Versão do programa do tally. Aumente sempre que mudar o firmware: é por ela que o hub sabe quem atualizar.
#ifndef TALLY_VERSION
#define TALLY_VERSION "1.4.0"
#endif

// Mesmo nome do ambiente no platformio.ini: o hub só envia a imagem feita para esta placa.
#if defined(TALLY_PINMAP_D1MINI)
#define TALLY_BOARD "d1_mini"
#elif defined(TALLY_PINMAP_C3)
#define TALLY_BOARD "esp32c3_supermini"
#else
#define TALLY_BOARD "esp32dev"
#endif
