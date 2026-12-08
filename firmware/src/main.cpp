// Firmware do tally: acha o hub na rede, recebe o estado por UDP e mostra a cor. Ver docs/ARQUITETURA.md.
// Nada aqui usa delay(): Wi-Fi e hub são acompanhados a cada volta do loop().
#include <Arduino.h>
#if defined(ESP8266)
#include <ESP8266WebServer.h>
#include <ESP8266WiFi.h>
#include <Updater.h>
using HttpServer = ESP8266WebServer;
#else
#include <Update.h>
#include <WebServer.h>
#include <WiFi.h>
using HttpServer = WebServer;
#endif
#include <LittleFS.h>
#include <WiFiUdp.h>

#include "config.h"
#include "pins.h"
#include "tally_logic.h"
#include "version.h"
#include "web.h"

namespace {

constexpr uint32_t WIFI_ATTEMPT_MS = 10000;   // tempo dado a cada tentativa de associação
constexpr uint32_t AP_AFTER_MS = 20000;       // sem Wi-Fi por mais que isso: abre o AP
constexpr uint32_t HUB_TIMEOUT_MS = 3000;
constexpr uint32_t WEB_IDLE_MS = 15000;
constexpr uint32_t HELLO_MS = 1000;
constexpr uint16_t HUB_PORT = 7411;    // o hub escuta aqui
constexpr uint16_t TALLY_PORT = 7412;  // o tally escuta aqui
constexpr size_t PACKET_MAX = 1536;

Config cfg;
HttpServer server(80);
WiFiUDP udp;

char macId[13];   // MAC sem separadores, minúsculo
char apName[11];  // "Tally-XXXX"

bool apActive = false;
bool wifiUp = false;
bool wifiEverUp = false;
uint32_t wifiSinceMs = 0;  // início da conexão atual, ou da queda
uint32_t wifiBackoffMs = 0;
uint32_t nextWifiAttemptMs = 0;
uint32_t wifiReconnects = 0;
volatile uint16_t lastDropReason = 0;  // queda de uma conexão que estava de pé
volatile uint16_t lastFailReason = 0;  // última tentativa que falhou

bool udpOpen = false;
IPAddress fixedHub;  // só quando o IP do hub foi preenchido
bool useFixedHub = false;
IPAddress hubAddr;
bool hubSeen = false;  // o hub respondeu nos últimos HUB_TIMEOUT_MS
uint32_t lastHubSeenMs = 0;
uint32_t hubFinds = 0;
uint32_t nextHelloMs = 0;

tally::HubMessage hub;
bool haveState = false;
uint32_t lastStateMs = 0;
uint32_t badMessages = 0;

uint32_t restartAtMs = 0;
uint32_t lastWebMs = 0;  // último pedido à página (0 = nenhum)

bool scanning = false;
String scanList;  // redes vistas na última busca, já em HTML (botões)

constexpr uint8_t TEST_BRIGHTNESS = 3;
uint8_t testLed = 0;  // 0 = nada; 1 ou 2 = piscando essa luz; TEST_BRIGHTNESS = mostrando o brilho
uint32_t testLedUntilMs = 0;
uint8_t testBright1 = 100, testBright2 = 100;  // brilho escolhido na página, ainda não salvo

String updateError;       // motivo da recusa ou falha da atualização em andamento
bool updateDone = false;  // imagem recebida inteira e conferida

bool due(uint32_t now, uint32_t at) { return static_cast<int32_t>(now - at) >= 0; }

// ---------- LEDs ----------

// 'duty' vai de 0 (apagado) a 255 (brilho total). Só escreve quando muda: repetir o PWM a cada volta
// do loop faria a luz tremer. O setup() deixa todos os pinos apagados, como o estado inicial daqui.
void writePin(uint8_t pin, uint8_t duty) {
  static uint8_t last[40] = {0};
  if (last[pin] == duty) return;
  last[pin] = duty;
  analogWrite(pin, TALLY_LED_ON_LEVEL == HIGH ? duty : 255 - duty);
}

void writeLed(uint8_t r, uint8_t g, uint8_t b, tally::Color c, uint8_t percent) {
  uint8_t bits = tally::colorBits(c);
  uint8_t on = tally::pwmDuty(percent);
  writePin(r, (bits & 1) ? on : 0);
  writePin(g, (bits & 2) ? on : 0);
  writePin(b, (bits & 4) ? on : 0);
}

tally::Link currentLink() {
  // millis() lido aqui, depois de hubTick(), para nunca ser anterior a lastStateMs.
  haveState = tally::hubAlive(millis(), lastStateMs, haveState, HUB_TIMEOUT_MS);
  return tally::linkState(wifiUp, hubSeen, haveState);
}

void updateLeds() {
  if (testLed != 0 && due(millis(), testLedUntilMs)) testLed = 0;
  if (testLed == TEST_BRIGHTNESS) {  // as duas em vermelho, com o brilho escolhido na página
    writeLed(PIN_RED1, PIN_GREEN1, PIN_BLUE1, tally::Color::Red, testBright1);
    writeLed(PIN_RED2, PIN_GREEN2, PIN_BLUE2, tally::Color::Red, testBright2);
    return;
  }
  if (testLed != 0) {  // pisca em vermelho só a luz escolhida
    tally::Color c = (millis() / 250) % 2 == 0 ? tally::Color::Red : tally::Color::Off;
    writeLed(PIN_RED1, PIN_GREEN1, PIN_BLUE1, testLed == 1 ? c : tally::Color::Off, cfg.bright1);
    writeLed(PIN_RED2, PIN_GREEN2, PIN_BLUE2, testLed == 2 ? c : tally::Color::Off, cfg.bright2);
    return;
  }
  tally::Link link = currentLink();
  bool blinkOn = (millis() / 500) % 2 == 0;
  writeLed(PIN_RED1, PIN_GREEN1, PIN_BLUE1,
           tally::ledColor(cfg.mode1, link, hub.state, hub.air, blinkOn, apActive), cfg.bright1);
  writeLed(PIN_RED2, PIN_GREEN2, PIN_BLUE2,
           tally::ledColor(cfg.mode2, link, hub.state, hub.air, blinkOn, apActive), cfg.bright2);
}

// ---------- Wi-Fi ----------

void applyTxPower() {
  if (!cfg.lowTx) return;
#if defined(ESP8266)
  WiFi.setOutputPower(8.5f);
#else
  WiFi.setTxPower(WIFI_POWER_8_5dBm);
#endif
}

void disableSleep() {
#if defined(ESP8266)
  WiFi.setSleepMode(WIFI_NONE_SLEEP);
#else
  WiFi.setSleep(false);
#endif
}

void startWifiAttempt() {
  Serial.printf("Tentando Wi-Fi \"%s\" (%s), falha anterior %u\n", cfg.ssid, cfg.pass[0] ? "com senha" : "sem senha",
                static_cast<unsigned>(lastFailReason));
  WiFi.disconnect();
  WiFi.begin(cfg.ssid, cfg.pass);
  applyTxPower();  // no ESP32-C3 SuperMini precisa vir depois do begin()
}

// Busca assíncrona das redes que o rádio enxerga (só 2,4 GHz), para a página e a Serial.
void startScan() {
  WiFi.disconnect();  // uma tentativa em andamento atrapalha a busca
  WiFi.scanDelete();
  WiFi.scanNetworks(true, true);
  scanning = true;
}

void scanTick() {
  if (!scanning) return;
  int n = WiFi.scanComplete();
  if (n == -1) return;  // ainda buscando
  scanning = false;
  scanList = "";
  Serial.printf("Rede: %d encontradas\n", n > 0 ? n : 0);
  for (int i = 0; i < n; ++i) {
    String ssid = WiFi.SSID(i);
    Serial.printf("Rede \"%s\" canal %d, %d dBm\n", ssid.c_str(), static_cast<int>(WiFi.channel(i)),
                  static_cast<int>(WiFi.RSSI(i)));
    if (ssid.length() == 0 || scanList.length() > 1500) continue;
    String name = htmlEscape(ssid.c_str());
    String attr = String(F("data-s=\"")) + name + '"';
    if (scanList.indexOf(attr) >= 0) continue;  // mesma rede em mais de um roteador
    scanList += F("<button type=\"button\" ");
    scanList += attr;
    scanList += '>';
    scanList += name;
    if (ssid.startsWith(" ") || ssid.endsWith(" ")) scanList += F(" (tem espaço)");
    scanList += F("</button>");
  }
  WiFi.scanDelete();
  nextWifiAttemptMs = millis();
}

void startAp() {
  WiFi.mode(WIFI_AP_STA);
  apActive = WiFi.softAP(apName);
  applyTxPower();
  Serial.printf("AP de configuracao %s: %s\n", apName, apActive ? "ativo" : "falhou");
  startScan();
}

void stopAp() {
  WiFi.softAPdisconnect(true);
  apActive = false;
  disableSleep();
}

#if defined(ESP8266)
WiFiEventHandler disconnectHandler;
#endif

void noteDisconnect(uint16_t reason) {
  if (reason == 8) return;  // ASSOC_LEAVE: fomos nós que desconectamos
  lastFailReason = reason;
  if (wifiUp) lastDropReason = reason;
}

void setupWifi() {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);  // a reconexão é nossa, com espera crescente
  disableSleep();
#if defined(ESP8266)
  disconnectHandler = WiFi.onStationModeDisconnected(
      [](const WiFiEventStationModeDisconnected& e) { noteDisconnect(e.reason); });
#else
  WiFi.onEvent([](arduino_event_id_t, arduino_event_info_t info) { noteDisconnect(info.wifi_sta_disconnected.reason); },
               ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
#endif
}

void wifiTick() {
  uint32_t now = millis();
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiUp) {
      wifiUp = true;
      if (wifiEverUp) ++wifiReconnects;
      wifiEverUp = true;
      wifiSinceMs = now;
      wifiBackoffMs = 0;
      Serial.printf("Wi-Fi conectado, IP %s\n", WiFi.localIP().toString().c_str());
    }
    if (apActive && WiFi.softAPgetStationNum() == 0) stopAp();
    return;
  }

  if (wifiUp) {
    wifiUp = false;
    wifiSinceMs = now;
    nextWifiAttemptMs = now;
    Serial.println("Wi-Fi caiu");
  }
  bool configured = cfg.ssid[0] != '\0';
  if (!apActive && (!configured || now - wifiSinceMs > AP_AFTER_MS)) startAp();
  if (!configured || scanning) return;
  // Com a página aberta pelo AP, não procurar a rede: a busca troca de canal e derruba o acesso.
  // Um celular só associado ao AP, sem usar a página, não impede a reconexão.
  if (apActive && lastWebMs != 0 && now - lastWebMs < WEB_IDLE_MS) return;

  if (due(now, nextWifiAttemptMs)) {
    startWifiAttempt();
    wifiBackoffMs = tally::nextBackoff(wifiBackoffMs);
    nextWifiAttemptMs = now + WIFI_ATTEMPT_MS + wifiBackoffMs;
  }
}

