import csv
import io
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
    description=(
        "Web Dashboard nhận, lưu, hiển thị dữ liệu cảm biến gần thực, kết quả dự báo AI "
        "chạy trên ESP32-S3, điều khiển 3 LED FAN/AC/LAMP và thống kê đánh giá FP32 vs INT8."
    ),
    version="2.0.0",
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
    pred_temp_15m: Optional[float] = Field(
        default=None, ge=-40.0, le=100.0, description="Nhiệt độ dự báo sau 15 phút từ ESP32-S3 (°C)"
    )
    pred_humidity_15m: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="Độ ẩm dự báo sau 15 phút từ ESP32-S3 (%)"
    )
    ai_label: Optional[str] = Field(default=None, max_length=120)
    ai_status: Optional[Literal["initializing", "ready_30m", "success", "error"]] = Field(
        default=None,
        description="Trạng thái AI trên ESP32-S3: initializing | ready_30m | success | error",
    )
    ai_error_message: Optional[str] = Field(default=None, max_length=200)
    inference_time_ms: Optional[float] = Field(
        default=None, ge=0.0, le=60000.0, description="Thời gian suy luận AI trên ESP32-S3 (ms)"
    )
    model_type: Optional[Literal["FP32", "INT8"]] = Field(
        default=None, description="Loại mô hình đang chạy trên ESP32-S3: FP32 hoặc INT8"
    )
    model_version: Optional[str] = Field(default=None, max_length=64)
    model_size_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    free_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    inference_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    fan_state: Optional[bool] = None
    ac_state: Optional[bool] = None
    lamp_state: Optional[bool] = None
    created_at: Optional[str] = Field(default=None, max_length=64)


class ModelEvaluationPayload(BaseModel):
    model_type: Literal["FP32", "INT8"]
    model_version: Optional[str] = Field(default=None, max_length=64)
    model_size_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    mae_temp: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    rmse_temp: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    mae_humidity: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    rmse_humidity: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    avg_inference_ms: Optional[float] = Field(default=None, ge=0.0, le=60000.0)
    inference_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    free_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    sample_count: Optional[int] = Field(default=None, ge=0, le=10000000)
    note: str = Field(default="", max_length=240)


class DeviceControlPayload(BaseModel):
    device: Literal["fan", "ac", "lamp"]
    state: bool
    source: str = Field(default="web", max_length=32)
    note: str = Field(default="", max_length=120)


class CsvImportPayload(BaseModel):
    csv_text: str = Field(..., min_length=1)
    device_id: str = Field(default="esp32-s3-csv", max_length=64)


def derive_ai_label(
    pred_temp: Optional[float],
    pred_hum: Optional[float],
    ai_status: Optional[str],
) -> Optional[str]:
    if ai_status == "error":
        return "Lỗi suy luận AI trên ESP32-S3"
    if ai_status == "initializing":
        return "AI đang khởi tạo (chưa đủ 30 phút dữ liệu)"
    if pred_temp is None and pred_hum is None:
        return None
    if pred_temp is not None and pred_temp >= 31.0:
        return "Dự báo nóng - Nên bật AC / FAN"
    if pred_temp is not None and pred_temp >= 28.5:
        return "Nhiệt độ có xu hướng tăng - Nên bật FAN"
    if pred_hum is not None and pred_hum >= 78.0:
        return "Độ ẩm dự báo cao - Cần thông gió"
    if pred_hum is not None and pred_hum <= 40.0:
        return "Không khí dự báo khô"
    return "Môi trường dự báo ổn định"


