#pragma once

#include <Arduino.h>
#include <WiFiClient.h>
#include "MQTT/MqttManager.h"
#include "MQTT/MqttDevice.h"
#include "Config.h"
#include "NetworkManager.h"
#include "Portal.h"
#include "Logs.h"

#include "Frisquet/FrisquetRadio.h"
#include "FrisquetManager.h"
#include "ConnectivityWatchdog.h"

class App {
public:
  App();

  void begin();
  void loop();

private:
  static constexpr uint32_t kTaskWdtTimeoutSec = 60;

  // Dépendances et services
  Config _cfg;
  WiFiClient _wifiClient;
  MqttManager _mqtt;
  NetMgr _networkManager;

  FrisquetManager _frisquetManager;

  // Portail
  Portal* _portal = nullptr;

  // Radio
  FrisquetRadio _radio;

  // AP fallback after disconnect
  bool _apFallbackArmed = false;
  uint32_t _apFallbackAtMs = 0;

  // Résilience autonome (watchdog connectivité + redémarrage planifié)
  ConnectivityWatchdog _connectivityWatchdog;
  bool _rebootScheduled = false;
  uint32_t _rebootAtMs = 0;

  // Étapes
  void initConfig();
  void initNetwork();
  void initMqtt();
  void initPortal();
  void initWatchdog();
  void serviceResilience();
  void requestReboot(uint32_t delayMs = 500);
};
