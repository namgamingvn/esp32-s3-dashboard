import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import database as db

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
STATIC_DIR = BASE_DIR / "static"
ESP32_OFFLINE_THRESHOLD_SEC = 25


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
    title="AIoT Indoor Monitoring & Edge AI Dashboard",
    description=(
        "Hệ thống giám sát môi trường SHT31 + BH1750, dự báo NLinear INT8 (62 tham số, 3104 bytes) "
        "trên ESP32-S3 với định danh suy luận duy nhất và điều khiển thông minh 3 thiết bị."
    ),
    version="3.1.0",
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
    boot_id: Optional[str] = Field(default=None, max_length=64)
    inference_id: Optional[int] = Field(default=None, ge=0)
    inference_timestamp: Optional[str] = Field(default=None, max_length=64)
    forecast_target_at: Optional[str] = Field(default=None, max_length=64)
    time_synced: Optional[bool] = None

    temperature: Optional[float] = Field(
        default=None, ge=-40.0, le=100.0, description="Nhiệt độ hiện tại (°C)"
    )
    humidity: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="Độ ẩm hiện tại (%RH)"
    )
    light_lux: Optional[float] = Field(
        default=None, ge=0.0, allow_inf_nan=False, description="Cường độ ánh sáng BH1750 (lux)"
    )
    lux: Optional[float] = Field(
        default=None, ge=0.0, allow_inf_nan=False, description="Alias tương thích ngược của light_lux"
    )

    pred_temp_15m: Optional[float] = Field(
        default=None, ge=-40.0, le=100.0, description="Nhiệt độ dự báo sau 15 phút (°C)"
    )
    pred_humidity_15m: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="Độ ẩm dự báo sau 15 phút (%RH)"
    )
    ai_label: Optional[str] = Field(default=None, max_length=160)
    ai_status: Optional[Literal["initializing", "ready_30m", "success", "error"]] = None
    ai_error_message: Optional[str] = Field(default=None, max_length=200)
    ai_samples: Optional[int] = Field(default=None, ge=0, le=30)

    invoke_us: Optional[float] = Field(default=None, ge=0.0, le=60000000.0)
    inference_time_ms: Optional[float] = Field(default=None, ge=0.0, le=60000.0)
    failed_inferences: Optional[int] = Field(default=None, ge=0)

    model_name: Optional[str] = Field(default=None, max_length=64)
    model_type: Optional[Literal["FP32", "INT8"]] = None
    model_version: Optional[str] = Field(default=None, max_length=64)
    parameter_count: Optional[int] = Field(default=None, ge=1)
    model_size_bytes: Optional[int] = Field(default=None, ge=1)
    model_size_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)

    arena_allocated_bytes: Optional[int] = Field(default=None, ge=0)
    arena_used_bytes: Optional[int] = Field(default=None, ge=0)
    free_heap_bytes: Optional[int] = Field(default=None, ge=0)
    min_free_heap_bytes: Optional[int] = Field(default=None, ge=0)
    flash_sketch_bytes: Optional[int] = Field(default=None, ge=0)
    flash_free_bytes: Optional[int] = Field(default=None, ge=0)
    cpu_freq_mhz: Optional[int] = Field(default=None, ge=0)
    wifi_rssi_dbm: Optional[int] = Field(default=None, ge=-150, le=20)
    uptime_sec: Optional[int] = Field(default=None, ge=0)

    free_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    inference_ram_kb: Optional[float] = Field(default=None, ge=0.0, le=100000.0)

    operating_mode: Optional[Literal["auto", "manual"]] = None
    devices: Optional[Dict[str, bool]] = None
    decision_reasons: Optional[Dict[str, str]] = None
    sensor_sht30_ok: Optional[bool] = None
    sensor_bh1750_ok: Optional[bool] = None
    fan_state: Optional[bool] = None
    ac_state: Optional[bool] = None
    lamp_state: Optional[bool] = None
    created_at: Optional[str] = Field(default=None, max_length=64)


class DeviceControlPayload(BaseModel):
    device: Literal["fan", "ac", "lamp"]
    state: bool
    source: str = Field(default="web", max_length=32)
    note: str = Field(default="", max_length=120)


class ModePayload(BaseModel):
    operating_mode: Literal["auto", "manual"]