// ---------- Hub ----------

void forgetHub() {
  hubSeen = false;
  haveState = false;
}

// Endereço de difusão da rede do Wi-Fi: assim a chamada não sai pelo AP de configuração.
IPAddress broadcastAddress() {
  IPAddress ip = WiFi.localIP(), mask = WiFi.subnetMask(), out;
  for (int i = 0; i < 4; ++i) out[i] = ip[i] | static_cast<uint8_t>(~mask[i]);
  return out;
}

// "Estou aqui": é assim que o hub conhece o tally e passa a responder direto para ele.
void sendHello() {
  JsonDocument doc;
  doc["v"] = 1;
  doc["id"] = macId;
  doc["cam"] = cfg.camera;
  doc["name"] = cfg.name;
  doc["rssi"] = WiFi.RSSI();
  doc["board"] = TALLY_BOARD;
  doc["fw"] = TALLY_VERSION;
  doc["free"] = ESP.getFreeSketchSpace();  // espaço para receber uma atualização
  char out[384];
  size_t len = serializeJson(doc, out, sizeof out);
  IPAddress to = useFixedHub ? fixedHub : hubSeen ? hubAddr : broadcastAddress();
  if (!udp.beginPacket(to, HUB_PORT)) return;
  udp.write(reinterpret_cast<const uint8_t*>(out), len);
  udp.endPacket();
}

