import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "environment.db"

VALID_DEVICES = ("fan", "ac", "lamp")
VALID_AI_STATUSES = ("initializing", "ready_30m", "success", "error")
VALID_MODEL_TYPES = ("FP32", "INT8")

HORIZON_SECONDS = 15 * 60  # 15 minutes
MATCH_TOLERANCE_SECONDS = 3 * 60  # +/- 3 minutes window for matching t+15m actuals


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_iso_timestamp(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


@contextmanager
def get_conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _migrate_sensor_readings_if_needed(conn: sqlite3.Connection) -> None:
    """Upgrade legacy sensor_readings table (NOT NULL predictions, missing AI columns)."""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(sensor_readings)").fetchall()
    }
    if not cols:
        return

    required_new_cols = {
        "ai_status",
        "ai_error_message",
        "inference_time_ms",
        "model_type",
        "model_version",
        "model_size_kb",
        "free_ram_kb",
        "inference_ram_kb",
        "is_simulated",
    }
    if required_new_cols.issubset(cols):
        return

    conn.executescript(
        """
        ALTER TABLE sensor_readings RENAME TO sensor_readings_legacy;

        CREATE TABLE sensor_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL DEFAULT 'esp32-s3-01',
            temperature REAL NOT NULL,
            humidity REAL NOT NULL,
            pred_temp_15m REAL,
            pred_humidity_15m REAL,
            ai_label TEXT,
            ai_status TEXT,
            ai_error_message TEXT,
            inference_time_ms REAL,
            model_type TEXT,
            model_version TEXT,
            model_size_kb REAL,
            free_ram_kb REAL,
            inference_ram_kb REAL,
            fan_state INTEGER NOT NULL DEFAULT 0,
            ac_state INTEGER NOT NULL DEFAULT 0,
            lamp_state INTEGER NOT NULL DEFAULT 0,
            is_simulated INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        INSERT INTO sensor_readings (
            id, device_id, temperature, humidity,
            pred_temp_15m, pred_humidity_15m, ai_label,
            fan_state, ac_state, lamp_state, created_at
        )
        SELECT
            id, device_id, temperature, humidity,
            pred_temp_15m, pred_humidity_15m, ai_label,
            fan_state, ac_state, lamp_state, created_at
        FROM sensor_readings_legacy;

        DROP TABLE sensor_readings_legacy;

        CREATE INDEX IF NOT EXISTS idx_sensor_readings_created_at
            ON sensor_readings(created_at DESC);
        """
    )


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL DEFAULT 'esp32-s3-01',
                temperature REAL NOT NULL,
                humidity REAL NOT NULL,
                pred_temp_15m REAL,
                pred_humidity_15m REAL,
                ai_label TEXT,
                ai_status TEXT,
                ai_error_message TEXT,
                inference_time_ms REAL,
                model_type TEXT,
                model_version TEXT,
                model_size_kb REAL,
                free_ram_kb REAL,
                inference_ram_kb REAL,
                fan_state INTEGER NOT NULL DEFAULT 0,
                ac_state INTEGER NOT NULL DEFAULT 0,
                lamp_state INTEGER NOT NULL DEFAULT 0,
                is_simulated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_sensor_readings_created_at
                ON sensor_readings(created_at DESC);

            CREATE TABLE IF NOT EXISTS device_states (
                device_name TEXT PRIMARY KEY,
                state INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS device_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_name TEXT NOT NULL,
                state INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'web',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_device_logs_created_at
                ON device_logs(created_at DESC);

            CREATE TABLE IF NOT EXISTS model_evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_type TEXT NOT NULL,
                model_version TEXT,
                model_size_kb REAL,
                mae_temp REAL,
                rmse_temp REAL,
                mae_humidity REAL,
                rmse_humidity REAL,
                avg_inference_ms REAL,
                inference_ram_kb REAL,
                free_ram_kb REAL,
                sample_count INTEGER,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_model_evaluations_type_created
                ON model_evaluations(model_type, created_at DESC);
            """
        )

        _migrate_sensor_readings_if_needed(conn)

        now = utc_now_iso()
        for dev in VALID_DEVICES:
            conn.execute(
                """
                INSERT OR IGNORE INTO device_states (device_name, state, updated_at)
                VALUES (?, 0, ?)
                """,
                (dev, now),
            )


def get_device_states() -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT device_name, state, updated_at FROM device_states"
        ).fetchall()
    states = {"fan": False, "ac": False, "lamp": False}
    updated_at = {}
    for row in rows:
        name = row["device_name"]
        if name in states:
            states[name] = bool(row["state"])
            updated_at[name] = row["updated_at"]
    return {"states": states, "updated_at": updated_at}


def set_device_state(
    device_name: str,
    state: bool,
    source: str = "web",
    note: str = "",
) -> Dict[str, Any]:
    dev = device_name.lower().strip()
    if dev not in VALID_DEVICES:
        raise ValueError(f"Thiết bị không hợp lệ: {device_name}")

    now = utc_now_iso()
    state_int = 1 if state else 0
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO device_states (device_name, state, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(device_name) DO UPDATE SET
                state = excluded.state,
                updated_at = excluded.updated_at
            """,
            (dev, state_int, now),
        )
        conn.execute(
            """
            INSERT INTO device_logs (device_name, state, source, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (dev, state_int, source, note, now),
        )
    return get_device_states()


def _round_opt(value: Optional[float], digits: int = 2) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), digits)


def insert_sensor_reading(
    device_id: str,
    temperature: float,
    humidity: float,
    pred_temp_15m: Optional[float] = None,
    pred_humidity_15m: Optional[float] = None,
    ai_label: Optional[str] = None,
    ai_status: Optional[str] = None,
    ai_error_message: Optional[str] = None,
    inference_time_ms: Optional[float] = None,
    model_type: Optional[str] = None,
    model_version: Optional[str] = None,
    model_size_kb: Optional[float] = None,
    free_ram_kb: Optional[float] = None,
    inference_ram_kb: Optional[float] = None,
    fan_state: Optional[bool] = None,
    ac_state: Optional[bool] = None,
    lamp_state: Optional[bool] = None,
    is_simulated: bool = False,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    current_devices = get_device_states()["states"]
    fan = current_devices["fan"] if fan_state is None else bool(fan_state)
    ac = current_devices["ac"] if ac_state is None else bool(ac_state)
    lamp = current_devices["lamp"] if lamp_state is None else bool(lamp_state)

    norm_model = model_type.strip().upper() if model_type else None
    if norm_model not in VALID_MODEL_TYPES:
        norm_model = None

    norm_status = ai_status.strip().lower() if ai_status else None
    if norm_status not in VALID_AI_STATUSES:
        norm_status = None

    timestamp = created_at or utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sensor_readings (
                device_id,
                temperature,
                humidity,
                pred_temp_15m,
                pred_humidity_15m,
                ai_label,
                ai_status,
                ai_error_message,
                inference_time_ms,
                model_type,
                model_version,
                model_size_kb,
                free_ram_kb,
                inference_ram_kb,
                fan_state,
                ac_state,
                lamp_state,
                is_simulated,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                device_id,
                round(float(temperature), 2),
                round(float(humidity), 2),
                _round_opt(pred_temp_15m, 2),
                _round_opt(pred_humidity_15m, 2),
                ai_label,
                norm_status,
                ai_error_message,
                _round_opt(inference_time_ms, 3),
                norm_model,
                model_version.strip() if model_version else None,
                _round_opt(model_size_kb, 2),
                _round_opt(free_ram_kb, 2),
                _round_opt(inference_ram_kb, 2),
                1 if fan else 0,
                1 if ac else 0,
                1 if lamp else 0,
                1 if is_simulated else 0,
                timestamp,
            ),
        )
        row_id = cur.lastrowid
        row = conn.execute(
            "SELECT * FROM sensor_readings WHERE id = ?", (row_id,)
        ).fetchone()
    return row_to_reading(row)


def row_to_reading(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "device_id": row["device_id"],
        "temperature": row["temperature"],
        "humidity": row["humidity"],
        "pred_temp_15m": row["pred_temp_15m"],
        "pred_humidity_15m": row["pred_humidity_15m"],
        "ai_label": row["ai_label"],
        "ai_status": row["ai_status"],
        "ai_error_message": row["ai_error_message"],
        "inference_time_ms": row["inference_time_ms"],
        "model_type": row["model_type"],
        "model_version": row["model_version"],
        "model_size_kb": row["model_size_kb"],
        "free_ram_kb": row["free_ram_kb"],
        "inference_ram_kb": row["inference_ram_kb"],
        "fan_state": bool(row["fan_state"]),
        "ac_state": bool(row["ac_state"]),
        "lamp_state": bool(row["lamp_state"]),
        "is_simulated": bool(row["is_simulated"]),
        "created_at": row["created_at"],
    }


def get_latest_reading(include_simulated: bool = False) -> Optional[Dict[str, Any]]:
    where = "" if include_simulated else "WHERE is_simulated = 0"
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT * FROM sensor_readings {where} ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row_to_reading(row) if row else None


def get_history_readings(
    limit: int = 100,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 1000))
    clauses = []
    params: List[Any] = []

    if not include_simulated:
        clauses.append("is_simulated = 0")
    if date_from:
        clauses.append("created_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("created_at <= ?")
        params.append(date_to)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT * FROM sensor_readings
        {where_sql}
        ORDER BY id DESC
        LIMIT ?
    """
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [row_to_reading(r) for r in rows]


def get_device_logs(
    limit: int = 100, device_name: Optional[str] = None
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 500))
    clauses = []
    params: List[Any] = []

    if device_name and device_name.lower() in VALID_DEVICES:
        clauses.append("device_name = ?")
        params.append(device_name.lower())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT * FROM device_logs
        {where_sql}
        ORDER BY id DESC
        LIMIT ?
    """
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()

    return [
        {
            "id": r["id"],
            "device_name": r["device_name"],
            "state": bool(r["state"]),
            "source": r["source"],
            "note": r["note"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_summary_stats() -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_records,
                ROUND(AVG(temperature), 2) AS avg_temp,
                ROUND(MIN(temperature), 2) AS min_temp,
                ROUND(MAX(temperature), 2) AS max_temp,
                ROUND(AVG(humidity), 2) AS avg_humidity,
                ROUND(MIN(humidity), 2) AS min_humidity,
                ROUND(MAX(humidity), 2) AS max_humidity
            FROM sensor_readings
            WHERE is_simulated = 0
            """
        ).fetchone()
        log_count = conn.execute("SELECT COUNT(*) AS c FROM device_logs").fetchone()["c"]

    return {
        "total_records": row["total_records"] or 0,
        "total_device_logs": log_count or 0,
        "avg_temp": row["avg_temp"],
        "min_temp": row["min_temp"],
        "max_temp": row["max_temp"],
        "avg_humidity": row["avg_humidity"],
        "min_humidity": row["min_humidity"],
        "max_humidity": row["max_humidity"],
    }


