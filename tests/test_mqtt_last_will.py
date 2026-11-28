"""Verify MQTT LWT ('offline' retained) and device availability propagation in discovery."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
manager_src = (ROOT / "src/MQTT/MqttManager.h").read_text(encoding="utf-8")
device_src = (ROOT / "src/MQTT/MqttDevice.h").read_text(encoding="utf-8")


def extract(text, signature):
    start = text.index(signature)
    end = text.index("{", start) + 1
    depth = 1
    in_char = False
    in_str = False
    while depth:
        ch = text[end]
        if not in_char and not in_str and ch == "/" and end + 1 < len(text) and text[end + 1] == "/":
            nl = text.find("\n", end)
            end = len(text) if nl < 0 else nl + 1
            continue
        if ch == "\\" and (in_char or in_str):
            end += 2
            continue
        if ch == "'" and not in_str:
            in_char = not in_char
        elif ch == '"' and not in_char:
            in_str = not in_str
        elif not in_char and not in_str:
            depth += (ch == "{") - (ch == "}")
        end += 1
    return text[start:end]


reconnect_fn = extract(manager_src, "void reconnect()")
build_discovery = extract(device_src, "inline void MqttEntity::buildDiscoveryJson(")

code = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <functional>
#include <map>
#include <string>
#include <vector>

struct String : std::string {
    using std::string::string;
    String(const std::string& s) : std::string(s) {}
    bool isEmpty() const { return empty(); }
    float toFloat() const { return std::stof(*this); }
};

struct MqttTopic {
    String full;
    uint8_t qos = 0;
    bool retain = false;
    MqttTopic() = default;
    MqttTopic(const String& f, uint8_t q = 0, bool r = false) : full(f), qos(q), retain(r) {}
};

struct JsonObject;
struct JsonArray;
struct JsonVariant {
    std::string raw;
};
struct JsonDocument {
    std::map<std::string, std::string> fields;
    std::vector<std::map<std::string, std::string>> availability;
    bool hasDevice = false;

    struct Proxy {
        JsonDocument* doc;
        std::string key;
        Proxy& operator=(const std::string& v) { doc->fields[key] = v; return *this; }
        Proxy& operator=(const char* v) { doc->fields[key] = v; return *this; }
        Proxy& operator=(bool v) { doc->fields[key] = v ? "true" : "false"; return *this; }
        Proxy& operator=(float v) { doc->fields[key] = std::to_string(v); return *this; }
        Proxy& operator=(const JsonVariant& v) { doc->fields[key] = v.raw; return *this; }
        template <typename T> T to();
    };
    Proxy operator[](const char* k) { return Proxy{this, k}; }
    Proxy operator[](const std::string& k) { return Proxy{this, k}; }
    template <typename T> T as() const { return JsonVariant{""}; }
};

struct JsonObject {
    std::map<std::string, std::string>* target;
    JsonDocument* doc;
    JsonObject(std::map<std::string, std::string>* t = nullptr, JsonDocument* d = nullptr)
        : target(t), doc(d) {}
    struct Proxy {
        std::map<std::string, std::string>* target;
        std::string key;
        Proxy& operator=(const std::string& v) { if (target) (*target)[key] = v; return *this; }
        Proxy& operator=(const char* v) { if (target) (*target)[key] = v; return *this; }
    };
    Proxy operator[](const char* k) { return Proxy{target, k}; }
};

struct JsonArray {
    JsonDocument* doc;
    template <typename T> T add() {
        doc->availability.emplace_back();
        return JsonObject{&doc->availability.back(), doc};
    }
};

template <> JsonArray JsonDocument::Proxy::to<JsonArray>() { return JsonArray{doc}; }
template <> JsonObject JsonDocument::Proxy::to<JsonObject>() {
    if (key == "device") doc->hasDevice = true;
    return JsonObject{nullptr, doc};
}

enum DeserializationError { Ok = 0, InvalidInput = 1 };
static DeserializationError deserializeJson(JsonDocument&, const String&) { return InvalidInput; }

struct MqttDevice;
struct MqttEntity {
    String id, name, component, domain = "homeassistant";
    MqttTopic stateTopic, commandTopic, attributesTopic, availabilityTopic;
    String payloadAvailable = "online", payloadNotAvailable = "offline";
    std::map<String, String> extraFields;
    const MqttDevice* device = nullptr;
    static bool isNumber(const String&) { return false; }
    void buildDiscoveryJson(JsonDocument& doc) const;
};

struct MqttDevice {
    String deviceId = "openFrisquetVisio";
    MqttTopic availabilityTopic{"frisquet/openFrisquetVisio/availability", 1, true};
    String payloadAvailable = "online", payloadNotAvailable = "offline";
    std::map<String, MqttEntity*> entities;
    void buildDeviceBlock(JsonObject) const {}
};

''' + build_discovery + r'''

struct FakeClient {
    int stops = 0;
    void stop() { ++stops; }
};

struct FakePubSub {
    bool online = false;
    std::string willTopic, willMessage;
    uint8_t willQos = 0;
    bool willRetain = false;
    bool cleanSession = false;
    std::vector<std::string> subscribed;

    bool connected() const { return online; }
    bool connect(const char*, const char*, const char*,
                 const char* wt, uint8_t wq, bool wr, const char* wm, bool cs) {
        willTopic = wt ? wt : "";
        willQos = wq;
        willRetain = wr;
        willMessage = wm ? wm : "";
        cleanSession = cs;
        online = true;
        return true;
    }
    bool subscribe(const char* topic) { subscribed.push_back(topic); return true; }
};

struct MqttManagerHarness {
    struct Options {
        String clientId = "OpenFrisquetVisio";
        String username;
        String password;
        bool cleanSession = true;
    } _opts;
    FakeClient _client;
    FakePubSub _mqtt;
    std::map<String, MqttDevice*> _devices;
    std::vector<String> _removedDiscoveryTopics;
    std::map<String, std::function<void(const String&)>> _commandHandlers;
    int births = 0, discoveries = 0;

    bool publishAvailability(const MqttDevice&, bool online) {
        if (online) ++births;
        return true;
    }
    bool publishEntityDiscovery(const MqttEntity&) { ++discoveries; return true; }
    bool publishRaw(const String&, const String&, uint8_t = 0, bool = true) { return true; }

''' + reconnect_fn + r'''
};

int main() {
    // 1) reconnect() ferme d'abord la socket TCP, enregistre le LWT retained 'offline'
    //    et republie le birth 'online' + discovery + abonnements.
    MqttManagerHarness mgr;
    MqttDevice dev;
    MqttEntity ent;
    ent.id = "tempCDC";
    ent.name = "Température CDC";
    ent.component = "sensor";
    ent.stateTopic = MqttTopic("frisquet/openFrisquetVisio/tempCDC", 0, true);
    ent.device = &dev;
    dev.entities[ent.id] = &ent;
    mgr._devices[dev.deviceId] = &dev;
    mgr._commandHandlers["frisquet/openFrisquetVisio/reboot/set"] = [](const String&) {};

    mgr.reconnect();
    assert(mgr._client.stops == 1);
    assert(mgr._mqtt.willTopic == "frisquet/openFrisquetVisio/availability");
    assert(mgr._mqtt.willQos == 1);
    assert(mgr._mqtt.willRetain == true);
    assert(mgr._mqtt.willMessage == "offline");
    assert(mgr.births == 1 && mgr.discoveries == 1);
    assert(mgr._mqtt.subscribed.size() == 1);

    // 2) Entité sans availability propre -> hérite de la disponibilité appareil.
    JsonDocument doc1;
    ent.buildDiscoveryJson(doc1);
    assert(doc1.availability.size() == 1);
    assert(doc1.availability[0]["topic"] == "frisquet/openFrisquetVisio/availability");
    assert(doc1.availability[0]["payload_available"] == "online");
    assert(doc1.availability[0]["payload_not_available"] == "offline");
    assert(doc1.fields.count("availability_mode") == 0);

    // 3) Entité avec availability propre distincte -> les deux avec availability_mode=all.
    ent.availabilityTopic = MqttTopic("frisquet/openFrisquetVisio/zone1/availability", 1, true);
    JsonDocument doc2;
    ent.buildDiscoveryJson(doc2);
    assert(doc2.availability.size() == 2);
    assert(doc2.fields["availability_mode"] == "all");

    puts("OK: LWT offline retenu, socket nettoyée avant connect, disponibilité propagée sur toutes les entités");
}
'''

with tempfile.TemporaryDirectory(prefix="ofv-mqtt-lwt-") as directory:
    cpp = Path(directory) / "test.cpp"
    cpp.write_text(code, encoding="utf-8")
    binary = Path(directory) / "test"
    subprocess.run(
        ["c++", "-std=c++11", "-Wall", "-Wextra", "-fsanitize=address,undefined",
         str(cpp), "-o", str(binary)],
        check=True,
    )
    subprocess.run([str(binary)], check=True)