void onHubPacket(const char* data, size_t len, const IPAddress& from) {
  if (useFixedHub && from != fixedHub) return;
  if (hubSeen && from != hubAddr) return;  // um hub por vez: só troca depois que o atual sumir
  tally::HubMessage m;
  if (!tally::parseHubMessage(data, len, cfg.camera, m)) {
    ++badMessages;
    return;
  }
  uint32_t now = millis();
  if (!tally::acceptSeq(hubSeen, hub.seq, m.seq)) return;  // pacote atrasado
  if (!hubSeen) {
    hubSeen = true;
    hubAddr = from;
    ++hubFinds;
    Serial.printf("Hub encontrado em %s\n", from.toString().c_str());
  }
  lastHubSeenMs = now;
  hub = m;
  haveState = m.hasState;
  if (haveState) lastStateMs = now;
}

void hubTick() {
  if (!wifiUp) {
    if (udpOpen) {
      udp.stop();
      udpOpen = false;
    }
    forgetHub();
    return;
  }
  if (!udpOpen) {
    udpOpen = udp.begin(TALLY_PORT);
    nextHelloMs = millis();
    if (!udpOpen) return;
  }
  static char packet[PACKET_MAX];
  for (int i = 0; i < 8 && udp.parsePacket() > 0; ++i) {
    int len = udp.read(packet, sizeof packet);
    if (len > 0) onHubPacket(packet, len, udp.remoteIP());
#if !defined(ESP8266)
    udp.flush();  // o core do ESP32 só entrega o próximo pacote depois de descartar o atual
#endif
  }
  uint32_t now = millis();
  if (hubSeen && !tally::hubAlive(now, lastHubSeenMs, true, HUB_TIMEOUT_MS)) {
    forgetHub();
    Serial.println("Hub sumiu, procurando de novo");
  }
  if (due(now, nextHelloMs)) {
    sendHello();
    nextHelloMs = now + HELLO_MS;
  }
}
// ---------- Página web ----------

