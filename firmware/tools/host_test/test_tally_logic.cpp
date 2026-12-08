// Testes da lógica pura (src/tally_logic.h) no computador. Rodar: run.ps1 (Windows) ou run.sh.
#include <stdio.h>
#include <string.h>

#include <string>

#include "tally_logic.h"

using namespace tally;

static int checks = 0;
static int failures = 0;

#define CHECK(cond)                                        \
  do {                                                     \
    ++checks;                                              \
    if (!(cond)) {                                         \
      ++failures;                                          \
      printf("FALHOU linha %d: %s\n", __LINE__, #cond);    \
    }                                                      \
  } while (0)

static bool parse(const char* s, uint16_t cam, HubMessage& m) { return parseHubMessage(s, strlen(s), cam, m); }

static void testParse() {
  const char* ok = "{\"v\":1,\"seq\":1042,\"air\":true,\"t\":{\"1\":\"pgm\",\"2\":\"pvw\",\"3\":\"off\",\"4\":\"xyz\"}}";
  HubMessage m;
  CHECK(parse(ok, 1, m) && m.state == State::Program && m.listed && m.seq == 1042 && m.air);
  CHECK(parse(ok, 2, m) && m.state == State::Preview);
  CHECK(parse(ok, 3, m) && m.state == State::Off && m.listed);
  CHECK(parse(ok, 4, m) && m.state == State::Off);
  CHECK(parse(ok, 9, m) && m.state == State::Off && !m.listed);
  CHECK(parse("{\"v\":1,\"seq\":1,\"t\":{}}", 1, m) && !m.air && m.source[0] == '\0');
  CHECK(parse("{\"v\":1,\"seq\":1,\"src\":\"ATEM\",\"t\":{}}", 1, m) && strcmp(m.source, "ATEM") == 0);
  CHECK(parse("{\"v\":1,\"seq\":1,\"src\":\"um nome comprido demais\",\"t\":{}}", 1, m) && strlen(m.source) == 15);

  CHECK(parse(ok, 1, m) && m.hasState);
  CHECK(parse("{\"v\":1,\"seq\":5,\"src\":\"OBS\"}", 1, m) && !m.hasState && m.state == State::Off &&
        strcmp(m.source, "OBS") == 0);  // hub ligado, sem sinal da mesa

  HubMessage keep;
  keep.seq = 77;
  CHECK(!parse("", 1, keep));
  CHECK(!parse("lixo", 1, keep));
  CHECK(!parse("{\"v\":1,\"seq\":5,\"t\":{\"1\":\"pgm\"", 1, keep));  // cortada
  CHECK(!parse("{\"v\":2,\"seq\":5,\"t\":{}}", 1, keep));
  CHECK(!parse("{\"seq\":5,\"t\":{}}", 1, keep));
  CHECK(!parse("{\"v\":1,\"t\":{}}", 1, keep));                                  // sem seq
  CHECK(!parse("{\"v\":1,\"id\":\"aabb\",\"cam\":1}", 1, keep));  // apresentação de outro tally
  CHECK(!parse("{\"v\":1,\"seq\":5,\"t\":[1]}", 1, keep));
  CHECK(keep.seq == 77);  // mensagem inválida não altera a saída

  // O pacote da rede não termina em zero: só os primeiros 'len' bytes valem.
  std::string padded = std::string(ok) + "###";
  CHECK(parseHubMessage(padded.data(), strlen(ok), 1, m) && m.state == State::Program);

  // 100 câmeras ainda cabem no pacote de 1536 bytes.
  std::string big = "{\"v\":1,\"seq\":9,\"t\":{";
  for (int i = 1; i <= 100; ++i) big += (i > 1 ? ",\"" : "\"") + std::to_string(i) + "\":\"off\"";
  big += "}}";
  CHECK(big.size() <= 1536);
  CHECK(parse(big.c_str(), 100, m) && m.listed);
}

static void testColors() {
  CHECK(colorFor(Mode::Normal, State::Program, false) == Color::Red);
  CHECK(colorFor(Mode::Normal, State::Preview, false) == Color::Green);
  CHECK(colorFor(Mode::Normal, State::Off, true) == Color::Off);
  CHECK(colorFor(Mode::PreviewStayOn, State::Off, false) == Color::Green);
  CHECK(colorFor(Mode::PreviewStayOn, State::Program, false) == Color::Red);
  CHECK(colorFor(Mode::ProgramOnly, State::Preview, false) == Color::Off);
  CHECK(colorFor(Mode::ProgramOnly, State::Program, false) == Color::Red);
  CHECK(colorFor(Mode::OnAir, State::Off, true) == Color::Red);
  CHECK(colorFor(Mode::OnAir, State::Program, false) == Color::Off);

  CHECK(linkColor(Link::WifiDown, true, false) == Color::Blue);
  CHECK(linkColor(Link::WifiDown, false, false) == Color::Off);
  CHECK(linkColor(Link::WifiDown, false, true) == Color::White);
  CHECK(linkColor(Link::NoHub, true, false) == Color::Pink);
  CHECK(linkColor(Link::HubSilent, true, false) == Color::Yellow);
  CHECK(linkColor(Link::HubSilent, false, false) == Color::Off);
  CHECK(linkColor(Link::Running, true, false) == Color::Off);

  CHECK(ledColor(Mode::ProgramOnly, Link::Running, State::Program, false, true, false) == Color::Red);
  CHECK(ledColor(Mode::ProgramOnly, Link::Running, State::Preview, false, true, false) == Color::Off);
  CHECK(ledColor(Mode::ProgramOnly, Link::HubSilent, State::Program, false, true, false) == Color::Off);
  CHECK(ledColor(Mode::ProgramOnly, Link::NoHub, State::Program, false, true, false) == Color::Off);
  CHECK(ledColor(Mode::ProgramOnly, Link::WifiDown, State::Off, false, true, true) == Color::Off);
  CHECK(ledColor(Mode::OnAir, Link::HubSilent, State::Off, true, true, false) == Color::Off);
  CHECK(ledColor(Mode::Normal, Link::HubSilent, State::Program, false, true, false) == Color::Yellow);
  CHECK(ledColor(Mode::PreviewStayOn, Link::NoHub, State::Off, false, true, false) == Color::Pink);

  CHECK(colorBits(Color::Off) == 0 &&colorBits(Color::Red) == 1 && colorBits(Color::Green) == 2);
  CHECK(colorBits(Color::Blue) == 4 && colorBits(Color::Yellow) == 3);
  CHECK(colorBits(Color::Pink) == 5 && colorBits(Color::White) == 7);
}

static void testLink() {
  CHECK(!hubAlive(1000, 1000, false, 3000));
  CHECK(hubAlive(4000, 1000, true, 3000));
  CHECK(!hubAlive(4001, 1000, true, 3000));
  CHECK(hubAlive(500, 0xFFFFFF00u, true, 3000));    // virada do millis()
  CHECK(!hubAlive(5000, 0xFFFFFF00u, true, 3000));

  CHECK(linkState(false, true, true) == Link::WifiDown);
  CHECK(linkState(true, false, true) == Link::NoHub);
  CHECK(linkState(true, true, false) == Link::HubSilent);
  CHECK(linkState(true, true, true) == Link::Running);

  CHECK(acceptSeq(true, 10, 11));
  CHECK(acceptSeq(true, 10, 10));            // batimento repetido
  CHECK(!acceptSeq(true, 10, 9));            // atrasada
  CHECK(!acceptSeq(true, 100, 91));
  CHECK(acceptSeq(true, 100, 90));           // salto grande: hub reiniciou
  CHECK(acceptSeq(true, 5000, 1));
  CHECK(acceptSeq(false, 10, 9));            // depois do silêncio aceita qualquer um
  CHECK(acceptSeq(true, 0xFFFFFFFFu, 0));    // virada do contador

  uint32_t b = 0;
  const uint32_t expected[] = {1000, 2000, 4000, 8000, 16000, 30000, 30000};
  for (uint32_t e : expected) {
    b = nextBackoff(b);
    CHECK(b == e);
  }
}

static void testSecrets() {
  CHECK(strcmp(resolveSecret("antiga", "", false, false), "antiga") == 0);
  CHECK(strcmp(resolveSecret("antiga", "nova", false, false), "nova") == 0);
  CHECK(strcmp(resolveSecret("antiga", "nova", false, true), "nova") == 0);
  CHECK(strcmp(resolveSecret("antiga", "", false, true), "") == 0);  // destino mudou
  CHECK(strcmp(resolveSecret("antiga", "nova", true, false), "") == 0);
}

void testVersion() {
  CHECK(newerVersion("1.3.1", "1.3.0"));
  CHECK(newerVersion("1.10.0", "1.9.9"));
  CHECK(newerVersion("2.0.0", "1.99.99"));
  CHECK(!newerVersion("1.3.0", "1.3.0"));
  CHECK(!newerVersion("1.2.9", "1.3.0"));
  CHECK(!newerVersion("", "1.3.0"));
  CHECK(!newerVersion("teste", "1.3.0"));
  HubMessage m;
  CHECK(parse("{\"v\":1,\"seq\":1,\"fw\":\"1.4.0\"}", 1, m) && strcmp(m.firmware, "1.4.0") == 0);
  CHECK(parse("{\"v\":1,\"seq\":1}", 1, m) && m.firmware[0] == '\0');
}

void testBrightness() {
  CHECK(clampPercent(0) == 1 && clampPercent(-5) == 1);  // nunca apaga a luz sem querer
  CHECK(clampPercent(1) == 1 && clampPercent(40) == 40 && clampPercent(100) == 100);
  CHECK(clampPercent(101) == 100 && clampPercent(100000) == 100);
  CHECK(pwmDuty(100) == 255);
  CHECK(pwmDuty(50) == 128);
  CHECK(pwmDuty(1) == 3);  // o mínimo ainda acende
}

int main() {
  testBrightness();
  testParse();
  testColors();
  testLink();
  testSecrets();
  testVersion();
  printf("%d verificacoes, %d falhas\n", checks, failures);
  return failures ? 1 : 0;
}
