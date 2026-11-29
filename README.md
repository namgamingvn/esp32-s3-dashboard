# ESP32-S3 Smart Environment Web Dashboard (FastAPI + SQLite)

Web Dashboard giám sát môi trường và điều khiển thiết bị cho **ESP32-S3** (đã loại bỏ hoàn toàn chỉ số nồng độ CO2).

## 5 Chức năng chính
1. **Hiển thị dữ liệu cảm biến theo thời gian gần thực**: Nhiệt độ (°C) và Độ ẩm (%) cập nhật tức thời qua WebSocket.
2. **Lưu dữ liệu môi trường vào cơ sở dữ liệu**: Lưu tự động vào SQLite (`data/environment.db`), hỗ trợ thống kê TB/Min/Max và xuất file CSV.
3. **Hiển thị kết quả dự báo AI từ ESP32-S3**: Hiển thị **Nhiệt độ dự báo sau 15 phút (°C)**, **Độ ẩm dự báo sau 15 phút (%)**, độ chênh lệch so với hiện tại, biểu đồ so sánh và đánh giá AI.
4. **Hiển thị và điều khiển 3 LED FAN, AC, LAMP**: Bật/tắt trực tiếp trên Web Dashboard và đồng bộ trạng thái về ESP32-S3.
5. **Xem lại lịch sử đo và trạng thái thiết bị**: Xem bảng lịch sử cảm biến + dự báo AI và bảng lịch sử bật/tắt 3 LED (lọc theo thiết bị, số lượng bản ghi).

## Cách chạy nhanh
```powershell
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```
Sau đó mở trình duyệt tại: `http://127.0.0.1:8000`

## API dành cho ESP32-S3
- `POST /api/sensor-data`: ESP32-S3 gửi JSON:
  ```json
  {
    "device_id": "esp32-s3-01",
    "temperature": 28.5,
    "humidity": 65.2,
    "pred_temp_15m": 29.1,
    "pred_humidity_15m": 63.8
  }
  ```
  Server lưu vào SQLite và trả về ngay trạng thái 3 LED `{"devices": {"fan": false, "ac": true, "lamp": false}}` để ESP32-S3 điều khiển GPIO.
- `GET /api/devices/state`: Đọc trạng thái hiện tại của 3 LED `fan`, `ac`, `lamp`.
- `POST /api/devices/control`: Điều khiển bật/tắt 1 LED (`{"device": "fan", "state": true}`).
- `GET /api/history`: Xem lịch sử đo môi trường & dự báo AI.
- `GET /api/devices/logs`: Xem lịch sử trạng thái 3 LED.
- `GET /api/history/export`: Tải file CSV lịch sử đo.