String reasonText(uint16_t reason) {
  const char* name = "";
  switch (reason) {
    case 0: return String("nenhuma");
    case 2: name = "autenticação expirou"; break;
    case 15:
    case 204: name = "falha no handshake (senha?)"; break;
    case 200: name = "sinal do AP perdido"; break;
    case 201: name = "rede não encontrada"; break;
    case 202: name = "autenticação recusada"; break;
    case 203: name = "associação recusada"; break;
    default: name = "outro";
  }
  return String(reason) + " - " + name;
}

void handleStatus() {
  uint32_t now = millis();
  lastWebMs = now;  // a página aberta consulta /status a cada 2 s
  tally::Link link = currentLink();
  JsonDocument out_doc;
  const char* state = "off";
  String summary;
  switch (link) {
    case tally::Link::WifiDown:
      state = "semwifi";
      summary = F("Confira o nome da rede e a senha.");
      break;
    case tally::Link::NoHub:
      state = "semcentral";
      summary = useFixedHub ? F("Confira o IP do hub (em Avançado) e se ele está ligado.")
                            : F("Procurando o hub na rede. Confira se ele está ligado.");
      break;
    case tally::Link::HubSilent:
      state = "semhub";
      summary = String(F("O hub está ligado, mas sem sinal do ")) + (hub.source[0] ? hub.source : "equipamento") + '.';
      break;
    case tally::Link::Running:
      if (!hub.listed) {
        state = "semcamera";
        summary = String(F("O hub não tem a câmera ")) + cfg.camera + '.';
      } else {
        if (hub.state == tally::State::Program) state = "pgm";
        if (hub.state == tally::State::Preview) state = "pvw";
        summary = hub.source[0] ? String(F("Hub recebendo de: ")) + hub.source : String(F("Hub conectado."));
      }
      break;
  }
  out_doc["estado"] = state;
  out_doc["resumo"] = summary;
  out_doc["versao"] = TALLY_VERSION;
  bool compared = hubSeen && hub.firmware[0] != 0;
  out_doc["comparado"] = compared;  // o hub disse qual versão ele tem
  out_doc["nova"] = compared && tally::newerVersion(hub.firmware, TALLY_VERSION) ? hub.firmware : "";
  out_doc["paginahub"] = hubSeen ? String("http://") + hubAddr.toString() + ":8080" : String("");

  JsonObject doc = out_doc["diag"].to<JsonObject>();
  doc["Wi-Fi"] = wifiUp ? "conectado" : "desconectado";
  doc["Rede"] = cfg.ssid;
  doc["IP"] = wifiUp ? WiFi.localIP().toString() : String("-");
  doc["Sinal (dBm)"] = wifiUp ? String(WiFi.RSSI()) : String("-");
  doc["Tempo conectado (s)"] = wifiUp ? (now - wifiSinceMs) / 1000 : 0;
  doc["Reconexões Wi-Fi"] = wifiReconnects;
  doc["Última queda do Wi-Fi"] = reasonText(lastDropReason);
  doc["Última falha ao conectar"] = reasonText(lastFailReason);
  doc["Hub"] = hubSeen ? hubAddr.toString() : String("procurando");
  doc["Vezes que achou o hub"] = hubFinds;
  doc["Câmera na mensagem"] = link == tally::Link::Running ? (hub.listed ? "sim" : "não") : "-";
  doc["Mensagens inválidas"] = badMessages;
  doc["Ligado há (s)"] = now / 1000;
  doc["Versão"] = TALLY_VERSION " (" TALLY_BOARD ")";
  String out;
  serializeJson(out_doc, out);
  server.sendHeader("Cache-Control", "no-store");
  server.send(200, "application/json; charset=utf-8", out);
}

