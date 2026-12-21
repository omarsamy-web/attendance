/*
 * nfc_attendance.ino
 * =========================================================
 * NFC University Attendance System — ESP32 + PN532 (I2C)
 * =========================================================
 *
 * Hardware connections (I2C):
 *   PN532  -->  ESP32
 *   VCC    -->  3.3V
 *   GND    -->  GND
 *   SDA    -->  GPIO 21
 *   SCL    -->  GPIO 22
 *
 *   (Set PN532 DIP switches: SCL=OFF, SDA=OFF  → I2C mode)
 *
 * Required libraries (install via Arduino Library Manager):
 *   - Adafruit PN532  by Adafruit
 *   - ArduinoJson     by Benoit Blanchon
 *
 * Configure the USER SETTINGS section below before flashing.
 * =========================================================
 */

#include <Wire.h>
#include <Adafruit_PN532.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

// =========================================================
// USER SETTINGS — edit these before flashing
// =========================================================

const char* WIFI_SSID     = "WEEBFCC8";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Flask server IP and port (find with  ipconfig  on Windows)
const char* SERVER_URL    = "http://192.168.1.6:5000/api/attendance";

// Must match API_KEY in config.py / .env
const char* API_KEY       = "nfc-api-key-change-me";

// Subject being tracked for this reader session
const char* SUBJECT       = "Embedded Systems";

// =========================================================
// PIN DEFINITIONS
// =========================================================

#define PN532_SDA  21
#define PN532_SCL  22
#define LED_PIN    2   // Built-in LED (GPIO 2 on most ESP32 boards)

// =========================================================
// OBJECTS & GLOBALS
// =========================================================

Adafruit_PN532 nfc(PN532_SDA, PN532_SCL);

// Local duplicate-scan guard — track last scanned UID
String lastUID        = "";
unsigned long lastScanTime = 0;
const unsigned long LOCAL_GUARD_MS = 10000; // 10 seconds

// =========================================================
// Helper: blink LED
// =========================================================

void blinkLED(int times, int onMs = 200, int offMs = 100) {
  for (int i = 0; i < times; i++) {
    digitalWrite(LED_PIN, HIGH);
    delay(onMs);
    digitalWrite(LED_PIN, LOW);
    if (i < times - 1) delay(offMs);
  }
}

// =========================================================
// Helper: convert UID bytes to hex string
// =========================================================

String bytesToHex(uint8_t* buf, uint8_t len) {
  String result = "";
  for (uint8_t i = 0; i < len; i++) {
    if (buf[i] < 0x10) result += "0";
    result += String(buf[i], HEX);
  }
  result.toUpperCase();
  return result;
}

// =========================================================
// WiFi connection
// =========================================================

void connectWiFi() {
  Serial.printf("\n[WiFi] Connecting to '%s'", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 20) {
    delay(500);
    Serial.print(".");
    blinkLED(1, 100, 0);
    attempts++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[WiFi] Connected! IP: %s\n", WiFi.localIP().toString().c_str());
    blinkLED(3, 100, 100); // 3 quick blinks = connected
  } else {
    Serial.println("\n[WiFi] ❌ Failed to connect! Check SSID/password.");
    // Keep trying in loop()
  }
}

// =========================================================
// Send attendance POST request
// =========================================================

