#pragma once
// Pinagem dos 2 LEDs RGB. Saída digital, nível ALTO = aceso (igual aos tallys já montados).

#define TALLY_LED_ON_LEVEL  HIGH
#define TALLY_LED_OFF_LEVEL LOW

#if defined(TALLY_PINMAP_D1MINI)
// D1 mini (ESP8266). MESMA pinagem dos sketches ATEM e OBS de 2021: não alterar,
// os tallys já montados dependem disto.
//   LED 1: R=D0 (GPIO16)  G=D2 (GPIO4)   B=D1 (GPIO5)
//   LED 2: R=D4 (GPIO2)   G=D5 (GPIO14)  B=D6 (GPIO12)
#define PIN_RED1   D0
#define PIN_GREEN1 D2
#define PIN_BLUE1  D1
#define PIN_RED2   D4
#define PIN_GREEN2 D5
#define PIN_BLUE2  D6

#elif defined(TALLY_PINMAP_ESP32)
// ESP32 (testes). Mesma pinagem que o sketch ATEM de 2021 já usava para ESP32.
#define PIN_RED1   32
#define PIN_GREEN1 33
#define PIN_BLUE1  25
#define PIN_RED2   26
#define PIN_GREEN2 27
#define PIN_BLUE2  14

#elif defined(TALLY_PINMAP_C3)
// ESP32-C3 SuperMini. PROPOSTA (não existia montagem antiga): confirme com a sua ligação.
// Evitados de propósito: GPIO2 e GPIO9 (strapping/boot), GPIO8 (LED da placa), GPIO20/21 (UART).
#define PIN_RED1   0
#define PIN_GREEN1 1
#define PIN_BLUE1  3
#define PIN_RED2   4
#define PIN_GREEN2 5
#define PIN_BLUE2  6

#else
#error "Defina uma pinagem: TALLY_PINMAP_D1MINI, TALLY_PINMAP_ESP32 ou TALLY_PINMAP_C3 (ver platformio.ini)"
#endif