// Resposta do formulário. Quando salva, volta sozinha para a página depois do reinício.
void reply(int code, const char* text) {
  server.setContentLength(CONTENT_LENGTH_UNKNOWN);
  server.send(code, "text/html; charset=utf-8", "");
  server.sendContent_P(PAGE_HEAD);
  String p = String(F("<section><h2>")) + text + F("</h2>");
  if (code == 200) {
    p += F("<span class=\"h\">Se a rede ou o endereço mudou, abra o novo endereço do tally.</span></section>"
           "<script>setTimeout(()=>location.href='/',12000)</script>");
  } else {
    p += F("<button onclick=\"history.back()\">Voltar</button></section>");
  }
  p += F("</main></body></html>");
  server.sendContent(p);
  server.sendContent("");
}

void handleTestLed() {
  long n = server.arg("n").toInt();
  if (server.hasArg("b1") && server.hasArg("b2")) {  // ver o brilho antes de salvar
    testBright1 = tally::clampPercent(server.arg("b1").toInt());
    testBright2 = tally::clampPercent(server.arg("b2").toInt());
    testLed = TEST_BRIGHTNESS;
    testLedUntilMs = millis() + 5000;
  } else if (n == 1 || n == 2) {
    testLed = n;
    testLedUntilMs = millis() + 3000;
  }
  server.send(204, "text/plain", "");
}

// ---------- Atualização pelo hub ----------

// Branco enquanto grava. A luz da frente fica apagada.
void showUpdating() {
  auto color = [](tally::Mode m) {
    return m == tally::Mode::ProgramOnly || m == tally::Mode::OnAir ? tally::Color::Off : tally::Color::White;
  };
  writeLed(PIN_RED1, PIN_GREEN1, PIN_BLUE1, color(cfg.mode1), cfg.bright1);
  writeLed(PIN_RED2, PIN_GREEN2, PIN_BLUE2, color(cfg.mode2), cfg.bright2);
}

// A imagem só é usada se chegar inteira e com o MD5 certo; senão o programa atual continua.
void handleUpdateUpload() {
  HTTPUpload& upload = server.upload();
  if (upload.status == UPLOAD_FILE_START) {
    updateError = "";
    updateDone = false;
    long size = server.arg("size").toInt();
    String md5 = server.arg("md5");
    // O cabeçalho próprio impede que uma página aberta no navegador do computador dispare a atualização.
    if (server.header("X-Tally-Hub") != "1" || !hubSeen || server.client().remoteIP() != hubAddr) {
      updateError = F("somente o hub pode atualizar");
    } else if (haveState && hub.state == tally::State::Program) {
      updateError = F("o tally está no ar");
    } else if (size <= 0 || md5.length() != 32) {
      updateError = F("pedido incompleto");
    } else if (!Update.begin(size)) {
      updateError = F("sem espaço para a atualização");
    } else {
      Update.setMD5(md5.c_str());
      showUpdating();
    }
  } else if (upload.status == UPLOAD_FILE_WRITE) {
    if (updateError.length() == 0 && Update.write(upload.buf, upload.currentSize) != upload.currentSize) {
      updateError = F("falha ao gravar");
      Update.end();
    }
  } else if (upload.status == UPLOAD_FILE_END) {
    if (updateError.length() == 0) {
      updateDone = Update.end();
      if (!updateDone) updateError = F("arquivo incompleto ou corrompido");
    }
  } else if (upload.status == UPLOAD_FILE_ABORTED) {
    Update.end();
    updateError = F("envio interrompido");
  }
}

void handleUpdateDone() {
  if (!updateDone) {
    server.send(409, "text/plain; charset=utf-8", updateError.length() ? updateError : String(F("nada recebido")));
    return;
  }
  server.send(200, "text/plain", "ok");
  restartAtMs = millis() + 1000;
}

// Rejeita em vez de cortar: um SSID ou senha truncados só apareceriam como "não conecta".
bool tooLong(const char* field, size_t size) { return server.arg(field).length() >= size; }

