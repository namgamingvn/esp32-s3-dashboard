/*
 * ESP32-S3 Client gửi dữ liệu Nhiệt độ, Độ ẩm và thông số suy luận AI (+15 phút)
 * lên Web Dashboard (FastAPI), đồng thời đồng bộ điều khiển 3 LED: FAN, AC, LAMP.
 *
 * Lưu ý kiến trúc:
 *  - AI chạy TRỰC TIẾP trên ESP32-S3 (TFLite Micro FP32 / INT8).
 *  - Web chỉ nhận, lưu, hiển thị và thống kê đánh giá; chỉ số chưa đo được gửi null (hiển thị N/A).
 *
 * Thư viện cần cài trong Arduino IDE:
 *  - ArduinoJson (v7+)
 *  - DHT sensor library / SHT31 / BME280 (tuỳ cảm biến thực tế)
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

// ====== CẤU HÌNH WIFI & SERVER ======
const char* WIFI_SSID  = "TEN_WIFI_CUA_BAN";
const char* WIFI_PASS  = "MAT_KHAU_WIFI";
const char* SERVER_URL = "https://esp32-s3-env-dashboard.onrender.com";
const char* DEVICE_ID  = "esp32-s3-01";

// ====== THÔNG TIN MÔ HÌNH AI TRÊN ESP32-S3 ======
const char* MODEL_TYPE    = "INT8";   // "FP32" hoặc "INT8"
const char* MODEL_VERSION = "v1.0";
const float MODEL_SIZE_KB = 42.5f;    // Cập nhật đúng kích thước model thực tế (KB)

// ====== CHÂN GPIO CHO 3 LED ======
const int PIN_LED_FAN  = 4;
const int PIN_LED_AC   = 5;
const int PIN_LED_LAMP = 6;

bool fanState  = false;
bool acState   = false;
bool lampState = false;

unsigned long lastSendMs = 0;
const unsigned long SEND_INTERVAL_MS = 5000;  // Gửi mỗi 5 giây

// TODO: Thay bằng hàm đọc cảm biến thực tế (DHT22 / SHT31 / BME280)
bool readSensors(float& temperature, float& humidity) {
  // Trả về false nếu cảm biến lỗi
  temperature = 28.4f;
  humidity = 66.5f;
  return true;
}

// TODO: Thay bằng hàm chạy TFLite Micro thực tế trên ESP32-S3
// aiStatus nhận 1 trong 4 giá trị: "initializing" | "ready_30m" | "success" | "error"
bool runEdgeAIOnESP32(
  float curTemp,
  float curHum,
  bool has30MinBuffer,
  float& predTemp15m,
  float& predHum15m,
  float& inferenceTimeMs,
  float& inferenceRamKb,
  String& aiStatus,
  String& errorMsg
) {
  if (!has30MinBuffer) {
    aiStatus = "initializing";
    return false;  // Chưa đủ 30 phút dữ liệu -> gửi null (Web hiển thị N/A)
  }

  unsigned long t0 = micros();
  // --- Gọi interpreter->Invoke() thực tế tại đây ---
  predTemp15m = curTemp;
  predHum15m  = curHum;
  // ------------------------------------------------
  unsigned long t1 = micros();

  inferenceTimeMs = (t1 - t0) / 1000.0f;
  inferenceRamKb  = 0.0f;  // Thay bằng interpreter->arena_used_bytes() / 1024.0f
  aiStatus = "success";
  errorMsg = "";
  return true;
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
  if (!readSensors(temp, hum)) {
    Serial.println("Loi doc cam bien!");
    return;
  }

  // Đặt true khi buffer trượt đã tích lũy đủ 30 phút dữ liệu thực tế
  bool has30MinBuffer = false;

  float predTemp15m = 0.0f, predHum15m = 0.0f;
  float inferenceTimeMs = 0.0f, inferenceRamKb = 0.0f;
  String aiStatus = "initializing";
  String errorMsg = "";

  bool hasPred = runEdgeAIOnESP32(
    temp, hum, has30MinBuffer,
    predTemp15m, predHum15m,
    inferenceTimeMs, inferenceRamKb,
    aiStatus, errorMsg
  );

  float freeRamKb = ESP.getFreeHeap() / 1024.0f;

  HTTPClient http;
  String endpoint = String(SERVER_URL) + "/api/sensor-data";
  http.begin(endpoint);
  http.addHeader("Content-Type", "application/json");

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["temperature"] = temp;
  doc["humidity"] = hum;
  doc["ai_status"] = aiStatus;
  doc["model_type"] = MODEL_TYPE;
  doc["model_version"] = MODEL_VERSION;
  doc["model_size_kb"] = MODEL_SIZE_KB;
  doc["free_ram_kb"] = freeRamKb;

  if (hasPred) {
    doc["pred_temp_15m"] = predTemp15m;
    doc["pred_humidity_15m"] = predHum15m;
    doc["inference_time_ms"] = inferenceTimeMs;
    if (inferenceRamKb > 0.0f) {
      doc["inference_ram_kb"] = inferenceRamKb;
    }
  } else {
    doc["pred_temp_15m"] = nullptr;
    doc["pred_humidity_15m"] = nullptr;
    doc["inference_time_ms"] = nullptr;
    doc["inference_ram_kb"] = nullptr;
    if (errorMsg.length() > 0) {
      doc["ai_error_message"] = errorMsg;
    }
  }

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
    Serial.printf("Gui OK | T=%.1f H=%.1f | Status=%s | FreeRAM=%.1fKB | FAN=%d AC=%d LAMP=%d\n",
                  temp, hum, aiStatus.c_str(), freeRamKb, fanState, acState, lampState);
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
