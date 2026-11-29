/*
 * ESP32-S3 Client gửi dữ liệu Nhiệt độ, Độ ẩm và kết quả Dự báo AI (+15 phút)
 * lên FastAPI Web Dashboard, đồng thời nhận lệnh điều khiển 3 LED: FAN, AC, LAMP.
 * (Không sử dụng cảm biến CO2)
 *
 * Thư viện cần cài trong Arduino IDE:
 *  - ArduinoJson (v7+)
 *  - DHT sensor library (hoặc thay bằng SHT31 / BME280 tuỳ phần cứng)
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

// ====== CẤU HÌNH WIFI & SERVER ======
const char* WIFI_SSID = "TEN_WIFI_CUA_BAN";
const char* WIFI_PASS = "MAT_KHAU_WIFI";
const char* SERVER_URL = "http://192.168.1.100:8000";  // Đổi thành IP máy chạy FastAPI
const char* DEVICE_ID = "esp32-s3-01";

// ====== CHÂN GPIO CHO 3 LED ======
const int PIN_LED_FAN  = 4;
const int PIN_LED_AC   = 5;
const int PIN_LED_LAMP = 6;

bool fanState  = false;
bool acState   = false;
bool lampState = false;

unsigned long lastSendMs = 0;
const unsigned long SEND_INTERVAL_MS = 3000;  // Gửi mỗi 3 giây

// Hàm đọc cảm biến mẫu (thay bằng DHT22/SHT31 thực tế)
void readSensors(float& temperature, float& humidity) {
  temperature = 28.4f;
  humidity = 66.5f;
}

// Hàm chạy mô hình AI trên ESP32-S3 (TFLite Micro / Edge Impulse / Linear Regression)
// Trả về nhiệt độ và độ ẩm dự báo sau 15 phút
void runAIPrediction15m(float curTemp, float curHum, float& predTemp15m, float& predHum15m) {
  // Thay phần này bằng inference model AI thực tế trên ESP32-S3 của bạn
  predTemp15m = curTemp + 0.65f;
  predHum15m  = curHum - 1.20f;
}

void applyLedStates() {
  digitalWrite(PIN_LED_FAN,  fanState  ? HIGH : LOW);
  digitalWrite(PIN_LED_AC,   acState   ? HIGH : LOW);
  digitalWrite(PIN_LED_LAMP, lampState ? HIGH : LOW);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED_FAN, OUTPUT);
  pinMode(PIN_LED_AC, OUTPUT);
  pinMode(PIN_LED_LAMP, OUTPUT);
  applyLedStates();

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Dang ket noi WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nDa ket noi WiFi! IP: " + WiFi.localIP().toString());
}

void sendSensorAndSyncLeds() {
  if (WiFi.status() != WL_CONNECTED) return;

  float temp = 0.0f, hum = 0.0f;
  float predTemp15m = 0.0f, predHum15m = 0.0f;

  readSensors(temp, hum);
  runAIPrediction15m(temp, hum, predTemp15m, predHum15m);

  HTTPClient http;
  String endpoint = String(SERVER_URL) + "/api/sensor-data";
  http.begin(endpoint);
  http.addHeader("Content-Type", "application/json");

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["temperature"] = temp;
  doc["humidity"] = hum;
  doc["pred_temp_15m"] = predTemp15m;
  doc["pred_humidity_15m"] = predHum15m;

  String body;
  serializeJson(doc, body);

  int httpCode = http.POST(body);
  if (httpCode == 200) {
    String resp = http.getString();
    JsonDocument respDoc;
    if (deserializeJson(respDoc, resp) == DeserializationError::Ok) {
      JsonObject devices = respDoc["devices"];
      if (!devices.isNull()) {
        fanState  = devices["fan"]  | false;
        acState   = devices["ac"]   | false;
        lampState = devices["lamp"] | false;
        applyLedStates();
      }
    }
    Serial.printf("Gui OK | T=%.1f H=%.1f | Pred15m: T=%.1f H=%.1f | FAN=%d AC=%d LAMP=%d\n",
                  temp, hum, predTemp15m, predHum15m, fanState, acState, lampState);
  } else {
    Serial.printf("Loi HTTP POST: %d\n", httpCode);
  }
  http.end();
}

void loop() {
  unsigned long now = millis();
  if (now - lastSendMs >= SEND_INTERVAL_MS) {
    lastSendMs = now;
    sendSensorAndSyncLeds();
  }
}
