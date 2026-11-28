#pragma once

#if defined(ESP32) && defined(ARDUINO)
#include <Arduino.h>
#include <esp_task_wdt.h>
#endif

namespace WatchdogFeed {

inline bool& armedFlag() {
  static bool armed = false;
  return armed;
}

inline void setArmed(bool armed) {
  armedFlag() = armed;
}

inline bool isArmed() {
  return armedFlag();
}

// Alimente le Task Watchdog uniquement s'il a été armé pour cette tâche.
// À appeler dans les boucles de réessai radio légitimement longues
// (FrisquetRadio::sendAsk/sendInit/sendAnswer/receiveExpected, scan mémoire,
// upload firmware) afin qu'une chaudière éteinte ou hors portée ne provoque
// pas de panic-reboot en boucle, tout en laissant un vrai blocage déclencher
// le watchdog matériel au bout de 60 s.
inline void reset() {
#if defined(ESP32) && defined(ARDUINO)
  if (armedFlag()) {
    esp_task_wdt_reset();
  }
  yield();
#endif
}

}  // namespace WatchdogFeed
