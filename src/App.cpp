#include "App.h"
#include "WatchdogFeed.h"
#include <Board.h>
#if defined(ESP32)
#include <esp_idf_version.h>
#include <esp_task_wdt.h>
#endif

App::App() : _mqtt(_wifiClient), _frisquetManager(_radio, _cfg, _mqtt) {}

void App::begin() {
  Serial.begin(115200);
  delay(50);

#if defined(BOARD_HELTEC)
  Heltec.begin(false /*DisplayEnable disable*/, false /*LoRa Disable*/, true /*Serial Enable*/);
#endif

  initConfig();
  initWatchdog();
  initNetwork();
  initMqtt();
  initPortal();

  _frisquetManager.begin();
}

void App::loop() {
  // boucle des services
  serviceResilience();
  _networkManager.loop();
  if (_apFallbackArmed && !WiFi.isConnected()) {
    if ((int32_t)(millis() - _apFallbackAtMs) >= 0) {
      _apFallbackArmed = false;
      WiFi.mode(WIFI_AP_STA);
      info("[WIFI] AP fallback activé après délai.");
    }
  }
  _portal->loop();
  _mqtt.loop();
  _frisquetManager.loop();
  delay(10);
}

void App::initConfig() {
  _cfg.load();
}

void App::initNetwork() {
    _networkManager.onConnected([&](){
        info("[WIFI] CONNECTED  IP=%s  RSSI=%ddBm\n", _networkManager.ipStr().c_str(), _networkManager.rssi());
        _apFallbackArmed = false;
        WiFi.softAPdisconnect(true);
        WiFi.mode(WIFI_STA);
    });
    _networkManager.onDisconnected([&](const String& reason){
        info("[WIFI] DISCONNECTED (%s)\n", reason.c_str());
        _apFallbackArmed = true;
        _apFallbackAtMs = millis() + 60000;
    });

    _networkManager.begin(_cfg.getWiFiOptions());
}

void App::initMqtt() {
  _mqtt.begin(_cfg.getMQTTOptions());
  _frisquetManager.onRebootRequested([this]() {
    requestReboot(500);
  });
}

void App::initPortal() {
  _portal = new Portal(_frisquetManager);
  _portal->begin(/*startApFallbackIfNoWifi=*/true);

  info("[PORTAIL] Portail initialisé.");
}

void App::initWatchdog() {
#if defined(ESP32)
#if defined(ESP_IDF_VERSION_MAJOR) && ESP_IDF_VERSION_MAJOR >= 5
  esp_task_wdt_config_t cfg = {};
  cfg.timeout_ms = kTaskWdtTimeoutSec * 1000UL;
  cfg.idle_core_mask = 0;
  cfg.trigger_panic = true;
  if (esp_task_wdt_reconfigure(&cfg) != ESP_OK) {
    esp_task_wdt_init(&cfg);
  }
#else
  esp_task_wdt_init(kTaskWdtTimeoutSec, true);
#endif
  const esp_err_t addErr = esp_task_wdt_add(nullptr);
  if (addErr == ESP_OK || addErr == ESP_ERR_INVALID_STATE) {
    WatchdogFeed::setArmed(true);
  }
#endif
}

void App::requestReboot(uint32_t delayMs) {
  _rebootScheduled = true;
  _rebootAtMs = millis() + delayMs;
}

void App::serviceResilience() {
  WatchdogFeed::reset();

  if (_rebootScheduled && static_cast<int32_t>(millis() - _rebootAtMs) >= 0) {
    info("[SYSTEM] Redémarrage planifié.");
    ESP.restart();
  }

  const bool wifiConfigured = !_cfg.getWiFiOptions().ssid.isEmpty();
  const bool mqttConfigured = !_cfg.getMQTTOptions().host.isEmpty();
  const bool inhibit = (_portal != nullptr) && _portal->isFirmwareUploadActive();
  if (_connectivityWatchdog.update(millis(), wifiConfigured, WiFi.isConnected(),
                                   mqttConfigured, _mqtt.connected(), inhibit)) {
    info("[WATCHDOG] Réseau/MQTT indisponible depuis 15 min, redémarrage autonome.");
    ESP.restart();
  }
}