class SettingsUpdatePayload(BaseModel):
    operating_mode: Optional[Literal["auto", "manual"]] = None
    fan_temp_on: Optional[float] = Field(default=None, ge=-20.0, le=80.0)
    fan_temp_off: Optional[float] = Field(default=None, ge=-20.0, le=80.0)
    fan_hum_on: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    fan_hum_off: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    ac_temp_on: Optional[float] = Field(default=None, ge=-20.0, le=80.0)
    ac_temp_off: Optional[float] = Field(default=None, ge=-20.0, le=80.0)
    lamp_lux_on: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    lamp_lux_off: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    eval_match_tolerance_sec: Optional[float] = Field(default=None, gt=0.0, le=600.0)
    device_names: Optional[Dict[str, str]] = None
    theme: Optional[Literal["light", "dark"]] = None


class CsvImportPayload(BaseModel):
    csv_text: str = Field(..., min_length=1)
    device_id: str = Field(default="esp32-s3-csv", max_length=64)


class BenchmarkCsvImportPayload(BaseModel):
    csv_text: str = Field(..., min_length=1)
    env_type: Literal["localhost", "lan", "cloud", "esp32_hardware"] = "localhost"
    label: str = Field(default="HTTP Benchmark", max_length=120)
    model_version: str = Field(default=db.OFFICIAL_MODEL_VERSION, max_length=64)
    note: str = Field(default="", max_length=240)


def derive_ai_label(
    pred_temp: Optional[float],
    pred_hum: Optional[float],
    ai_status: Optional[str],
    ai_samples: Optional[int] = None,
) -> Optional[str]:
    if ai_status == "error":
        return "Lỗi suy luận AI trên ESP32-S3"
    if ai_status == "initializing":
        if ai_samples is not None:
            return f"Đang khởi tạo AI ({ai_samples}/30 mẫu)"
        return "AI đang khởi tạo (chưa đủ 30 mẫu)"
    if pred_temp is None and pred_hum is None:
        return None
    if pred_temp is not None and pred_temp >= 30.0:
        return "Dự báo nóng — Khuyến nghị bật Điều hòa & Quạt"
    if pred_temp is not None and pred_temp >= 28.0:
        return "Nhiệt độ dự báo tăng — Khuyến nghị bật Quạt"
    if pred_hum is not None and pred_hum >= 75.0:
        return "Độ ẩm dự báo cao — Cần thông gió"
    if pred_hum is not None and pred_hum <= 40.0:
        return "Không khí dự báo khô"
    return "Môi trường dự báo ổn định"


def _control_config_view(settings: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "operating_mode": settings["operating_mode"],
        "config_version": settings["config_version"],
        "fan_temp_on": settings["fan_temp_on"],
        "fan_temp_off": settings["fan_temp_off"],
        "fan_hum_on": settings["fan_hum_on"],
        "fan_hum_off": settings["fan_hum_off"],
        "ac_temp_on": settings["ac_temp_on"],
        "ac_temp_off": settings["ac_temp_off"],
        "lamp_lux_on": settings["lamp_lux_on"],
        "lamp_lux_off": settings["lamp_lux_off"],
    }


