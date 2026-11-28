#pragma once

#include <stdint.h>

// Surveillance autonome de la connectivité Wi-Fi / MQTT.
// Déclenche un redémarrage propre après une coupure continue prolongée,
// sans jamais boucler au démarrage ni interrompre une mise à jour OTA
// ou un boîtier vierge sans Wi-Fi configuré.
class ConnectivityWatchdog {
public:
  static constexpr uint32_t kDefaultOfflineRebootMs = 15UL * 60UL * 1000UL;
  static constexpr uint32_t kDefaultMinUptimeMs = 15UL * 60UL * 1000UL;

  explicit ConnectivityWatchdog(uint32_t offlineRebootMs = kDefaultOfflineRebootMs,
                                uint32_t minUptimeMs = kDefaultMinUptimeMs)
      : _offlineRebootMs(offlineRebootMs), _minUptimeMs(minUptimeMs) {
    if (_minUptimeMs == 0) _minUptimeReached = true;
  }

  bool update(uint32_t nowMs,
              bool wifiConfigured,
              bool wifiConnected,
              bool mqttConfigured,
              bool mqttConnected,
              bool inhibit = false) {
    if (!_minUptimeReached && nowMs >= _minUptimeMs) {
      _minUptimeReached = true;
    }

    if (!wifiConfigured) {
      reset();
      return false;
    }

    const bool healthy = wifiConnected && (!mqttConfigured || mqttConnected);
    if (healthy) {
      reset();
      return false;
    }

    if (!_offlineActive) {
      _offlineActive = true;
      _offlineSinceMs = nowMs;
      return false;
    }

    if (inhibit || _rebootTriggered || !_minUptimeReached) {
      return false;
    }

    if (static_cast<uint32_t>(nowMs - _offlineSinceMs) >= _offlineRebootMs) {
      _rebootTriggered = true;
      return true;
    }

    return false;
  }

  void reset() {
    _offlineActive = false;
    _rebootTriggered = false;
  }

  bool isOffline() const { return _offlineActive; }

  uint32_t offlineDurationMs(uint32_t nowMs) const {
    return _offlineActive ? static_cast<uint32_t>(nowMs - _offlineSinceMs) : 0;
  }

private:
  uint32_t _offlineRebootMs;
  uint32_t _minUptimeMs;
  uint32_t _offlineSinceMs = 0;
  bool _offlineActive = false;
  bool _minUptimeReached = false;
  bool _rebootTriggered = false;
};
