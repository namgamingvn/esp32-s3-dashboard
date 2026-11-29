import csv
import io
import math
import random
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import database as db

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        stale: List[WebSocket] = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                stale.append(connection)
        for conn in stale:
            self.disconnect(conn)


manager = ConnectionManager()


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    yield


app = FastAPI(
    title="ESP32-S3 Smart Environment Dashboard",
    description="Web Dashboard giám sát nhiệt độ, độ ẩm, dự báo AI 15 phút và điều khiển 3 LED FAN/AC/LAMP",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SensorPayload(BaseModel):
    device_id: str = Field(default="esp32-s3-01", max_length=64)
    temperature: float = Field(..., ge=-40.0, le=100.0, description="Nhiệt độ hiện tại (°C)")
    humidity: float = Field(..., ge=0.0, le=100.0, description="Độ ẩm hiện tại (%)")
    pred_temp_15m: float = Field(
        ..., ge=-40.0, le=100.0, description="Nhiệt độ dự báo sau 15 phút (°C)"
    )
    pred_humidity_15m: float = Field(
        ..., ge=0.0, le=100.0, description="Độ ẩm dự báo sau 15 phút (%)"
    )
    ai_label: Optional[str] = Field(default=None, max_length=120)
    fan_state: Optional[bool] = None
    ac_state: Optional[bool] = None
    lamp_state: Optional[bool] = None


class DeviceControlPayload(BaseModel):
    device: Literal["fan", "ac", "lamp"]
    state: bool
    source: str = Field(default="web", max_length=32)
    note: str = Field(default="", max_length=120)


class CsvImportPayload(BaseModel):
    csv_text: str = Field(..., min_length=1)
    device_id: str = Field(default="web-csv-import", max_length=64)


def derive_ai_label(pred_temp: float, pred_hum: float) -> str:
    if pred_temp >= 31.0:
        return "Dự báo nóng - Nên bật AC / FAN"
    if pred_temp >= 28.5:
        return "Nhiệt độ có xu hướng tăng - Nên bật FAN"
    if pred_hum >= 78.0:
        return "Độ ẩm dự báo cao - Cần thông gió"
    if pred_hum <= 40.0:
        return "Không khí dự báo khô"
    return "Môi trường dự báo ổn định"


@app.get("/", include_in_schema=False)
async def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/sensor-data")
async def ingest_sensor_data(payload: SensorPayload):
    """Nhận dữ liệu cảm biến và kết quả dự báo AI 15 phút từ ESP32-S3."""
    ai_label = (payload.ai_label or "").strip() or derive_ai_label(
        payload.pred_temp_15m, payload.pred_humidity_15m
    )

    reading = db.insert_sensor_reading(
        device_id=payload.device_id,
        temperature=payload.temperature,
        humidity=payload.humidity,
        pred_temp_15m=payload.pred_temp_15m,
        pred_humidity_15m=payload.pred_humidity_15m,
        ai_label=ai_label,
        fan_state=payload.fan_state,
        ac_state=payload.ac_state,
        lamp_state=payload.lamp_state,
    )
    devices = db.get_device_states()
    stats = db.get_summary_stats()

    await manager.broadcast(
        {
            "type": "sensor_update",
            "reading": reading,
            "devices": devices["states"],
            "stats": stats,
        }
    )

    return {
        "status": "ok",
        "reading": reading,
        "devices": devices["states"],
    }


@app.get("/api/latest")
async def get_latest():
    return {
        "reading": db.get_latest_reading(),
        "devices": db.get_device_states(),
        "stats": db.get_summary_stats(),
    }


@app.get("/api/history")
async def get_history(
    limit: int = Query(default=100, ge=1, le=1000),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
):
    readings = db.get_history_readings(limit=limit, date_from=date_from, date_to=date_to)
    return {"count": len(readings), "items": readings}


@app.get("/api/history/export")
async def export_history_csv(limit: int = Query(default=500, ge=1, le=1000)):
    readings = db.get_history_readings(limit=limit)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Thoi_gian",
            "Thiet_bi",
            "Nhiet_do_C",
            "Do_am_%",
            "Du_bao_Nhiet_do_15p_C",
            "Du_bao_Do_am_15p_%",
            "Danh_gia_AI",
            "LED_FAN",
            "LED_AC",
            "LED_LAMP",
        ]
    )
    for r in readings:
        writer.writerow(
            [
                r["id"],
                r["created_at"],
                r["device_id"],
                r["temperature"],
                r["humidity"],
                r["pred_temp_15m"],
                r["pred_humidity_15m"],
                r["ai_label"],
                "ON" if r["fan_state"] else "OFF",
                "ON" if r["ac_state"] else "OFF",
                "ON" if r["lamp_state"] else "OFF",
            ]
        )
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8-sig")]),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=lich_su_moi_truong.csv"
        },
    )


def _pick_float(row: Dict[str, str], keys: List[str]) -> Optional[float]:
    for k in keys:
        if k in row and row[k] is not None and str(row[k]).strip() != "":
            return float(str(row[k]).strip().replace(",", "."))
    return None


