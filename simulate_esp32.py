"""Script giả lập ESP32-S3 gửi dữ liệu nhiệt độ, độ ẩm và dự báo AI sau 15 phút
lên FastAPI Dashboard mỗi 3 giây (không có CO2)."""

import math
import random
import time
import requests

SERVER_URL = "http://127.0.0.1:8000"


def main():
    step = 0
    print(f"Đang giả lập ESP32-S3 gửi dữ liệu tới {SERVER_URL} (Ctrl+C để dừng)...")
    while True:
        step += 1
        temp = round(27.8 + 2.0 * math.sin(step * 0.3) + random.uniform(-0.2, 0.2), 2)
        hum = round(64.0 + 6.5 * math.cos(step * 0.25) + random.uniform(-0.8, 0.8), 2)
        pred_temp = round(temp + 0.6 * math.cos(step * 0.3) + random.uniform(-0.15, 0.15), 2)
        pred_hum = round(hum - 1.5 * math.sin(step * 0.25) + random.uniform(-0.5, 0.5), 2)

        payload = {
            "device_id": "esp32-s3-py-sim",
            "temperature": temp,
            "humidity": hum,
            "pred_temp_15m": pred_temp,
            "pred_humidity_15m": pred_hum,
        }
        try:
            res = requests.post(f"{SERVER_URL}/api/sensor-data", json=payload, timeout=5)
            data = res.json()
            leds = data.get("devices", {})
            print(
                f"[#{step}] T={temp}°C H={hum}% | AI+15p: T={pred_temp}°C H={pred_hum}% "
                f"| LED -> FAN:{leds.get('fan')} AC:{leds.get('ac')} LAMP:{leds.get('lamp')}"
            )
        except Exception as exc:
            print(f"Lỗi gửi dữ liệu: {exc}")

        time.sleep(3)


if __name__ == "__main__":
    main()