def insert_model_evaluation(
    model_type: str,
    model_version: Optional[str] = None,
    model_size_kb: Optional[float] = None,
    mae_temp: Optional[float] = None,
    rmse_temp: Optional[float] = None,
    mae_humidity: Optional[float] = None,
    rmse_humidity: Optional[float] = None,
    avg_inference_ms: Optional[float] = None,
    inference_ram_kb: Optional[float] = None,
    free_ram_kb: Optional[float] = None,
    sample_count: Optional[int] = None,
    note: str = "",
) -> Dict[str, Any]:
    norm_model = model_type.strip().upper()
    if norm_model not in VALID_MODEL_TYPES:
        raise ValueError(f"Loại mô hình phải là FP32 hoặc INT8, nhận được: {model_type}")

    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO model_evaluations (
                model_type,
                model_version,
                model_size_kb,
                mae_temp,
                rmse_temp,
                mae_humidity,
                rmse_humidity,
                avg_inference_ms,
                inference_ram_kb,
                free_ram_kb,
                sample_count,
                note,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                norm_model,
                model_version.strip() if model_version else None,
                _round_opt(model_size_kb, 2),
                _round_opt(mae_temp, 4),
                _round_opt(rmse_temp, 4),
                _round_opt(mae_humidity, 4),
                _round_opt(rmse_humidity, 4),
                _round_opt(avg_inference_ms, 3),
                _round_opt(inference_ram_kb, 2),
                _round_opt(free_ram_kb, 2),
                int(sample_count) if sample_count is not None else None,
                note.strip(),
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM model_evaluations WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def get_latest_model_evaluations() -> Dict[str, Optional[Dict[str, Any]]]:
    result: Dict[str, Optional[Dict[str, Any]]] = {"FP32": None, "INT8": None}
    with get_conn() as conn:
        for mtype in VALID_MODEL_TYPES:
            row = conn.execute(
                """
                SELECT * FROM model_evaluations
                WHERE model_type = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (mtype,),
            ).fetchone()
            if row:
                result[mtype] = dict(row)
    return result


def _compute_error_metrics(pairs: List[Tuple[float, float]]) -> Tuple[Optional[float], Optional[float]]:
    if not pairs:
        return None, None
    abs_errors = [abs(actual - pred) for pred, actual in pairs]
    sq_errors = [(actual - pred) ** 2 for pred, actual in pairs]
    mae = sum(abs_errors) / len(abs_errors)
    rmse = math.sqrt(sum(sq_errors) / len(sq_errors))
    return round(mae, 3), round(rmse, 3)


def get_forecast_comparison_pairs(
    limit: int = 100,
    model_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Ghép cặp dự báo lúc t với giá trị thực tế đo được lúc t + 15 phút (sai số cửa sổ ±3 phút).
    Chỉ sử dụng dữ liệu thực (is_simulated = 0).
    """
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM sensor_readings
            WHERE is_simulated = 0
            ORDER BY created_at ASC, id ASC
            """
        ).fetchall()

    parsed: List[Tuple[datetime, Dict[str, Any]]] = []
    for row in rows:
        dt = parse_iso_timestamp(row["created_at"])
        if dt is not None:
            parsed.append((dt, row_to_reading(row)))

    if len(parsed) < 2:
        return []

    norm_filter = model_type.strip().upper() if model_type else None
    pairs: List[Dict[str, Any]] = []

    n = len(parsed)
    j_start = 0
    for i in range(n):
        t_pred, rec = parsed[i]
        if rec["pred_temp_15m"] is None and rec["pred_humidity_15m"] is None:
            continue
        if rec["ai_status"] == "error":
            continue
        if norm_filter and rec["model_type"] != norm_filter:
            continue

        target_ts = t_pred.timestamp() + HORIZON_SECONDS
        while j_start < n and parsed[j_start][0].timestamp() < target_ts - MATCH_TOLERANCE_SECONDS:
            j_start += 1

        best_idx = None
        best_diff = MATCH_TOLERANCE_SECONDS + 1.0
        for j in range(j_start, n):
            diff = abs(parsed[j][0].timestamp() - target_ts)
            if diff <= MATCH_TOLERANCE_SECONDS and diff < best_diff:
                best_diff = diff
                best_idx = j
            if parsed[j][0].timestamp() > target_ts + MATCH_TOLERANCE_SECONDS:
                break

        if best_idx is not None:
            actual_rec = parsed[best_idx][1]
            pairs.append(
                {
                    "forecast_id": rec["id"],
                    "actual_id": actual_rec["id"],
                    "forecast_at": rec["created_at"],
                    "target_time": actual_rec["created_at"],
                    "time_offset_sec": round(best_diff, 1),
                    "model_type": rec["model_type"],
                    "pred_temp_15m": rec["pred_temp_15m"],
                    "actual_temp": actual_rec["temperature"],
                    "pred_humidity_15m": rec["pred_humidity_15m"],
                    "actual_humidity": actual_rec["humidity"],
                }
            )

    if len(pairs) > limit:
        pairs = pairs[-limit:]
    return pairs


def get_ai_analytics() -> Dict[str, Any]:
    """
    Tổng hợp chỉ số đánh giá MAE/RMSE, hiệu năng suy luận & so sánh FP32 vs INT8.
    Bất kỳ chỉ số nào chưa đo được đều trả về None (hiển thị N/A trên giao diện).
    """
    saved_evals = get_latest_model_evaluations()
    all_pairs = get_forecast_comparison_pairs(limit=1000)

    with get_conn() as conn:
        live_rows = conn.execute(
            """
            SELECT
                model_type,
                COUNT(*) AS sample_count,
                ROUND(AVG(inference_time_ms), 3) AS avg_inference_ms,
                ROUND(MIN(inference_time_ms), 3) AS min_inference_ms,
                ROUND(MAX(inference_time_ms), 3) AS max_inference_ms,
                ROUND(AVG(free_ram_kb), 2) AS avg_free_ram_kb,
                ROUND(AVG(inference_ram_kb), 2) AS avg_inference_ram_kb,
                MAX(model_version) AS model_version,
                ROUND(AVG(model_size_kb), 2) AS model_size_kb
            FROM sensor_readings
            WHERE is_simulated = 0 AND model_type IN ('FP32', 'INT8')
            GROUP BY model_type
            """
        ).fetchall()

    live_by_model: Dict[str, Dict[str, Any]] = {
        row["model_type"]: dict(row) for row in live_rows
    }

    comparison: Dict[str, Dict[str, Any]] = {}
    for mtype in VALID_MODEL_TYPES:
        live = live_by_model.get(mtype)
        saved = saved_evals.get(mtype)
        m_pairs = [p for p in all_pairs if p["model_type"] == mtype]

        temp_pairs = [
            (p["pred_temp_15m"], p["actual_temp"])
            for p in m_pairs
            if p["pred_temp_15m"] is not None and p["actual_temp"] is not None
        ]
        hum_pairs = [
            (p["pred_humidity_15m"], p["actual_humidity"])
            for p in m_pairs
            if p["pred_humidity_15m"] is not None and p["actual_humidity"] is not None
        ]
        online_mae_t, online_rmse_t = _compute_error_metrics(temp_pairs)
        online_mae_h, online_rmse_h = _compute_error_metrics(hum_pairs)

        mae_temp = saved["mae_temp"] if (saved and saved["mae_temp"] is not None) else online_mae_t
        rmse_temp = saved["rmse_temp"] if (saved and saved["rmse_temp"] is not None) else online_rmse_t
        mae_hum = saved["mae_humidity"] if (saved and saved["mae_humidity"] is not None) else online_mae_h
        rmse_hum = saved["rmse_humidity"] if (saved and saved["rmse_humidity"] is not None) else online_rmse_h

        avg_inf_ms = (
            live["avg_inference_ms"]
            if (live and live["avg_inference_ms"] is not None)
            else (saved["avg_inference_ms"] if saved else None)
        )
        inf_ram_kb = (
            live["avg_inference_ram_kb"]
            if (live and live["avg_inference_ram_kb"] is not None)
            else (saved["inference_ram_kb"] if saved else None)
        )
        free_ram_kb = (
            live["avg_free_ram_kb"]
            if (live and live["avg_free_ram_kb"] is not None)
            else (saved["free_ram_kb"] if saved else None)
        )
        model_version = (
            live["model_version"]
            if (live and live["model_version"])
            else (saved["model_version"] if saved else None)
        )
        model_size_kb = (
            live["model_size_kb"]
            if (live and live["model_size_kb"] is not None)
            else (saved["model_size_kb"] if saved else None)
        )
        sample_count = (
            live["sample_count"]
            if (live and live["sample_count"])
            else (saved["sample_count"] if saved else 0)
        )

        has_data = any(
            v is not None
            for v in (
                mae_temp,
                rmse_temp,
                mae_hum,
                rmse_hum,
                avg_inf_ms,
                inf_ram_kb,
                free_ram_kb,
                model_size_kb,
            )
        )

        comparison[mtype] = {
            "model_type": mtype,
            "has_data": has_data,
            "model_version": model_version,
            "model_size_kb": model_size_kb,
            "avg_inference_ms": avg_inf_ms,
            "min_inference_ms": live["min_inference_ms"] if live else None,
            "max_inference_ms": live["max_inference_ms"] if live else None,
            "free_ram_kb": free_ram_kb,
            "inference_ram_kb": inf_ram_kb,
            "mae_temp": mae_temp,
            "rmse_temp": rmse_temp,
            "mae_humidity": mae_hum,
            "rmse_humidity": rmse_hum,
            "sample_count": sample_count,
            "matched_pairs": len(m_pairs),
            "eval_source": (
                "official_evaluation"
                if saved and any(
                    saved[k] is not None
                    for k in ("mae_temp", "rmse_temp", "mae_humidity", "rmse_humidity")
                )
                else ("online_15m_pairs" if m_pairs else None)
            ),
            "note": saved["note"] if saved else None,
            "updated_at": saved["created_at"] if saved else None,
        }

    # Overall active evaluation summary (prefer latest reading's model_type, else online all pairs)
    latest = get_latest_reading()
    active_model = latest["model_type"] if latest else None

    all_temp_pairs = [
        (p["pred_temp_15m"], p["actual_temp"])
        for p in all_pairs
        if p["pred_temp_15m"] is not None and p["actual_temp"] is not None
    ]
    all_hum_pairs = [
        (p["pred_humidity_15m"], p["actual_humidity"])
        for p in all_pairs
        if p["pred_humidity_15m"] is not None and p["actual_humidity"] is not None
    ]
    overall_mae_t, overall_rmse_t = _compute_error_metrics(all_temp_pairs)
    overall_mae_h, overall_rmse_h = _compute_error_metrics(all_hum_pairs)

    primary = comparison.get(active_model) if active_model in comparison else None
    if not primary or not primary["has_data"]:
        # Fallback to whichever evaluated model has official MAE/RMSE
        for mtype in ("INT8", "FP32"):
            if comparison[mtype]["mae_temp"] is not None or comparison[mtype]["mae_humidity"] is not None:
                primary = comparison[mtype]
                break

    summary_eval = {
        "active_model_type": active_model,
        "mae_temp": primary["mae_temp"] if (primary and primary["mae_temp"] is not None) else overall_mae_t,
        "rmse_temp": primary["rmse_temp"] if (primary and primary["rmse_temp"] is not None) else overall_rmse_t,
        "mae_humidity": primary["mae_humidity"] if (primary and primary["mae_humidity"] is not None) else overall_mae_h,
        "rmse_humidity": primary["rmse_humidity"] if (primary and primary["rmse_humidity"] is not None) else overall_rmse_h,
        "matched_pairs": len(all_pairs),
        "eval_source": (
            primary["eval_source"]
            if (primary and primary["eval_source"])
            else ("online_15m_pairs" if all_pairs else None)
        ),
    }

    return {
        "evaluation": summary_eval,
        "comparison": comparison,
        "forecast_vs_actual": all_pairs[-50:],
    }