@app.post("/api/history/import")
async def import_history_csv(payload: CsvImportPayload):
    """Nạp nhiều dòng dữ liệu môi trường từ nội dung CSV (hỗ trợ cả cột tiếng Việt và tiếng Anh, không có CO2)."""
    text = payload.csv_text.lstrip("\ufeff").strip()
    if not text:
        raise HTTPException(status_code=400, detail="File CSV trống.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="Không đọc được tiêu đề cột của file CSV.")

    imported = 0
    last_reading = None
    errors: List[str] = []

    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw_row.items()}
        try:
            temp = _pick_float(row, ["temperature", "Nhiet_do_C", "nhiet_do", "temp"])
            hum = _pick_float(row, ["humidity", "Do_am_%", "do_am", "hum"])
            pred_temp = _pick_float(
                row, ["pred_temp_15m", "Du_bao_Nhiet_do_15p_C", "du_bao_nhiet_do", "pred_temp"]
            )
            pred_hum = _pick_float(
                row, ["pred_humidity_15m", "Du_bao_Do_am_15p_%", "du_bao_do_am", "pred_hum"]
            )
            if temp is None or hum is None:
                errors.append(f"Dòng {idx}: thiếu cột nhiệt độ hoặc độ ẩm.")
                continue
            if pred_temp is None:
                pred_temp = temp
            if pred_hum is None:
                pred_hum = hum

            dev_id = row.get("device_id") or row.get("Thiet_bi") or payload.device_id
            ai_label = row.get("ai_label") or row.get("Danh_gia_AI") or derive_ai_label(pred_temp, pred_hum)

            last_reading = db.insert_sensor_reading(
                device_id=dev_id,
                temperature=temp,
                humidity=hum,
                pred_temp_15m=pred_temp,
                pred_humidity_15m=pred_hum,
                ai_label=ai_label,
            )
            imported += 1
        except Exception as exc:
            errors.append(f"Dòng {idx}: {exc}")

    if imported == 0:
        raise HTTPException(
            status_code=400,
            detail="Không nạp được dòng nào. Cần có cột temperature, humidity, pred_temp_15m, pred_humidity_15m.",
        )

    devices = db.get_device_states()
    stats = db.get_summary_stats()
    if last_reading:
        await manager.broadcast(
            {
                "type": "sensor_update",
                "reading": last_reading,
                "devices": devices["states"],
                "stats": stats,
            }
        )

    return {
        "status": "ok",
        "imported": imported,
        "errors": errors[:10],
        "latest": last_reading,
    }


@app.get("/api/devices/state")
async def get_devices_state():
    """ESP32-S3 có thể gọi endpoint này để đồng bộ trạng thái 3 LED FAN, AC, LAMP."""
    data = db.get_device_states()
    return {
        "fan": data["states"]["fan"],
        "ac": data["states"]["ac"],
        "lamp": data["states"]["lamp"],
        "updated_at": data["updated_at"],
    }


@app.post("/api/devices/control")
async def control_device(payload: DeviceControlPayload):
    """Điều khiển bật/tắt 3 LED FAN, AC, LAMP từ Web Dashboard."""
    try:
        updated = db.set_device_state(
            device_name=payload.device,
            state=payload.state,
            source=payload.source,
            note=payload.note or f"Điều khiển {payload.device.upper()} -> {'BẬT' if payload.state else 'TẮT'}",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    logs = db.get_device_logs(limit=20)
    stats = db.get_summary_stats()
    await manager.broadcast(
        {
            "type": "device_update",
            "devices": updated["states"],
            "updated_at": updated["updated_at"],
            "latest_log": logs[0] if logs else None,
            "stats": stats,
        }
    )

    return {
        "status": "ok",
        "devices": updated["states"],
        "updated_at": updated["updated_at"],
    }


@app.get("/api/devices/logs")
async def get_devices_logs(
    limit: int = Query(default=100, ge=1, le=500),
    device: Optional[str] = Query(default=None),
):
    items = db.get_device_logs(limit=limit, device_name=device)
    return {"count": len(items), "items": items}


# Internal counter for smooth simulated readings
_sim_step = 0


@app.post("/api/simulate")
async def simulate_one_reading():
    """Tạo nhanh 1 mẫu dữ liệu giả lập từ ESP32-S3 (không có CO2) để kiểm thử Dashboard."""
    global _sim_step
    _sim_step += 1

    devices = db.get_device_states()["states"]
    cooling_effect = (-1.4 if devices["ac"] else 0.0) + (-0.5 if devices["fan"] else 0.0)
    base_temp = 27.5 + 2.2 * math.sin(_sim_step * 0.35) + cooling_effect + random.uniform(-0.25, 0.25)
    base_hum = 65.0 + 7.5 * math.cos(_sim_step * 0.25) + random.uniform(-1.0, 1.0)

    # AI 15-minute prediction trend
    trend_temp = 0.7 * math.cos(_sim_step * 0.35) + (cooling_effect * 0.35) + random.uniform(-0.2, 0.2)
    trend_hum = -1.8 * math.sin(_sim_step * 0.25) + random.uniform(-0.8, 0.8)

    pred_temp = max(16.0, min(45.0, base_temp + trend_temp))
    pred_hum = max(25.0, min(95.0, base_hum + trend_hum))

    payload = SensorPayload(
        device_id="esp32-s3-sim",
        temperature=round(base_temp, 2),
        humidity=round(base_hum, 2),
        pred_temp_15m=round(pred_temp, 2),
        pred_humidity_15m=round(pred_hum, 2),
        fan_state=devices["fan"],
        ac_state=devices["ac"],
        lamp_state=devices["lamp"],
    )
    return await ingest_sensor_data(payload)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # Send initial snapshot immediately upon connection
        await websocket.send_json(
            {
                "type": "snapshot",
                "reading": db.get_latest_reading(),
                "devices": db.get_device_states()["states"],
                "stats": db.get_summary_stats(),
            }
        )
        while True:
            # Keep connection alive; client may send ping messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
