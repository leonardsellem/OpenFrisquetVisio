"""Verify MQTT reconnect exponential backoff, Wi-Fi guard, socket timeout and millis() wrap."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
manager = (ROOT / "src/MQTT/MqttManager.h").read_text(encoding="utf-8")


def extract(text, signature):
    start = text.index(signature)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


loop_fn = extract(manager, "bool loop()")
min_m = re.search(r"static constexpr uint32_t kRetryMinMs = (\d+);", manager)
max_m = re.search(r"static constexpr uint32_t kRetryMaxMs = (\d+);", manager)
sock_m = re.search(r"static constexpr uint16_t kSocketTimeoutSec = (\d+);", manager)
assert min_m and max_m and sock_m, "constantes backoff/socket manquantes"
assert int(min_m.group(1)) == 5000
assert int(max_m.group(1)) == 60000
assert int(sock_m.group(1)) <= 5

code = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

struct String : std::string {
    using std::string::string;
    bool isEmpty() const { return empty(); }
};

static uint32_t fakeNow = 0;
static uint32_t millis() { return fakeNow; }

struct FakeWiFi {
    bool up = true;
    bool isConnected() const { return up; }
} WiFi;

struct FakeMqtt {
    bool online = false;
    int loops = 0;
    bool connected() const { return online; }
    bool loop() { ++loops; return online; }
};

struct Manager {
    struct Options { String host; } _opts;
    FakeMqtt _mqtt;
    bool brokerUp = false;
    std::vector<uint32_t> attemptTimes;

    static constexpr uint32_t kRetryMinMs = ''' + min_m.group(1) + r''';
    static constexpr uint32_t kRetryMaxMs = ''' + max_m.group(1) + r''';
    uint32_t _lastAttemptMs = 0;
    uint32_t _retryDelayMs = 0;
    bool _triedOnce = false;

    void reconnect() {
        attemptTimes.push_back(fakeNow);
        _mqtt.online = brokerUp;
    }

''' + loop_fn + r'''
};

int main() {
    // 1) Hôte vide ou Wi-Fi coupé : zéro tentative.
    {
        Manager m;
        for (fakeNow = 0; fakeNow < 120000; fakeNow += 100) m.loop();
        assert(m.attemptTimes.empty());

        m._opts.host = "192.0.2.10";
        WiFi.up = false;
        for (fakeNow = 0; fakeNow < 120000; fakeNow += 100) m.loop();
        assert(m.attemptTimes.empty());
        WiFi.up = true;
    }

    // 2) Backoff exponentiel 5 s -> 10 s -> 20 s -> 40 s -> 60 s (plafonné).
    {
        Manager m;
        m._opts.host = "192.0.2.10";
        for (fakeNow = 0; fakeNow <= 200000; fakeNow += 100) m.loop();
        // Tentatives attendues à : 0, 5000, 15000, 35000, 75000, 135000, 195000.
        std::vector<uint32_t> expected = {0, 5000, 15000, 35000, 75000, 135000, 195000};
        assert(m.attemptTimes == expected);

        // Retour du broker : réinitialise le backoff pour la prochaine coupure.
        m.brokerUp = true;
        fakeNow = 255000;
        m.loop();
        assert(m._mqtt.online);
        assert(!m._triedOnce && m._retryDelayMs == 0);
    }

    // 3) Débordement de millis() (49,7 jours) : intervalle 5 s respecté après 1er échec.
    {
        Manager m;
        m._opts.host = "192.0.2.10";
        fakeNow = UINT32_MAX - 1000;
        m.loop();
        assert(m.attemptTimes.size() == 1);
        fakeNow = 2000;  // +3001 ms < 5000 ms
        m.loop();
        assert(m.attemptTimes.size() == 1);
        fakeNow = 4000;  // +5001 ms >= 5000 ms
        m.loop();
        assert(m.attemptTimes.size() == 2);
    }

    puts("OK: backoff MQTT exponentiel 5s->60s, garde Wi-Fi/hôte, retour millis() vérifiés");
}
'''

with tempfile.TemporaryDirectory(prefix="ofv-mqtt-resilience-") as directory:
    cpp = Path(directory) / "test.cpp"
    cpp.write_text(code, encoding="utf-8")
    binary = Path(directory) / "test"
    subprocess.run(
        ["c++", "-std=c++11", "-Wall", "-Wextra", "-fsanitize=address,undefined",
         str(cpp), "-o", str(binary)],
        check=True,
    )
    subprocess.run([str(binary)], check=True)