void handleSave() {
  Config c = cfg;
  if (tooLong("name", sizeof c.name) || tooLong("ssid", sizeof c.ssid) || tooLong("pass", sizeof c.pass) ||
      tooLong("hubip", sizeof c.hubIp)) {
    return reply(400, "Algum campo passou do tamanho máximo. Nada foi salvo.");
  }
  long cam = server.arg("cam").toInt();
  if (cam < 1 || cam > 9999) return reply(400, "Número da câmera inválido. Nada foi salvo.");
  IPAddress check;
  if (server.arg("hubip").length() > 0 && !check.fromString(server.arg("hubip"))) {
    return reply(400, "IP do hub inválido. Deixe vazio para achar sozinho. Nada foi salvo.");
  }

  strlcpy(c.name, server.arg("name").c_str(), sizeof c.name);
  strlcpy(c.ssid, server.arg("ssid").c_str(), sizeof c.ssid);
  strlcpy(c.hubIp, server.arg("hubip").c_str(), sizeof c.hubIp);
  c.camera = cam;
  c.mode1 = toMode(server.arg("m1").toInt());
  c.mode2 = toMode(server.arg("m2").toInt());
  if (server.hasArg("b1")) c.bright1 = tally::clampPercent(server.arg("b1").toInt());
  if (server.hasArg("b2")) c.bright2 = tally::clampPercent(server.arg("b2").toInt());
  c.lowTx = server.hasArg("lowtx");

  bool wifiTargetChanged = strcmp(c.ssid, cfg.ssid) != 0;
  String pass = server.arg("pass");
  strlcpy(c.pass, tally::resolveSecret(cfg.pass, pass.c_str(), server.hasArg("clearpass"), wifiTargetChanged),
          sizeof c.pass);

  size_t passLen = strlen(c.pass);
  if (passLen > 0 && passLen < 8) return reply(400, "A senha do Wi-Fi precisa ter de 8 a 63 caracteres. Nada foi salvo.");
  if (!saveConfig(c)) return reply(500, "Falha ao gravar a configuração.");
  reply(200, "Salvo. O tally vai reiniciar.");
  restartAtMs = millis() + 1000;
}

void setupWeb() {
  server.on("/", HTTP_GET, []() {
    lastWebMs = millis();
    server.setContentLength(CONTENT_LENGTH_UNKNOWN);
    server.send(200, "text/html; charset=utf-8", "");
    server.sendContent_P(PAGE_HEAD);
    server.sendContent(buildBody(cfg, macId, scanList));
    server.sendContent_P(PAGE_TAIL);
    server.sendContent("");
  });
  server.on("/status", HTTP_GET, handleStatus);
  server.on("/testled", HTTP_POST, handleTestLed);
  server.on("/save", HTTP_POST, handleSave);
  server.on("/update", HTTP_POST, handleUpdateDone, handleUpdateUpload);
#if defined(ESP8266)
  server.collectHeaders("X-Tally-Hub");  // aqui a biblioteca recebe os nomes soltos
#else
  static const char* headers[] = {"X-Tally-Hub"};
  server.collectHeaders(headers, 1);
#endif
  server.begin();
}

}  // namespace

void setup() {
  const uint8_t pins[] = {PIN_RED1, PIN_GREEN1, PIN_BLUE1, PIN_RED2, PIN_GREEN2, PIN_BLUE2};
  for (uint8_t pin : pins) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, TALLY_LED_OFF_LEVEL);
  }

  Serial.begin(115200);
#if defined(ARDUINO_USB_CDC_ON_BOOT) && ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxTimeoutMs(0);  // sem computador no USB, a Serial não pode travar o loop
#endif

#if defined(ESP8266)
  bool fsOk = LittleFS.begin();
#else
  bool fsOk = LittleFS.begin(true);  // formata na primeira vez
#endif
  if (!fsOk) Serial.println("LittleFS indisponivel");
  if (fsOk && !loadConfig(cfg)) Serial.println("Sem configuracao valida, usando o padrao");

  setupWifi();
  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(macId, sizeof macId, "%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  snprintf(apName, sizeof apName, "Tally-%02X%02X", mac[4], mac[5]);

  useFixedHub = cfg.hubIp[0] != '\0' && fixedHub.fromString(cfg.hubIp);
  wifiSinceMs = millis();
  nextWifiAttemptMs = wifiSinceMs;
  wifiTick();  // com SSID: primeira tentativa. Sem SSID: abre o AP.
  setupWeb();
}

void loop() {
  scanTick();
  wifiTick();
  server.handleClient();
  hubTick();
  updateLeds();
  if (restartAtMs != 0 && due(millis(), restartAtMs)) ESP.restart();
}