def _connection_info(latest: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not latest:
        return {"esp32_online": False, "last_seen_at": None, "age_sec": None}
    dt = db.parse_iso_timestamp(latest.get("created_at"))
    if dt is None:
        return {"esp32_online": False, "last_seen_at": latest.get("created_at"), "age_sec": None}
    age_sec = max(0.0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds())
    return {
        "esp32_online": age_sec <= ESP32_OFFLINE_THRESHOLD_SEC,
        "last_seen_at": latest.get("created_at"),
        "age_sec": round(age_sec, 1),
    }


@app.get("/", include_in_schema=False)
async def serve_index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.post("/api/sensor-data")
async def ingest_sensor_data(payload: SensorPayload):
    light_val = payload.light_lux if payload.light_lux is not None else payload.lux
    sht30_ok = (
        payload.sensor_sht30_ok
        if payload.sensor_sht30_ok is not None
        else (payload.temperature is not None and payload.humidity is not None)
    )
    bh1750_ok = (
        payload.sensor_bh1750_ok
        if payload.sensor_bh1750_ok is not None
        else (light_val is not None)
    )

    if (
        payload.temperature is None
        and payload.humidity is None
        and light_val is None
        and payload.sensor_sht30_ok is not False
    ):
        raise HTTPException(
            status_code=422,
            detail="Cần ít nhất dữ liệu nhiệt độ/độ ẩm (SHT31) hoặc ánh sáng (BH1750).",
        )

    settings = db.get_system_settings()
    mode = settings["operating_mode"]
    recv_now = payload.created_at or db.utc_now_iso()

    ai_status = payload.ai_status
    if ai_status is None and (payload.pred_temp_15m is not None or payload.pred_humidity_15m is not None):
        ai_status = "success"

    pred_temp = payload.pred_temp_15m
    pred_hum = payload.pred_humidity_15m
    if ai_status in ("initializing", "error") or not sht30_ok or (
        payload.ai_samples is not None and payload.ai_samples < 30
    ):
        pred_temp = None
        pred_hum = None

    ai_valid = (
        ai_status == "success"
        and sht30_ok
        and (pred_temp is not None or pred_hum is not None)
        and (payload.ai_samples is None or payload.ai_samples >= 30)
    )

    # Deduplicate AI prediction via (device_id, boot_id, inference_id)
    unique_pred: Optional[Dict[str, Any]] = None
    is_new_pred = False
    locked_inf_ts = payload.inference_timestamp
    locked_target_ts = payload.forecast_target_at

    if ai_valid:
        # For legacy callers that omitted inference_timestamp AND did not mark time_synced=False,
        # only use recv_now if boot_id/inference_id were omitted (manual/simulator single shot).
        eff_inf_ts = payload.inference_timestamp
        eff_synced = payload.time_synced
        if eff_inf_ts is None and eff_synced is None and payload.boot_id is None and payload.inference_id is None:
            eff_inf_ts = recv_now
            eff_synced = True

        unique_pred, is_new_pred = db.upsert_unique_prediction(
            device_id=payload.device_id,
            boot_id=payload.boot_id,
            inference_id=payload.inference_id,
            inference_timestamp=eff_inf_ts,
            forecast_target_at=payload.forecast_target_at,
            time_synced=eff_synced,
            pred_temp_15m=pred_temp,
            pred_humidity_15m=pred_hum,
            ai_status="success",
            ai_error_message=payload.ai_error_message,
            ai_samples=payload.ai_samples if payload.ai_samples is not None else 30,
            invoke_us=payload.invoke_us,
            inference_time_ms=payload.inference_time_ms,
            model_name=payload.model_name,
            model_type=payload.model_type,
            model_version=payload.model_version or db.OFFICIAL_MODEL_VERSION,
            parameter_count=payload.parameter_count,
            model_size_bytes=payload.model_size_bytes,
            arena_allocated_bytes=payload.arena_allocated_bytes,
            arena_used_bytes=payload.arena_used_bytes,
            is_simulated=False,
            received_at=recv_now,
        )
        if unique_pred is not None:
            # Always preserve the locked timestamps & values from the first transmission!
            locked_inf_ts = unique_pred["inference_timestamp"]
            locked_target_ts = unique_pred["forecast_target_at"]
            pred_temp = unique_pred["pred_temp_15m"]
            pred_hum = unique_pred["pred_humidity_15m"]
    else:
        locked_inf_ts = None
        locked_target_ts = None

    reported_devices: Optional[Dict[str, bool]] = None
    if payload.devices:
        reported_devices = {
            k: bool(payload.devices[k]) for k in db.VALID_DEVICES if k in payload.devices
        }
    elif (
        payload.fan_state is not None
        or payload.ac_state is not None
        or payload.lamp_state is not None
    ):
        cur = db.get_device_states()["states"]
        reported_devices = {
            "fan": cur["fan"] if payload.fan_state is None else bool(payload.fan_state),
            "ac": cur["ac"] if payload.ac_state is None else bool(payload.ac_state),
            "lamp": cur["lamp"] if payload.lamp_state is None else bool(payload.lamp_state),
        }

    if mode == "auto":
        if reported_devices:
            devices_data = db.sync_reported_devices(
                reported_devices=reported_devices,
                operating_mode="auto",
                decision_reasons=payload.decision_reasons,
                source="esp32",
            )
        else:
            prev_states = db.get_device_states()["states"]
            auto_states, auto_reasons = db.evaluate_auto_rules(
                settings=settings,
                prev_states=prev_states,
                pred_temp=pred_temp,
                pred_hum=pred_hum,
                light_lux=light_val,
                ai_valid=ai_valid,
                sht30_ok=sht30_ok,
                bh1750_ok=bh1750_ok,
                ai_samples=payload.ai_samples,
            )
            devices_data = db.sync_reported_devices(
                reported_devices=auto_states,
                operating_mode="auto",
                decision_reasons=auto_reasons,
                source="auto_fallback",
            )
    else:
        devices_data = db.sync_reported_devices(
            reported_devices=reported_devices,
            operating_mode="manual",
            decision_reasons=None,
            source="esp32",
        )

    dev_states = devices_data["states"]
    dev_details = devices_data["details"]

    ai_label = (payload.ai_label or "").strip() or derive_ai_label(
        pred_temp, pred_hum, ai_status, payload.ai_samples
    )

    eff_invoke_us = payload.invoke_us
    eff_invoke_ms = payload.inference_time_ms
    if eff_invoke_us is None and eff_invoke_ms is not None:
        eff_invoke_us = float(eff_invoke_ms) * 1000.0
    elif eff_invoke_ms is None and eff_invoke_us is not None:
        eff_invoke_ms = float(eff_invoke_us) / 1000.0

    reading = db.insert_sensor_reading(
        device_id=payload.device_id,
        boot_id=payload.boot_id if payload.boot_id else (unique_pred["boot_id"] if unique_pred else None),
        inference_id=payload.inference_id if payload.inference_id is not None else (unique_pred["inference_id"] if unique_pred else None),
        inference_timestamp=locked_inf_ts,
        time_synced=payload.time_synced if payload.time_synced is not None else (unique_pred["time_synced"] if unique_pred else None),
        temperature=payload.temperature,
        humidity=payload.humidity,
        lux=light_val,
        pred_temp_15m=pred_temp,
        pred_humidity_15m=pred_hum,
        forecast_target_at=locked_target_ts,
        ai_label=ai_label,
        ai_status=ai_status,
        ai_error_message=payload.ai_error_message,
        ai_samples=payload.ai_samples,
        invoke_us=eff_invoke_us if ai_valid else None,
        inference_time_ms=eff_invoke_ms if ai_valid else None,
        failed_inferences=payload.failed_inferences,
        model_name=payload.model_name or db.OFFICIAL_MODEL_NAME,
        model_type=payload.model_type or "INT8",
        model_version=payload.model_version or db.OFFICIAL_MODEL_VERSION,
        parameter_count=payload.parameter_count,
        model_size_bytes=payload.model_size_bytes,
        model_size_kb=payload.model_size_kb,
        arena_allocated_bytes=payload.arena_allocated_bytes,
        arena_used_bytes=payload.arena_used_bytes,
        free_heap_bytes=payload.free_heap_bytes,
        min_free_heap_bytes=payload.min_free_heap_bytes,
        flash_sketch_bytes=payload.flash_sketch_bytes,
        flash_free_bytes=payload.flash_free_bytes,
        cpu_freq_mhz=payload.cpu_freq_mhz,
        wifi_rssi_dbm=payload.wifi_rssi_dbm,
        uptime_sec=payload.uptime_sec,
        free_ram_kb=payload.free_ram_kb,
        inference_ram_kb=payload.inference_ram_kb,
        fan_state=dev_details["fan"]["effective_state"],
        ac_state=dev_details["ac"]["effective_state"],
        lamp_state=dev_details["lamp"]["effective_state"],
        operating_mode=mode,
        fan_reason=dev_details["fan"]["last_reason"],
        ac_reason=dev_details["ac"]["last_reason"],
        lamp_reason=dev_details["lamp"]["last_reason"],
        sensor_sht30_ok=sht30_ok,
        sensor_bh1750_ok=bh1750_ok,
        is_simulated=False,
        created_at=recv_now,
    )

    stats = db.get_summary_stats()
    analytics = db.get_ai_analytics()
    edge_perf = db.get_edge_ai_performance()
    conn_info = _connection_info(reading)

    await manager.broadcast(
        {
            "type": "sensor_update",
            "reading": reading,
            "unique_prediction": unique_pred,
            "prediction_stored_new": is_new_pred,
            "devices": dev_states,
            "device_details": dev_details,
            "settings": settings,
            "stats": stats,
            "analytics": analytics,
            "edge_performance": edge_perf,
            "connection": conn_info,
        }
    )

    return {
        "status": "ok",
        "reading": reading,
        "unique_prediction": unique_pred,
        "prediction_stored_new": is_new_pred,
        "devices": dev_states,
        "device_details": dev_details,
        "operating_mode": mode,
        "control_config": _control_config_view(settings),
    }


@app.get("/api/latest")
async def get_latest():
    latest = db.get_latest_reading()
    devices = db.get_device_states()
    settings = db.get_system_settings()
    return {
        "reading": latest,
        "devices": devices,
        "device_details": devices["details"],
        "settings": settings,
        "stats": db.get_summary_stats(),
        "analytics": db.get_ai_analytics(),
        "edge_performance": db.get_edge_ai_performance(),
        "connection": _connection_info(latest),
    }


@app.get("/api/predictions")
async def list_unique_predictions(
    limit: int = Query(default=300, ge=1, le=5000),
    model_version: Optional[str] = Query(default=db.OFFICIAL_MODEL_VERSION),
    time_range: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
):
    items = db.get_unique_predictions(
        limit=limit,
        model_version=model_version,
        time_range=time_range,
        date_from=date_from,
        date_to=date_to,
    )
    return {"count": len(items), "items": items}


@app.get("/api/settings")
async def get_settings():
    return db.get_system_settings()


@app.put("/api/settings")
@app.post("/api/settings")
async def put_settings(payload: SettingsUpdatePayload):
    try:
        updated = db.update_system_settings(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    await manager.broadcast(
        {
            "type": "settings_update",
            "settings": updated,
            "device_details": db.get_device_states()["details"],
        }
    )
    return {"status": "ok", "settings": updated}


@app.post("/api/mode")
async def set_operating_mode(payload: ModePayload):
    try:
        updated = db.update_system_settings({"operating_mode": payload.operating_mode})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    await manager.broadcast(
        {
            "type": "settings_update",
            "settings": updated,
            "device_details": db.get_device_states()["details"],
        }
    )
    return {"status": "ok", "operating_mode": updated["operating_mode"], "settings": updated}


@app.get("/api/ai/analytics")
async def get_ai_analytics(
    model_version: Optional[str] = Query(default=db.OFFICIAL_MODEL_VERSION),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    tolerance_sec: Optional[float] = Query(default=None, gt=0.0, le=600.0),
):
    return db.get_ai_analytics(
        model_version=model_version,
        date_from=date_from,
        date_to=date_to,
        tolerance_sec=tolerance_sec,
    )


@app.get("/api/edge-ai/performance")
async def get_edge_performance(
    model_version: str = Query(default=db.OFFICIAL_MODEL_VERSION),
):
    return db.get_edge_ai_performance(model_version=model_version)


def _parse_benchmark_csv(csv_text: str) -> tuple[List[float], List[float], List[float]]:
    text = csv_text.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("File CSV benchmark trống.")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("Không đọc được tiêu đề cột của file CSV benchmark.")

    inv_list: List[float] = []
    pipe_list: List[float] = []
    http_list: List[float] = []

    for row in reader:
        clean = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if "invoke_ms" not in clean or clean["invoke_ms"] == "":
            continue
        inv_list.append(float(clean["invoke_ms"]))
        if clean.get("pipeline_ms"):
            pipe_list.append(float(clean["pipeline_ms"]))
        if clean.get("http_ms"):
            http_list.append(float(clean["http_ms"]))

    if not inv_list:
        raise ValueError("CSV phải có ít nhất cột invoke_ms (cùng pipeline_ms, http_ms nếu có).")
    return inv_list, pipe_list, http_list


@app.get("/api/benchmarks")
async def list_benchmarks():
    return {"items": db.get_benchmark_runs()}


@app.post("/api/benchmarks/import")
async def import_benchmark_csv(payload: BenchmarkCsvImportPayload):
    try:
        inv, pipe, http_v = _parse_benchmark_csv(payload.csv_text)
        saved = db.save_benchmark_run(
            label=payload.label,
            env_type=payload.env_type,
            invoke_vals=inv,
            pipeline_vals=pipe,
            http_vals=http_v,
            model_version=payload.model_version,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    edge_perf = db.get_edge_ai_performance()
    await manager.broadcast({"type": "edge_performance_update", "edge_performance": edge_perf})
    return {"status": "ok", "benchmark": saved, "benchmarks": db.get_benchmark_runs()}


@app.post("/api/benchmarks/import-local-artifact")
async def import_local_artifact_benchmark():
    """Read artifacts/NLinear/results/benchmark_local_http.csv read-only and save summary."""
    csv_path = PROJECT_ROOT / "artifacts" / "NLinear" / "results" / "benchmark_local_http.csv"
    if not csv_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy artifacts/NLinear/results/benchmark_local_http.csv",
        )
    csv_text = csv_path.read_text(encoding="utf-8")
    inv, pipe, http_v = _parse_benchmark_csv(csv_text)
    saved = db.save_benchmark_run(
        label="Python FastAPI Localhost (127.0.0.1)",
        env_type="localhost",
        invoke_vals=inv,
        pipeline_vals=pipe,
        http_vals=http_v,
        model_version=db.OFFICIAL_MODEL_VERSION,
        note="Đo loopback trên cùng máy tính (127.0.0.1) — KHÔNG phải độ trễ mạng LAN/Internet từ ESP32-S3.",
    )
    return {"status": "ok", "benchmark": saved, "benchmarks": db.get_benchmark_runs()}


@app.get("/api/history")
async def get_history(
    limit: int = Query(default=200, ge=1, le=5000),
    time_range: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
):
    readings = db.get_history_readings(
        limit=limit,
        date_from=date_from,
        date_to=date_to,
        time_range=time_range,
    )
    return {"count": len(readings), "items": readings}


def _csv_val(value: Any) -> Any:
    return "N/A" if value is None else value


@app.get("/api/history/export")
async def export_history_csv(
    limit: int = Query(default=1000, ge=1, le=5000),
    time_range: Optional[str] = Query(default=None),
):
    readings = db.get_history_readings(limit=limit, time_range=time_range)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Thoi_gian",
            "Thiet_bi",
            "Boot_ID",
            "Inference_ID",
            "Thoi_diem_suy_luan",
            "Dong_bo_UTC",
            "Nhiet_do_C",
            "Do_am_%",
            "Anh_sang_lux",
            "Du_bao_Nhiet_do_15p_C",
            "Du_bao_Do_am_15p_%",
            "Moc_du_bao_15p",
            "Trang_thai_AI",
            "So_mau_AI",
            "Do_tre_suy_luan_us",
            "Do_tre_suy_luan_ms",
            "So_lan_suy_luan_loi",
            "Ten_mo_hinh",
            "Luong_tu_hoa",
            "Phien_ban_mo_hinh",
            "Kich_thuoc_mo_hinh_bytes",
            "Arena_cap_phat_bytes",
            "Arena_thuc_dung_bytes",
            "Free_Heap_bytes",
            "Min_Free_Heap_bytes",
            "Flash_Sketch_bytes",
            "Flash_Free_bytes",
            "CPU_MHz",
            "WiFi_RSSI_dBm",
            "Uptime_sec",
            "Che_do",
            "LED_FAN",
            "LED_AC",
            "LED_LAMP",
            "Ly_do_FAN",
            "Ly_do_AC",
            "Ly_do_LAMP",
        ]
    )
    for r in readings:
        writer.writerow(
            [
                r["id"],
                r["created_at"],
                r["device_id"],
                _csv_val(r.get("boot_id")),
                _csv_val(r.get("inference_id")),
                _csv_val(r.get("inference_timestamp")),
                _csv_val(r.get("time_synced")),
                _csv_val(r["temperature"]),
                _csv_val(r["humidity"]),
                _csv_val(r["light_lux"]),
                _csv_val(r["pred_temp_15m"]),
                _csv_val(r["pred_humidity_15m"]),
                _csv_val(r["forecast_target_at"]),
                _csv_val(r["ai_status"]),
                _csv_val(r["ai_samples"]),
                _csv_val(r.get("invoke_us")),
                _csv_val(r["inference_time_ms"]),
                _csv_val(r.get("failed_inferences")),
                _csv_val(r.get("model_name")),
                _csv_val(r["model_type"]),
                _csv_val(r["model_version"]),
                _csv_val(r.get("model_size_bytes")),
                _csv_val(r.get("arena_allocated_bytes")),
                _csv_val(r.get("arena_used_bytes")),
                _csv_val(r.get("free_heap_bytes")),
                _csv_val(r.get("min_free_heap_bytes")),
                _csv_val(r.get("flash_sketch_bytes")),
                _csv_val(r.get("flash_free_bytes")),
                _csv_val(r.get("cpu_freq_mhz")),
                _csv_val(r.get("wifi_rssi_dbm")),
                _csv_val(r.get("uptime_sec")),
                _csv_val(r["operating_mode"]),
                "ON" if r["fan_state"] else "OFF",
                "ON" if r["ac_state"] else "OFF",
                "ON" if r["lamp_state"] else "OFF",
                r.get("fan_reason") or "",
                r.get("ac_reason") or "",
                r.get("lamp_reason") or "",
            ]
        )
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8-sig")]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=lich_su_moi_truong.csv"},
    )