@app.get("/", include_in_schema=False)
async def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/sensor-data")
async def ingest_sensor_data(payload: SensorPayload):
    """
    Nhận dữ liệu cảm biến và kết quả suy luận AI (+15 phút) từ ESP32-S3.
    Web KHÔNG thực hiện suy luận AI thay ESP32-S3; các trường chưa đo được lưu None (hiển thị N/A).
    """
    ai_status = payload.ai_status
    if ai_status is None and (payload.pred_temp_15m is not None or payload.pred_humidity_15m is not None):
        ai_status = "success"

    ai_label = (payload.ai_label or "").strip() or derive_ai_label(
        payload.pred_temp_15m, payload.pred_humidity_15m, ai_status
    )

    reading = db.insert_sensor_reading(
        device_id=payload.device_id,
        temperature=payload.temperature,
        humidity=payload.humidity,
        pred_temp_15m=payload.pred_temp_15m,
        pred_humidity_15m=payload.pred_humidity_15m,
        ai_label=ai_label,
        ai_status=ai_status,
        ai_error_message=payload.ai_error_message,
        inference_time_ms=payload.inference_time_ms,
        model_type=payload.model_type,
        model_version=payload.model_version,
        model_size_kb=payload.model_size_kb,
        free_ram_kb=payload.free_ram_kb,
        inference_ram_kb=payload.inference_ram_kb,
        fan_state=payload.fan_state,
        ac_state=payload.ac_state,
        lamp_state=payload.lamp_state,
        is_simulated=False,
        created_at=payload.created_at,
    )
    devices = db.get_device_states()
    stats = db.get_summary_stats()
    analytics = db.get_ai_analytics()

    await manager.broadcast(
        {
            "type": "sensor_update",
            "reading": reading,
            "devices": devices["states"],
            "stats": stats,
            "analytics": analytics,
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
        "analytics": db.get_ai_analytics(),
    }


@app.get("/api/ai/analytics")
async def get_ai_analytics():
    """Trả về chỉ số đánh giá MAE/RMSE, cặp dự báo vs thực tế +15p và so sánh FP32 vs INT8."""
    return db.get_ai_analytics()


@app.post("/api/ai/evaluation")
async def submit_model_evaluation(payload: ModelEvaluationPayload):
    """Lưu kết quả đánh giá thực nghiệm mô hình FP32 hoặc INT8 (MAE, RMSE, RAM, ms, kích thước)."""
    try:
        record = db.insert_model_evaluation(
            model_type=payload.model_type,
            model_version=payload.model_version,
            model_size_kb=payload.model_size_kb,
            mae_temp=payload.mae_temp,
            rmse_temp=payload.rmse_temp,
            mae_humidity=payload.mae_humidity,
            rmse_humidity=payload.rmse_humidity,
            avg_inference_ms=payload.avg_inference_ms,
            inference_ram_kb=payload.inference_ram_kb,
            free_ram_kb=payload.free_ram_kb,
            sample_count=payload.sample_count,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    analytics = db.get_ai_analytics()
    await manager.broadcast(
        {
            "type": "analytics_update",
            "analytics": analytics,
        }
    )
    return {
        "status": "ok",
        "evaluation": record,
        "analytics": analytics,
    }


@app.get("/api/history")
async def get_history(
    limit: int = Query(default=100, ge=1, le=1000),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
):
    readings = db.get_history_readings(limit=limit, date_from=date_from, date_to=date_to)
    return {"count": len(readings), "items": readings}


def _csv_val(value: Any) -> Any:
    return "N/A" if value is None else value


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
            "Trang_thai_AI",
            "Thoi_gian_suy_luan_ms",
            "Mo_hinh",
            "Phien_ban_mo_hinh",
            "Dung_luong_KB",
            "RAM_trong_KB",
            "RAM_suy_luan_KB",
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
                _csv_val(r["pred_temp_15m"]),
                _csv_val(r["pred_humidity_15m"]),
                _csv_val(r["ai_status"]),
                _csv_val(r["inference_time_ms"]),
                _csv_val(r["model_type"]),
                _csv_val(r["model_version"]),
                _csv_val(r["model_size_kb"]),
                _csv_val(r["free_ram_kb"]),
                _csv_val(r["inference_ram_kb"]),
                _csv_val(r["ai_label"]),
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
        if k in row and row[k] is not None:
            raw = str(row[k]).strip()
            if raw != "" and raw.upper() != "N/A":
                return float(raw.replace(",", "."))
    return None


def _pick_str(row: Dict[str, str], keys: List[str]) -> Optional[str]:
    for k in keys:
        if k in row and row[k] is not None:
            raw = str(row[k]).strip()
            if raw != "" and raw.upper() != "N/A":
                return raw
    return None


@app.post("/api/history/import")
async def import_history_csv(payload: CsvImportPayload):
    """Nạp dữ liệu thực nghiệm từ file CSV (hỗ trợ cả cột cảm biến và thông số AI ESP32-S3)."""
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
            if temp is None or hum is None:
                errors.append(f"Dòng {idx}: thiếu cột nhiệt độ hoặc độ ẩm.")
                continue

            pred_temp = _pick_float(
                row, ["pred_temp_15m", "Du_bao_Nhiet_do_15p_C", "du_bao_nhiet_do", "pred_temp"]
            )
            pred_hum = _pick_float(
                row, ["pred_humidity_15m", "Du_bao_Do_am_15p_%", "du_bao_do_am", "pred_hum"]
            )
            ai_status = _pick_str(row, ["ai_status", "Trang_thai_AI"])
            if ai_status is None and (pred_temp is not None or pred_hum is not None):
                ai_status = "success"

            inf_ms = _pick_float(row, ["inference_time_ms", "Thoi_gian_suy_luan_ms"])
            model_type = _pick_str(row, ["model_type", "Mo_hinh"])
            model_version = _pick_str(row, ["model_version", "Phien_ban_mo_hinh"])
            model_size_kb = _pick_float(row, ["model_size_kb", "Dung_luong_KB"])
            free_ram_kb = _pick_float(row, ["free_ram_kb", "RAM_trong_KB"])
            inf_ram_kb = _pick_float(row, ["inference_ram_kb", "RAM_suy_luan_KB"])
            created_at = _pick_str(row, ["created_at", "Thoi_gian"])
            dev_id = _pick_str(row, ["device_id", "Thiet_bi"]) or payload.device_id
            ai_label = _pick_str(row, ["ai_label", "Danh_gia_AI"]) or derive_ai_label(
                pred_temp, pred_hum, ai_status
            )

            last_reading = db.insert_sensor_reading(
                device_id=dev_id,
                temperature=temp,
                humidity=hum,
                pred_temp_15m=pred_temp,
                pred_humidity_15m=pred_hum,
                ai_label=ai_label,
                ai_status=ai_status,
                inference_time_ms=inf_ms,
                model_type=model_type,
                model_version=model_version,
                model_size_kb=model_size_kb,
                free_ram_kb=free_ram_kb,
                inference_ram_kb=inf_ram_kb,
                is_simulated=False,
                created_at=created_at,
            )
            imported += 1
        except Exception as exc:
            errors.append(f"Dòng {idx}: {exc}")

    if imported == 0:
        raise HTTPException(
            status_code=400,
            detail="Không nạp được dòng nào. Cần có ít nhất cột temperature và humidity.",
        )

    devices = db.get_device_states()
    stats = db.get_summary_stats()
    analytics = db.get_ai_analytics()
    if last_reading:
        await manager.broadcast(
            {
                "type": "sensor_update",
                "reading": last_reading,
                "devices": devices["states"],
                "stats": stats,
                "analytics": analytics,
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
    """ESP32-S3 gọi endpoint này để đồng bộ trạng thái 3 LED FAN, AC, LAMP."""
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


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        await websocket.send_json(
            {
                "type": "snapshot",
                "reading": db.get_latest_reading(),
                "devices": db.get_device_states()["states"],
                "stats": db.get_summary_stats(),
                "analytics": db.get_ai_analytics(),
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