void sendAttendance(const String& uid) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[HTTP] Not connected to WiFi — reconnecting...");
    connectWiFi();
    return;
  }

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);
  http.setTimeout(8000); // 8 second timeout

  // Build JSON body
  StaticJsonDocument<128> doc;
  doc["uid"]     = uid;
  doc["subject"] = SUBJECT;

  String body;
  serializeJson(doc, body);

  Serial.printf("[HTTP] POST → %s\n[HTTP] Body: %s\n", SERVER_URL, body.c_str());

  int httpCode = http.POST(body);
  String response = http.getString();
  http.end();

  Serial.printf("[HTTP] Status: %d\n[HTTP] Response: %s\n", httpCode, response.c_str());

  // Parse JSON response
  StaticJsonDocument<256> resp;
  DeserializationError err = deserializeJson(resp, response);

  if (err) {
    Serial.println("[JSON] Failed to parse response");
    blinkLED(5, 50, 50); // rapid blinks = parse error
    return;
  }

  const char* status  = resp["status"] | "unknown";
  const char* message = resp["message"] | "";

  if (httpCode == 201 && String(status) == "success") {
    // ── Success ─────────────────────────────────────────
    const char* studentName = resp["student"] | "Unknown";
    Serial.printf("\n✅  ATTENDANCE RECORDED\n    Student : %s\n    Subject : %s\n    UID     : %s\n",
                  studentName, SUBJECT, uid.c_str());
    blinkLED(2, 300, 150); // 2 slow blinks = success

  } else if (httpCode == 409) {
    // ── Duplicate (server-side) ──────────────────────────
    Serial.printf("\n⚠️   DUPLICATE SCAN (server)\n    %s\n", message);
    blinkLED(1, 800, 0); // long blink = duplicate

  } else if (httpCode == 404) {
    // ── UID not registered ───────────────────────────────
    Serial.printf("\n❌  UID NOT REGISTERED\n    %s\n", message);
    blinkLED(4, 100, 80); // 4 fast blinks = unregistered

  } else {
    // ── Other errors ─────────────────────────────────────
    Serial.printf("\n❌  ERROR (HTTP %d)\n    %s\n", httpCode, message);
    blinkLED(3, 200, 100);
  }
}

// =========================================================
// setup()
// =========================================================

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n========================================");
  Serial.println("  NFC University Attendance System");
  Serial.println("  ESP32 + PN532 (I2C)");
  Serial.println("========================================");

  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  // ── Initialise PN532 ────────────────────────────────────
  Wire.begin(PN532_SDA, PN532_SCL);
  nfc.begin();

  uint32_t versiondata = nfc.getFirmwareVersion();
  if (!versiondata) {
    Serial.println("[PN532] ❌ Chip not found! Check wiring.");
    while (1) {
      blinkLED(1, 100, 100); // SOS blink
    }
  }

  Serial.printf("[PN532] Found chip PN5%02X, Firmware v%d.%d\n",
    (versiondata >> 24) & 0xFF,
    (versiondata >> 16) & 0xFF,
    (versiondata >> 8)  & 0xFF);

  nfc.SAMConfig(); // configure to read ISO14443A cards (Mifare, NTAG, etc.)
  Serial.println("[PN532] ✅ Ready — waiting for NFC card...\n");

  // ── Connect to WiFi ─────────────────────────────────────
  connectWiFi();
}

// =========================================================
// loop()
// =========================================================

void loop() {
  uint8_t uid[7];
  uint8_t uidLength;

  // Wait up to 1000 ms for a card (non-blocking style)
  bool found = nfc.readPassiveTargetID(PN532_MIFARE_ISO14443A, uid, &uidLength, 1000);

  if (!found) {
    // No card detected — just loop
    return;
  }

  String hexUID = bytesToHex(uid, uidLength);
  unsigned long now = millis();

  Serial.printf("\n[NFC] Card detected! UID: %s (%d bytes)\n", hexUID.c_str(), uidLength);

  // ── Local duplicate guard (10 seconds) ──────────────────
  if (hexUID == lastUID && (now - lastScanTime) < LOCAL_GUARD_MS) {
    unsigned long remaining = (LOCAL_GUARD_MS - (now - lastScanTime)) / 1000;
    Serial.printf("[Guard] Duplicate scan (local) — wait %lu more second(s).\n", remaining);
    delay(1000);
    return;
  }

  // Update local guard state
  lastUID      = hexUID;
  lastScanTime = now;

  // ── Send to server ───────────────────────────────────────
  sendAttendance(hexUID);

  // Brief pause before reading again
  delay(500);
}
