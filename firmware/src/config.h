#pragma once
// Configuração do tally, salva em /config.json (LittleFS) com identificação e versão.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>

#include "tally_logic.h"

#ifndef TALLY_DEFAULT_LOW_TX
#define TALLY_DEFAULT_LOW_TX 0
#endif

constexpr int CONFIG_VERSION = 1;
constexpr const char* CONFIG_PATH = "/config.json";
constexpr const char* CONFIG_TMP_PATH = "/config.tmp";

struct Config {
  char name[33] = "";
  char ssid[33] = "";
  char pass[64] = "";  // WPA: até 63 caracteres
  char hubIp[16] = "";  // vazio = procurar o hub na rede
  uint16_t camera = 1;
  tally::Mode mode1 = tally::Mode::Normal;
  tally::Mode mode2 = tally::Mode::Normal;
  uint8_t bright1 = 100;  // brilho de cada luz, em porcentagem
  uint8_t bright2 = 100;
  bool lowTx = TALLY_DEFAULT_LOW_TX;
};

inline tally::Mode toMode(int v) {
  return (v >= 1 && v <= 4) ? static_cast<tally::Mode>(v) : tally::Mode::Normal;
}

// Se o arquivo não existir, estiver corrompido ou for de outra versão, 'c' fica com os padrões.
inline bool loadConfig(Config& c) {
  File f = LittleFS.open(CONFIG_PATH, "r");
  if (!f) return false;
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, f);
  f.close();
  if (err || strcmp(doc["magic"] | "", "tally") != 0 || doc["version"].as<int>() != CONFIG_VERSION) return false;

  strlcpy(c.name, doc["name"] | "", sizeof c.name);
  strlcpy(c.ssid, doc["ssid"] | "", sizeof c.ssid);
  strlcpy(c.pass, doc["pass"] | "", sizeof c.pass);
  strlcpy(c.hubIp, doc["hubIp"] | "", sizeof c.hubIp);
  c.camera = doc["camera"] | 1;
  c.mode1 = toMode(doc["mode1"] | 1);
  c.mode2 = toMode(doc["mode2"] | 1);
  c.bright1 = tally::clampPercent(doc["bright1"] | 100);  // configuração salva antes do brilho: 100%
  c.bright2 = tally::clampPercent(doc["bright2"] | 100);
  c.lowTx = doc["lowTx"] | static_cast<bool>(TALLY_DEFAULT_LOW_TX);
  return true;
}

// Grava num arquivo temporário e renomeia, para uma queda de energia não corromper a configuração.
inline bool saveConfig(const Config& c) {
  JsonDocument doc;
  doc["magic"] = "tally";
  doc["version"] = CONFIG_VERSION;
  doc["name"] = c.name;
  doc["ssid"] = c.ssid;
  doc["pass"] = c.pass;
  doc["hubIp"] = c.hubIp;
  doc["camera"] = c.camera;
  doc["mode1"] = static_cast<int>(c.mode1);
  doc["mode2"] = static_cast<int>(c.mode2);
  doc["bright1"] = c.bright1;
  doc["bright2"] = c.bright2;
  doc["lowTx"] = c.lowTx;

  File f = LittleFS.open(CONFIG_TMP_PATH, "w");
  if (!f) return false;
  size_t written = serializeJson(doc, f);
  f.close();
  if (written != measureJson(doc)) return false;
  return LittleFS.rename(CONFIG_TMP_PATH, CONFIG_PATH);
}