@app.get("/api/predictions/export")
async def export_predictions_csv(
    limit: int = Query(default=1000, ge=1, le=5000),
    model_version: Optional[str] = Query(default=db.OFFICIAL_MODEL_VERSION),
):
    preds = db.get_unique_predictions(limit=limit, model_version=model_version)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Device_ID",
            "Boot_ID",
            "Inference_ID",
            "Inference_Timestamp",
            "Forecast_Target_At",
            "Time_Synced",
            "Pred_Temp_15m_C",
            "Pred_Humidity_15m_%",
            "Invoke_us",
            "Invoke_ms",
            "Model_Name",
            "Model_Type",
            "Model_Version",
            "Model_Size_Bytes",
            "Arena_Allocated_Bytes",
            "Arena_Used_Bytes",
            "Created_At",
        ]
    )
    for p in preds:
        writer.writerow(
            [
                p["id"],
                p["device_id"],
                p["boot_id"],
                p["inference_id"],
                _csv_val(p["inference_timestamp"]),
                _csv_val(p["forecast_target_at"]),
                p["time_synced"],
                _csv_val(p["pred_temp_15m"]),
                _csv_val(p["pred_humidity_15m"]),
                _csv_val(p["invoke_us"]),
                _csv_val(p["inference_time_ms"]),
                p["model_name"],
                p["model_type"],
                p["model_version"],
                _csv_val(p["model_size_bytes"]),
                _csv_val(p["arena_allocated_bytes"]),
                _csv_val(p["arena_used_bytes"]),
                p["created_at"],
            ]
        )
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8-sig")]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=du_bao_ai_duy_nhat.csv"},
    )


