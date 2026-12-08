#pragma once
// Lógica pura do tally (sem Arduino/Wi-Fi), para poder ser testada no computador.
// Teste: firmware/tools/host_test/run.sh
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <ArduinoJson.h>

namespace tally {

enum class State : uint8_t { Off = 0, Preview = 1, Program = 2 };

// Mesmos números dos sketches antigos (MODE_NORMAL ... MODE_ON_AIR).
enum class Mode : uint8_t { Normal = 1, PreviewStayOn = 2, ProgramOnly = 3, OnAir = 4 };

enum class Color : uint8_t { Off, Red, Green, Blue, Yellow, Pink, White };

// Estado da cadeia de conexão, do pior para o melhor.
enum class Link : uint8_t { WifiDown, NoHub, HubSilent, Running };

struct HubMessage {
  uint32_t seq = 0;
  bool hasState = false;  // false = o hub está ligado, mas sem sinal da mesa
  bool air = false;      // "no ar" (transmitindo/gravando), usado pelo modo On Air
  State state = State::Off;  // estado da câmera deste tally
  bool listed = false;   // a câmera aparece na mensagem?
  char source[16] = "";  // de onde o hub recebe ("ATEM", "vMix"...), opcional, só para mostrar na página
  char firmware[16] = "";  // versão do programa de tally que o hub tem, opcional
};

// Protocolo v1: {"v":1,"seq":1042,"air":false,"t":{"1":"pgm","2":"pvw","3":"off"}}
// Sem "t", o hub só avisa que está ligado. "seq" é obrigatório: a apresentação de outro tally não o tem.
// Retorna false se a mensagem for inválida ou de outra versão. Câmera ausente = Off (listed=false).
inline bool parseHubMessage(const char* payload, size_t len, uint16_t camNo, HubMessage& out) {
  JsonDocument doc;
  if (deserializeJson(doc, payload, len)) return false;
  if (doc["v"].as<int>() != 1 || !doc["seq"].is<uint32_t>()) return false;
  JsonObjectConst t = doc["t"].as<JsonObjectConst>();
  if (t.isNull() && !doc["t"].isNull()) return false;  // "t" presente, mas não é um objeto

  HubMessage m;
  m.seq = doc["seq"].as<uint32_t>();
  m.hasState = !t.isNull();
  m.air = doc["air"].as<bool>();
  snprintf(m.source, sizeof m.source, "%s", doc["src"] | "");  // corta se for maior que o campo
  snprintf(m.firmware, sizeof m.firmware, "%s", doc["fw"] | "");

  char key[8];
  snprintf(key, sizeof key, "%u", (unsigned)camNo);
  if (t[key].is<const char*>()) {
    m.listed = true;
    const char* s = t[key].as<const char*>();
    if (strcmp(s, "pgm") == 0) m.state = State::Program;
    else if (strcmp(s, "pvw") == 0) m.state = State::Preview;
    else m.state = State::Off;
  }
  out = m;
  return true;
}

// "1.10.0" é mais nova que "1.9.0". Texto que não é versão nunca é considerado mais novo.
inline bool newerVersion(const char* candidate, const char* current) {
  unsigned a[3], b[3];
  if (sscanf(candidate, "%u.%u.%u", &a[0], &a[1], &a[2]) != 3) return false;
  if (sscanf(current, "%u.%u.%u", &b[0], &b[1], &b[2]) != 3) return false;
  for (int i = 0; i < 3; ++i) {
    if (a[i] != b[i]) return a[i] > b[i];
  }
  return false;
}

// Mesma regra do getLedColor() do ATEM_tally_light.ino de 2021.
inline Color colorFor(Mode mode, State state, bool air) {
  if (mode == Mode::OnAir) return air ? Color::Red : Color::Off;
  if (state == State::Program) return Color::Red;
  if ((state == State::Preview || mode == Mode::PreviewStayOn) && mode != Mode::ProgramOnly) return Color::Green;
  return Color::Off;
}

// Cor de aviso quando não está tudo certo. 'blinkOn' alterna a cada 500 ms. Running retorna Off.
//   Sem Wi-Fi: azul piscando (branco fixo se o AP de configuração está ativo)
//   Hub não encontrado: rosa piscando
//   Hub ligado sem sinal da mesa: amarelo piscando (nunca mostra a última cor)
inline Color linkColor(Link link, bool blinkOn, bool apActive) {
  switch (link) {
    case Link::WifiDown: return apActive ? Color::White : (blinkOn ? Color::Blue : Color::Off);
    case Link::NoHub: return blinkOn ? Color::Pink : Color::Off;
    case Link::HubSilent: return blinkOn ? Color::Yellow : Color::Off;
    case Link::Running: return Color::Off;
  }
  return Color::Off;
}

// Cor de um LED conforme o modo dele. Os modos que só usam vermelho (Só programa e No ar) são os
// da luz da frente: não mostram aviso de conexão, que pareceria "no ar" para quem está diante da câmera.
inline Color ledColor(Mode mode, Link link, State state, bool air, bool blinkOn, bool apActive) {
  if (link == Link::Running) return colorFor(mode, state, air);
  if (mode == Mode::ProgramOnly || mode == Mode::OnAir) return Color::Off;
  return linkColor(link, blinkOn, apActive);
}

// bit0 = vermelho, bit1 = verde, bit2 = azul
inline uint8_t colorBits(Color c) {
  switch (c) {
    case Color::Red: return 1;
    case Color::Green: return 2;
    case Color::Blue: return 4;
    case Color::Yellow: return 3;
    case Color::Pink: return 5;
    case Color::White: return 7;
    case Color::Off: return 0;
  }
  return 0;
}

// Brilho de cada luz, em porcentagem. Fora de 1..100 é puxado para o limite.
inline uint8_t clampPercent(long v) { return v < 1 ? 1 : v > 100 ? 100 : static_cast<uint8_t>(v); }

// Valor de PWM (0..255) de uma luz acesa com esse brilho.
inline uint8_t pwmDuty(uint8_t percent) { return static_cast<uint8_t>((clampPercent(percent) * 255u + 50u) / 100u); }

// O hub está vivo se chegou mensagem nos últimos timeoutMs. Seguro contra a virada do millis().
inline bool hubAlive(uint32_t nowMs, uint32_t lastMsgMs, bool haveAny, uint32_t timeoutMs) {
  return haveAny && (uint32_t)(nowMs - lastMsgMs) <= timeoutMs;
}

// Descarta mensagem atrasada. Só recusa um seq um pouco menor que o último enquanto o hub está vivo:
// seq repetido é aceito (batimento) e uma queda grande significa que o hub reiniciou.
inline bool acceptSeq(bool alive, uint32_t lastSeq, uint32_t seq) {
  if (!alive) return true;
  int32_t diff = (int32_t)(seq - lastSeq);
  return diff >= 0 || diff <= -10;
}

inline Link linkState(bool wifiUp, bool hubSeen, bool haveState) {
  if (!wifiUp) return Link::WifiDown;
  if (!hubSeen) return Link::NoHub;
  return haveState ? Link::Running : Link::HubSilent;
}

// Qual senha guardar quando o formulário é salvo (a página nunca mostra a atual).
// Campo vazio mantém a antiga, exceto se o destino mudou: a senha antiga não vai para outra rede.
inline const char* resolveSecret(const char* current, const char* typed, bool clear, bool targetChanged) {
  if (clear) return "";
  if (typed[0] != '\0') return typed;
  return targetChanged ? "" : current;
}

// Espera crescente entre tentativas: 1 s, 2 s, 4 s ... até 30 s.
inline uint32_t nextBackoff(uint32_t currentMs, uint32_t minMs = 1000, uint32_t maxMs = 30000) {
  if (currentMs < minMs) return minMs;
  uint32_t n = currentMs * 2;
  return n > maxMs ? maxMs : n;
}

}  // namespace tally
