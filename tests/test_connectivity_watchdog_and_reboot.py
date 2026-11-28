"""Verify ConnectivityWatchdog auto-reboot policy and MQTT remote reboot command guard."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
fm_cpp = (ROOT / "src/FrisquetManager.cpp").read_text(encoding="utf-8")
app_cpp = (ROOT / "src/App.cpp").read_text(encoding="utf-8")
radio_cpp = (ROOT / "src/Frisquet/FrisquetRadio.cpp").read_text(encoding="utf-8")
portal_cpp = (ROOT / "src/Portal.cpp").read_text(encoding="utf-8")
wdt_h = (ROOT / "src/WatchdogFeed.h").read_text(encoding="utf-8")


def extract(text, signature):
    start = text.index(signature)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


handle_reboot = extract(fm_cpp, "bool FrisquetManager::handleRebootCommand(")
assert "esp_task_wdt_reset()" in wdt_h, "hardware task WDT reset manquant dans WatchdogFeed.h"
assert "esp_task_wdt_add(" in app_cpp, "hardware task WDT init manquant dans App.cpp"
assert "WatchdogFeed::setArmed(true)" in app_cpp, "WatchdogFeed non armé dans App.cpp"
assert "WatchdogFeed::reset()" in extract(app_cpp, "void App::serviceResilience(")
for fn_sig in (
    "int16_t FrisquetRadio::sendAsk(",
    "int16_t FrisquetRadio::sendInit(",
    "int16_t FrisquetRadio::sendAnswer(",
    "int16_t FrisquetRadio::receiveExpected(",
):
    body = extract(radio_cpp, fn_sig)
    assert "WatchdogFeed::reset()" in body, f"WatchdogFeed::reset() manquant dans {fn_sig}"
for fn_sig in (
    "void Portal::handleUpdateUpload(",
    "void Portal::handleMemoryScan(",
):
    body = extract(portal_cpp, fn_sig)
    assert "WatchdogFeed::reset()" in body, f"WatchdogFeed::reset() manquant dans {fn_sig}"
assert "reboot" in fm_cpp and "device_class" in fm_cpp and "restart" in fm_cpp

code = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <string>
#include "ConnectivityWatchdog.h"
#include "WatchdogFeed.h"

struct String : std::string {
    using std::string::string;
    void trim() {
        while (!empty() && (front() == ' ' || front() == '\n' || front() == '\r' || front() == '\t')) erase(begin());
        while (!empty() && (back() == ' ' || back() == '\n' || back() == '\r' || back() == '\t')) pop_back();
    }
};

static uint32_t fakeNow = 0;
static uint32_t millis() { return fakeNow; }
static void info(const char*, ...) {}

struct MqttDevice {};
struct FakeMqtt {
    int offlinePublishes = 0;
    bool publishAvailability(const MqttDevice&, bool online) {
        if (!online) ++offlinePublishes;
        return true;
    }
};

class FrisquetManager {
public:
    static constexpr uint32_t kRebootMinUptimeMs = 30000UL;
    FakeMqtt _mqtt;
    MqttDevice _device;
    std::function<void()> _onRebootRequested;
    bool handleRebootCommand(const String& payload);
};

''' + handle_reboot + r'''

int main() {
    constexpr uint32_t k15Min = 15UL * 60UL * 1000UL;

    // 1) Boîtier vierge (Wi-Fi non configuré) : ne redémarre jamais.
    {
        ConnectivityWatchdog wd;
        for (uint32_t t = 0; t <= 4 * k15Min; t += 60000) {
            assert(!wd.update(t, false, false, false, false, false));
        }
    }

    // 2) Coupure MQTT continue de 15 min après fonctionnement sain -> redémarre 1 fois.
    {
        ConnectivityWatchdog wd;
        assert(!wd.update(k15Min, true, true, true, true, false));
        assert(!wd.update(k15Min + 1000, true, true, true, false, false));
        assert(wd.isOffline());
        assert(!wd.update(k15Min + 1000 + k15Min - 1, true, true, true, false, false));
        assert(wd.update(k15Min + 1000 + k15Min, true, true, true, false, false));
        // Ne re-déclenche pas une seconde fois tant que l'état ne change pas.
        assert(!wd.update(k15Min + 2000 + k15Min, true, true, true, false, false));
    }

    // 3) Reprise avant 15 min : réinitialise complètement le compteur.
    {
        ConnectivityWatchdog wd;
        assert(!wd.update(k15Min, true, true, true, true, false));
        assert(!wd.update(k15Min + 1000, true, false, true, false, false));
        assert(!wd.update(k15Min + 1000 + 10UL * 60000UL, true, true, true, true, false));
        assert(!wd.isOffline());
        assert(!wd.update(k15Min + 2000 + 10UL * 60000UL, true, false, true, false, false));
        assert(!wd.update(k15Min + 2000 + 24UL * 60000UL, true, false, true, false, false));
        assert(wd.update(k15Min + 2000 + 25UL * 60000UL, true, false, true, false, false));
    }

    // 4) Inhibition pendant upload OTA HTTP : diffère le reboot jusqu'à fin d'upload.
    {
        ConnectivityWatchdog wd;
        assert(!wd.update(k15Min, true, true, true, true, false));
        assert(!wd.update(k15Min + 1000, true, true, true, false, true));
        assert(!wd.update(k15Min + 1000 + k15Min + 60000, true, true, true, false, true));
        assert(wd.update(k15Min + 1000 + k15Min + 61000, true, true, true, false, false));
    }

    // 5) Anti-boucle au démarrage : si la coupure commence à t=0, attend au moins 15 min.
    {
        ConnectivityWatchdog wd;
        assert(!wd.update(0, true, false, true, false, false));
        assert(!wd.update(k15Min - 1, true, false, true, false, false));
        assert(wd.update(k15Min, true, false, true, false, false));
    }

    // 6) Débordement de millis() (49,7 jours) après atteinte de minUptime.
    {
        ConnectivityWatchdog wd;
        assert(!wd.update(k15Min, true, true, true, true, false));
        assert(!wd.update(UINT32_MAX - 5000, true, true, true, false, false));
        assert(!wd.update(k15Min - 6000, true, true, true, false, false));
        assert(wd.update(k15Min - 4000, true, true, true, false, false));
    }

    // 7) Bouton MQTT de redémarrage : garde 30 s au boot, payload strict 'PRESS', publie offline.
    {
        FrisquetManager fm;
        int reboots = 0;
        fm._onRebootRequested = [&]() { ++reboots; };

        fakeNow = 10000; // < 30 s -> ignoré (anti-boucle sur message retenu)
        assert(!fm.handleRebootCommand("PRESS"));
        assert(reboots == 0 && fm._mqtt.offlinePublishes == 0);

        fakeNow = 45000;
        assert(!fm.handleRebootCommand(""));
        assert(!fm.handleRebootCommand("reboot"));
        assert(reboots == 0);

        assert(fm.handleRebootCommand(" PRESS \n"));
        assert(reboots == 1 && fm._mqtt.offlinePublishes == 1);
    }

    // 8) WatchdogFeed : état armé/désarmé sûr avant et après App::initWatchdog().
    {
        assert(!WatchdogFeed::isArmed());
        WatchdogFeed::reset();
        WatchdogFeed::setArmed(true);
        assert(WatchdogFeed::isArmed());
        WatchdogFeed::reset();
        WatchdogFeed::setArmed(false);
        assert(!WatchdogFeed::isArmed());
    }

    puts("OK: ConnectivityWatchdog (15 min, anti-boucle, OTA, wraparound), WatchdogFeed radio et bouton MQTT reboot vérifiés");
}
'''

with tempfile.TemporaryDirectory(prefix="ofv-watchdog-reboot-") as directory:
    cpp = Path(directory) / "test.cpp"
    cpp.write_text(code, encoding="utf-8")
    binary = Path(directory) / "test"
    subprocess.run(
        ["c++", "-std=c++11", "-Wall", "-Wextra", "-fsanitize=address,undefined",
         f"-I{ROOT / 'src'}", str(cpp), "-o", str(binary)],
        check=True,
    )
    subprocess.run([str(binary)], check=True)