@app.get("/api/devices/state")
async def get_devices_state():
    data = db.get_device_states()
    settings = db.get_system_settings()
    return {
        "fan": data["states"]["fan"],
        "ac": data["states"]["ac"],
        "lamp": data["states"]["lamp"],
        "updated_at": data["updated_at"],
        "details": data["details"],
        "operating_mode": settings["operating_mode"],
        "control_config": _control_config_view(settings),
    }


@app.post("/api/devices/control")
async def control_device(payload: DeviceControlPayload):
    settings = db.get_system_settings()
    if settings["operating_mode"] == "auto":
        raise HTTPException(
            status_code=409,
            detail="Hệ thống đang ở chế độ Tự động. Hãy chuyển sang Thủ công để bật/tắt trực tiếp.",
        )

    reason = (
        payload.note.strip()
        or f"Điều khiển thủ công {payload.device.upper()} -> {'BẬT' if payload.state else 'TẮT'}"
    )
    try:
        updated = db.set_device_state(
            device_name=payload.device,
            state=payload.state,
            source=payload.source,
            note=reason,
            reason=reason,
            operating_mode="manual",
            confirmed=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    logs = db.get_device_logs(limit=20)
    stats = db.get_summary_stats()
    await manager.broadcast(
        {
            "type": "device_update",
            "devices": updated["states"],
            "device_details": updated["details"],
            "updated_at": updated["updated_at"],
            "latest_log": logs[0] if logs else None,
            "stats": stats,
        }
    )

    return {
        "status": "ok",
        "devices": updated["states"],
        "device_details": updated["details"],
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
        latest = db.get_latest_reading()
        devices = db.get_device_states()
        await websocket.send_json(
            {
                "type": "snapshot",
                "reading": latest,
                "devices": devices["states"],
                "device_details": devices["details"],
                "settings": db.get_system_settings(),
                "stats": db.get_summary_stats(),
                "analytics": db.get_ai_analytics(),
                "edge_performance": db.get_edge_ai_performance(),
                "connection": _connection_info(latest),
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
