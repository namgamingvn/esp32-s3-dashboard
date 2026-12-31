import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "environment.db"

VALID_DEVICES = ("fan", "ac", "lamp")
VALID_AI_STATUSES = ("initializing", "ready_30m", "success", "error")
VALID_MODEL_TYPES = ("FP32", "INT8")
VALID_MODES = ("auto", "manual")
VALID_THEMES = ("light", "dark")
VALID_BENCHMARK_ENVS = ("localhost", "lan", "cloud", "esp32_hardware")

HORIZON_SECONDS = 15 * 60
DEFAULT_MATCH_TOLERANCE_SECONDS = 5.0
TEMP_TOLERANCE_C = 0.2
HUM_TOLERANCE_PCT = 1.0
OFFICIAL_MODEL_VERSION = "nlinear_v1"
OFFICIAL_MODEL_NAME = "NLinear"
OFFICIAL_PARAM_COUNT = 62
OFFICIAL_MODEL_BYTES = 3104

TIME_RANGE_SECONDS = {
    "30m": 30 * 60,
    "1h": 60 * 60,
    "6h": 6 * 3600,
    "12h": 12 * 3600,
    "24h": 24 * 3600,
    "7d": 7 * 86400,
}

DEFAULT_DEVICE_NAMES = {
    "fan": "Quạt",
    "ac": "Điều hòa",
    "lamp": "Đèn",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_iso_timestamp(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt.year < 2020:
            return None
        return dt
    except ValueError:
        return None


def compute_forecast_target_iso(inference_ts: Optional[str]) -> Optional[str]:
    dt = parse_iso_timestamp(inference_ts)
    if dt is None:
        return None
    return (dt + timedelta(seconds=HORIZON_SECONDS)).isoformat(timespec="seconds")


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


def _table_columns(conn: sqlite3.Connection, table_name: str) -> Dict[str, sqlite3.Row]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"]: row for row in rows}


def _round_opt(value: Optional[float], digits: int = 2) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), digits)


def _int_opt(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    return int(value)


def _percentile(sorted_vals: List[float], q: float) -> Optional[float]:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _migrate_sensor_readings_if_needed(conn: sqlite3.Connection) -> None:
    """Safely migrate sensor_readings without losing or altering existing rows."""
    col_info = _table_columns(conn, "sensor_readings")
    if not col_info:
        return

    needed_cols = {
        "lux": "REAL",
        "boot_id": "TEXT",
        "inference_id": "INTEGER",
        "inference_timestamp": "TEXT",
        "forecast_target_at": "TEXT",
        "time_synced": "INTEGER",
        "ai_samples": "INTEGER",
        "ai_status": "TEXT",
        "ai_error_message": "TEXT",
        "invoke_us": "REAL",
        "inference_time_ms": "REAL",
        "failed_inferences": "INTEGER",
        "model_name": "TEXT",
        "model_type": "TEXT",
        "model_version": "TEXT",
        "parameter_count": "INTEGER",
        "model_size_bytes": "INTEGER",
        "model_size_kb": "REAL",
        "arena_allocated_bytes": "INTEGER",
        "arena_used_bytes": "INTEGER",
        "free_heap_bytes": "INTEGER",
        "min_free_heap_bytes": "INTEGER",
        "flash_sketch_bytes": "INTEGER",
        "flash_free_bytes": "INTEGER",
        "cpu_freq_mhz": "INTEGER",
        "wifi_rssi_dbm": "INTEGER",
        "uptime_sec": "INTEGER",
        "free_ram_kb": "REAL",
        "inference_ram_kb": "REAL",
        "operating_mode": "TEXT DEFAULT 'manual'",
        "fan_reason": "TEXT",
        "ac_reason": "TEXT",
        "lamp_reason": "TEXT",
        "sensor_sht30_ok": "INTEGER NOT NULL DEFAULT 1",
        "sensor_bh1750_ok": "INTEGER NOT NULL DEFAULT 1",
        "is_simulated": "INTEGER NOT NULL DEFAULT 0",
    }

    temp_notnull = bool(col_info["temperature"]["notnull"]) if "temperature" in col_info else False
    hum_notnull = bool(col_info["humidity"]["notnull"]) if "humidity" in col_info else False

    if not temp_notnull and not hum_notnull:
        for col, col_type in needed_cols.items():
            if col not in col_info:
                conn.execute(f"ALTER TABLE sensor_readings ADD COLUMN {col} {col_type}")
        return

    count_before = conn.execute("SELECT COUNT(*) FROM sensor_readings").fetchone()[0]
    existing_cols = list(col_info.keys())

    conn.execute("ALTER TABLE sensor_readings RENAME TO sensor_readings_legacy")
    conn.execute(
        """
        CREATE TABLE sensor_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL DEFAULT 'esp32-s3-01',
            boot_id TEXT,
            inference_id INTEGER,
            inference_timestamp TEXT,
            time_synced INTEGER,
            temperature REAL,
            humidity REAL,
            lux REAL,
            pred_temp_15m REAL,
            pred_humidity_15m REAL,
            forecast_target_at TEXT,
            ai_label TEXT,
            ai_status TEXT,
            ai_error_message TEXT,
            ai_samples INTEGER,
            invoke_us REAL,
            inference_time_ms REAL,
            failed_inferences INTEGER,
            model_name TEXT,
            model_type TEXT,
            model_version TEXT,
            parameter_count INTEGER,
            model_size_bytes INTEGER,
            model_size_kb REAL,
            arena_allocated_bytes INTEGER,
            arena_used_bytes INTEGER,
            free_heap_bytes INTEGER,
            min_free_heap_bytes INTEGER,
            flash_sketch_bytes INTEGER,
            flash_free_bytes INTEGER,
            cpu_freq_mhz INTEGER,
            wifi_rssi_dbm INTEGER,
            uptime_sec INTEGER,
            free_ram_kb REAL,
            inference_ram_kb REAL,
            fan_state INTEGER NOT NULL DEFAULT 0,
            ac_state INTEGER NOT NULL DEFAULT 0,
            lamp_state INTEGER NOT NULL DEFAULT 0,
            operating_mode TEXT DEFAULT 'manual',
            fan_reason TEXT,
            ac_reason TEXT,
            lamp_reason TEXT,
            sensor_sht30_ok INTEGER NOT NULL DEFAULT 1,
            sensor_bh1750_ok INTEGER NOT NULL DEFAULT 1,
            is_simulated INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    new_col_names = set(_table_columns(conn, "sensor_readings").keys())
    common_cols = [c for c in existing_cols if c in new_col_names]
    cols_csv = ", ".join(common_cols)
    conn.execute(f"INSERT INTO sensor_readings ({cols_csv}) SELECT {cols_csv} FROM sensor_readings_legacy")

    count_after = conn.execute("SELECT COUNT(*) FROM sensor_readings").fetchone()[0]
    if count_after != count_before:
        raise RuntimeError(f"Migration row mismatch: {count_after} != {count_before}")

    conn.execute("DROP TABLE sensor_readings_legacy")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sensor_readings_created_at ON sensor_readings(created_at DESC)"
    )


def _migrate_other_tables(conn: sqlite3.Connection) -> None:
    ds_cols = _table_columns(conn, "device_states")
    had_requested = "requested_state" in ds_cols
    for col, col_type in {
        "requested_state": "INTEGER NOT NULL DEFAULT 0",
        "actual_state": "INTEGER",
        "pending": "INTEGER NOT NULL DEFAULT 0",
        "last_reason": "TEXT NOT NULL DEFAULT ''",
        "last_switched_at": "TEXT",
        "last_confirmed_at": "TEXT",
    }.items():
        if col not in ds_cols:
            conn.execute(f"ALTER TABLE device_states ADD COLUMN {col} {col_type}")
    if not had_requested:
        conn.execute(
            "UPDATE device_states SET requested_state = state, actual_state = state, last_switched_at = updated_at"
        )

    dl_cols = _table_columns(conn, "device_logs")
    for col, col_type in {
        "reason": "TEXT NOT NULL DEFAULT ''",
        "operating_mode": "TEXT NOT NULL DEFAULT 'manual'",
    }.items():
        if col not in dl_cols:
            conn.execute(f"ALTER TABLE device_logs ADD COLUMN {col} {col_type}")

    ss_cols = _table_columns(conn, "system_settings")
    if ss_cols and "eval_match_tolerance_sec" not in ss_cols:
        conn.execute(
            "ALTER TABLE system_settings ADD COLUMN eval_match_tolerance_sec REAL NOT NULL DEFAULT 5.0"
        )


def _backfill_legacy_predictions(conn: sqlite3.Connection) -> None:
    """Backfill any existing non-null historical forecasts into ai_predictions deduplicated."""
    existing_preds = conn.execute("SELECT COUNT(*) FROM ai_predictions").fetchone()[0]
    if existing_preds > 0:
        return
    rows = conn.execute(
        """
        SELECT * FROM sensor_readings
        WHERE pred_temp_15m IS NOT NULL OR pred_humidity_15m IS NOT NULL
        ORDER BY id ASC
        """
    ).fetchall()
    if not rows:
        return

    last_sig = None
    seq = 0
    for r in rows:
        keys = r.keys()
        status = r["ai_status"] or "success"
        if status in ("initializing", "error"):
            continue
        sig = (
            r["device_id"],
            r["model_version"],
            r["pred_temp_15m"],
            r["pred_humidity_15m"],
            r["inference_time_ms"],
        )
        if sig == last_sig:
            continue
        last_sig = sig
        seq += 1
        inf_ts = r["created_at"]
        dt = parse_iso_timestamp(inf_ts)
        target_ts = (
            r["forecast_target_at"]
            if ("forecast_target_at" in keys and r["forecast_target_at"])
            else compute_forecast_target_iso(inf_ts)
        )
        mver = r["model_version"] or "legacy"
        mname = "NLinear + MLP" if "mlp" in mver.lower() else "NLinear"
        conn.execute(
            """
            INSERT OR IGNORE INTO ai_predictions (
                device_id, boot_id, inference_id,
                inference_timestamp, forecast_target_at, time_synced,
                pred_temp_15m, pred_humidity_15m,
                ai_status, ai_samples, invoke_us, inference_time_ms,
                model_name, model_type, model_version,
                is_simulated, created_at
            )
            VALUES (?, 'legacy-backfill', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["device_id"],
                seq,
                inf_ts if dt else None,
                target_ts if dt else None,
                1 if dt else 0,
                r["pred_temp_15m"],
                r["pred_humidity_15m"],
                status,
                r["ai_samples"] if "ai_samples" in keys else None,
                (r["inference_time_ms"] * 1000.0) if r["inference_time_ms"] is not None else None,
                r["inference_time_ms"],
                mname,
                r["model_type"] or "INT8",
                mver,
                r["is_simulated"],
                r["created_at"],
            ),
        )


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL DEFAULT 'esp32-s3-01',
                boot_id TEXT,
                inference_id INTEGER,
                inference_timestamp TEXT,
                time_synced INTEGER,
                temperature REAL,
                humidity REAL,
                lux REAL,
                pred_temp_15m REAL,
                pred_humidity_15m REAL,
                forecast_target_at TEXT,
                ai_label TEXT,
                ai_status TEXT,
                ai_error_message TEXT,
                ai_samples INTEGER,
                invoke_us REAL,
                inference_time_ms REAL,
                failed_inferences INTEGER,
                model_name TEXT,
                model_type TEXT,
                model_version TEXT,
                parameter_count INTEGER,
                model_size_bytes INTEGER,
                model_size_kb REAL,
                arena_allocated_bytes INTEGER,
                arena_used_bytes INTEGER,
                free_heap_bytes INTEGER,
                min_free_heap_bytes INTEGER,
                flash_sketch_bytes INTEGER,
                flash_free_bytes INTEGER,
                cpu_freq_mhz INTEGER,
                wifi_rssi_dbm INTEGER,
                uptime_sec INTEGER,
                free_ram_kb REAL,
                inference_ram_kb REAL,
                fan_state INTEGER NOT NULL DEFAULT 0,
                ac_state INTEGER NOT NULL DEFAULT 0,
                lamp_state INTEGER NOT NULL DEFAULT 0,
                operating_mode TEXT DEFAULT 'manual',
                fan_reason TEXT,
                ac_reason TEXT,
                lamp_reason TEXT,
                sensor_sht30_ok INTEGER NOT NULL DEFAULT 1,
                sensor_bh1750_ok INTEGER NOT NULL DEFAULT 1,
                is_simulated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_sensor_readings_created_at
                ON sensor_readings(created_at DESC);

            CREATE TABLE IF NOT EXISTS ai_predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                boot_id TEXT NOT NULL,
                inference_id INTEGER NOT NULL,
                inference_timestamp TEXT,
                forecast_target_at TEXT,
                time_synced INTEGER NOT NULL DEFAULT 0,
                pred_temp_15m REAL,
                pred_humidity_15m REAL,
                ai_status TEXT NOT NULL DEFAULT 'success',
                ai_error_message TEXT,
                ai_samples INTEGER,
                invoke_us REAL,
                inference_time_ms REAL,
                model_name TEXT NOT NULL DEFAULT 'NLinear',
                model_type TEXT NOT NULL DEFAULT 'INT8',
                model_version TEXT NOT NULL DEFAULT 'nlinear_v1',
                parameter_count INTEGER,
                model_size_bytes INTEGER,
                arena_allocated_bytes INTEGER,
                arena_used_bytes INTEGER,
                is_simulated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(device_id, boot_id, inference_id)
            );

            CREATE INDEX IF NOT EXISTS idx_ai_predictions_target
                ON ai_predictions(forecast_target_at);

            CREATE INDEX IF NOT EXISTS idx_ai_predictions_model_created
                ON ai_predictions(model_version, created_at DESC);

            CREATE TABLE IF NOT EXISTS device_states (
                device_name TEXT PRIMARY KEY,
                state INTEGER NOT NULL DEFAULT 0,
                requested_state INTEGER NOT NULL DEFAULT 0,
                actual_state INTEGER,
                pending INTEGER NOT NULL DEFAULT 0,
                last_reason TEXT NOT NULL DEFAULT '',
                last_switched_at TEXT,
                last_confirmed_at TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS device_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_name TEXT NOT NULL,
                state INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'web',
                note TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT '',
                operating_mode TEXT NOT NULL DEFAULT 'manual',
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

            CREATE TABLE IF NOT EXISTS benchmark_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                env_type TEXT NOT NULL,
                model_version TEXT NOT NULL DEFAULT 'nlinear_v1',
                sample_count INTEGER NOT NULL,
                invoke_mean_ms REAL,
                invoke_median_ms REAL,
                invoke_p95_ms REAL,
                invoke_min_ms REAL,
                invoke_max_ms REAL,
                pipeline_mean_ms REAL,
                pipeline_median_ms REAL,
                pipeline_p95_ms REAL,
                prepost_mean_ms REAL,
                http_mean_ms REAL,
                http_median_ms REAL,
                http_p95_ms REAL,
                transport_overhead_mean_ms REAL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS system_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                operating_mode TEXT NOT NULL DEFAULT 'auto',
                fan_temp_on REAL NOT NULL DEFAULT 28.0,
                fan_temp_off REAL NOT NULL DEFAULT 27.0,
                fan_hum_on REAL NOT NULL DEFAULT 75.0,
                fan_hum_off REAL NOT NULL DEFAULT 70.0,
                ac_temp_on REAL NOT NULL DEFAULT 30.0,
                ac_temp_off REAL NOT NULL DEFAULT 28.0,
                lamp_lux_on REAL NOT NULL DEFAULT 100.0,
                lamp_lux_off REAL NOT NULL DEFAULT 200.0,
                eval_match_tolerance_sec REAL NOT NULL DEFAULT 5.0,
                device_names_json TEXT NOT NULL DEFAULT '{"fan": "Quạt", "ac": "Điều hòa", "lamp": "Đèn"}',
                theme TEXT NOT NULL DEFAULT 'light',
                config_version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            """
        )

        _migrate_sensor_readings_if_needed(conn)
        _migrate_other_tables(conn)
        _backfill_legacy_predictions(conn)

        now = utc_now_iso()
        for dev in VALID_DEVICES:
            conn.execute(
                """
                INSERT OR IGNORE INTO device_states (
                    device_name, state, requested_state, actual_state, pending,
                    last_reason, last_switched_at, updated_at
                )
                VALUES (?, 0, 0, NULL, 0, '', ?, ?)
                """,
                (dev, now, now),
            )

        conn.execute(
            """
            INSERT OR IGNORE INTO system_settings (
                id, operating_mode,
                fan_temp_on, fan_temp_off, fan_hum_on, fan_hum_off,
                ac_temp_on, ac_temp_off, lamp_lux_on, lamp_lux_off,
                eval_match_tolerance_sec, device_names_json, theme, config_version, updated_at
            )
            VALUES (1, 'auto', 28.0, 27.0, 75.0, 70.0, 30.0, 28.0, 100.0, 200.0, 5.0, ?, 'light', 1, ?)
            """,
            (json.dumps(DEFAULT_DEVICE_NAMES, ensure_ascii=False), now),
        )


def _row_to_settings(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    try:
        names = json.loads(row["device_names_json"] or "{}")
    except json.JSONDecodeError:
        names = {}
    device_names = {
        "fan": str(names.get("fan") or DEFAULT_DEVICE_NAMES["fan"]),
        "ac": str(names.get("ac") or DEFAULT_DEVICE_NAMES["ac"]),
        "lamp": str(names.get("lamp") or DEFAULT_DEVICE_NAMES["lamp"]),
    }
    tol_sec = (
        float(row["eval_match_tolerance_sec"])
        if ("eval_match_tolerance_sec" in keys and row["eval_match_tolerance_sec"] is not None)
        else DEFAULT_MATCH_TOLERANCE_SECONDS
    )
    return {
        "operating_mode": row["operating_mode"] if row["operating_mode"] in VALID_MODES else "auto",
        "fan_temp_on": float(row["fan_temp_on"]),
        "fan_temp_off": float(row["fan_temp_off"]),
        "fan_hum_on": float(row["fan_hum_on"]),
        "fan_hum_off": float(row["fan_hum_off"]),
        "ac_temp_on": float(row["ac_temp_on"]),
        "ac_temp_off": float(row["ac_temp_off"]),
        "lamp_lux_on": float(row["lamp_lux_on"]),
        "lamp_lux_off": float(row["lamp_lux_off"]),
        "eval_match_tolerance_sec": tol_sec,
        "device_names": device_names,
        "theme": row["theme"] if row["theme"] in VALID_THEMES else "light",
        "config_version": int(row["config_version"]),
        "updated_at": row["updated_at"],
    }


def get_system_settings() -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM system_settings WHERE id = 1").fetchone()
    if row is None:
        init_db()
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM system_settings WHERE id = 1").fetchone()
    return _row_to_settings(row)


def update_system_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    current = get_system_settings()
    merged = dict(current)

    for key in (
        "fan_temp_on",
        "fan_temp_off",
        "fan_hum_on",
        "fan_hum_off",
        "ac_temp_on",
        "ac_temp_off",
        "lamp_lux_on",
        "lamp_lux_off",
        "eval_match_tolerance_sec",
    ):
        if key in updates and updates[key] is not None:
            merged[key] = round(float(updates[key]), 2)

    if merged["eval_match_tolerance_sec"] <= 0 or merged["eval_match_tolerance_sec"] > 600:
        raise ValueError("Dung sai khớp mốc thời gian phải nằm trong khoảng (0, 600] giây.")

    if "operating_mode" in updates and updates["operating_mode"] is not None:
        mode = str(updates["operating_mode"]).strip().lower()
        if mode not in VALID_MODES:
            raise ValueError(f"Chế độ vận hành không hợp lệ: {updates['operating_mode']}")
        merged["operating_mode"] = mode

    if "theme" in updates and updates["theme"] is not None:
        theme = str(updates["theme"]).strip().lower()
        if theme not in VALID_THEMES:
            raise ValueError(f"Giao diện không hợp lệ: {updates['theme']}")
        merged["theme"] = theme

    if "device_names" in updates and updates["device_names"] is not None:
        dn = updates["device_names"]
        names = dict(current["device_names"])
        for dev in VALID_DEVICES:
            val = str(dn.get(dev, "")).strip()
            if val:
                names[dev] = val[:40]
        merged["device_names"] = names

    if merged["fan_temp_off"] >= merged["fan_temp_on"]:
        raise ValueError("Ngưỡng tắt quạt theo nhiệt độ phải nhỏ hơn ngưỡng bật quạt.")
    if merged["fan_hum_off"] >= merged["fan_hum_on"]:
        raise ValueError("Ngưỡng tắt quạt theo độ ẩm phải nhỏ hơn ngưỡng bật quạt.")
    if merged["ac_temp_off"] >= merged["ac_temp_on"]:
        raise ValueError("Ngưỡng tắt điều hòa phải nhỏ hơn ngưỡng bật điều hòa.")
    if merged["lamp_lux_on"] >= merged["lamp_lux_off"]:
        raise ValueError("Ngưỡng bật đèn (lux thấp) phải nhỏ hơn ngưỡng tắt đèn (lux cao).")

    now = utc_now_iso()
    next_version = int(current["config_version"]) + 1
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE system_settings SET
                operating_mode = ?,
                fan_temp_on = ?,
                fan_temp_off = ?,
                fan_hum_on = ?,
                fan_hum_off = ?,
                ac_temp_on = ?,
                ac_temp_off = ?,
                lamp_lux_on = ?,
                lamp_lux_off = ?,
                eval_match_tolerance_sec = ?,
                device_names_json = ?,
                theme = ?,
                config_version = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                merged["operating_mode"],
                merged["fan_temp_on"],
                merged["fan_temp_off"],
                merged["fan_hum_on"],
                merged["fan_hum_off"],
                merged["ac_temp_on"],
                merged["ac_temp_off"],
                merged["lamp_lux_on"],
                merged["lamp_lux_off"],
                merged["eval_match_tolerance_sec"],
                json.dumps(merged["device_names"], ensure_ascii=False),
                merged["theme"],
                next_version,
                now,
            ),
        )
    return get_system_settings()


def upsert_unique_prediction(
    device_id: str,
    boot_id: Optional[str],
    inference_id: Optional[int],
    inference_timestamp: Optional[str],
    forecast_target_at: Optional[str],
    time_synced: Optional[bool],
    pred_temp_15m: Optional[float],
    pred_humidity_15m: Optional[float],
    ai_status: Optional[str],
    ai_error_message: Optional[str],
    ai_samples: Optional[int],
    invoke_us: Optional[float],
    inference_time_ms: Optional[float],
    model_name: Optional[str],
    model_type: Optional[str],
    model_version: Optional[str],
    parameter_count: Optional[int],
    model_size_bytes: Optional[int],
    arena_allocated_bytes: Optional[int],
    arena_used_bytes: Optional[int],
    is_simulated: bool = False,
    received_at: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """
    Idempotently store a unique AI prediction keyed by (device_id, boot_id, inference_id).
    Returns (stored_prediction_dict, was_inserted_new).
    Never recalculates inference_timestamp or forecast_target_at on retransmissions!
    """
    norm_status = (ai_status or "").strip().lower()
    if norm_status != "success" or (pred_temp_15m is None and pred_humidity_15m is None):
        return None, False

    now = received_at or utc_now_iso()
    eff_boot = (boot_id or "").strip()
    eff_inf_id = inference_id

    if not eff_boot or eff_inf_id is None or eff_inf_id < 1:
        # Legacy/manual caller without explicit boot_id/inference_id: create one-off entry
        eff_boot = eff_boot or "untracked"
        with get_conn() as conn:
            mx = conn.execute(
                "SELECT COALESCE(MAX(inference_id), 0) FROM ai_predictions WHERE device_id = ? AND boot_id = ?",
                (device_id, eff_boot),
            ).fetchone()[0]
        eff_inf_id = int(mx) + 1

    # Determine timestamp reliability strictly
    parsed_inf_dt = parse_iso_timestamp(inference_timestamp)
    if time_synced is False:
        synced_int = 0
        locked_inf_ts = None
        locked_target_ts = None
    elif parsed_inf_dt is not None:
        synced_int = 1
        locked_inf_ts = parsed_inf_dt.isoformat(timespec="seconds")
        parsed_target = parse_iso_timestamp(forecast_target_at)
        locked_target_ts = (
            parsed_target.isoformat(timespec="seconds")
            if parsed_target is not None
            else compute_forecast_target_iso(locked_inf_ts)
        )
    else:
        # Unsynchronized / missing inference_timestamp -> mark unsynced explicitly
        synced_int = 0
        locked_inf_ts = None
        locked_target_ts = None

    eff_ms = inference_time_ms
    eff_us = invoke_us
    if eff_us is None and eff_ms is not None:
        eff_us = float(eff_ms) * 1000.0
    elif eff_ms is None and eff_us is not None:
        eff_ms = float(eff_us) / 1000.0

    mver = (model_version or OFFICIAL_MODEL_VERSION).strip()
    mtype = (model_type or "INT8").strip().upper()
    if mtype not in VALID_MODEL_TYPES:
        mtype = "INT8"
    mname = (model_name or ("NLinear + MLP" if "mlp" in mver.lower() else OFFICIAL_MODEL_NAME)).strip()

    with get_conn() as conn:
        existing = conn.execute(
            """
            SELECT * FROM ai_predictions
            WHERE device_id = ? AND boot_id = ? AND inference_id = ?
            """,
            (device_id, eff_boot, int(eff_inf_id)),
        ).fetchone()

        if existing is not None:
            return row_to_prediction(existing), False

        cur = conn.execute(
            """
            INSERT OR IGNORE INTO ai_predictions (
                device_id, boot_id, inference_id,
                inference_timestamp, forecast_target_at, time_synced,
                pred_temp_15m, pred_humidity_15m,
                ai_status, ai_error_message, ai_samples,
                invoke_us, inference_time_ms,
                model_name, model_type, model_version,
                parameter_count, model_size_bytes,
                arena_allocated_bytes, arena_used_bytes,
                is_simulated, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                device_id,
                eff_boot,
                int(eff_inf_id),
                locked_inf_ts,
                locked_target_ts,
                synced_int,
                _round_opt(pred_temp_15m, 2),
                _round_opt(pred_humidity_15m, 2),
                "success",
                ai_error_message,
                _int_opt(ai_samples),
                _round_opt(eff_us, 1),
                _round_opt(eff_ms, 4),
                mname,
                mtype,
                mver,
                _int_opt(parameter_count),
                _int_opt(model_size_bytes),
                _int_opt(arena_allocated_bytes),
                _int_opt(arena_used_bytes),
                1 if is_simulated else 0,
                now,
            ),
        )
        inserted = cur.rowcount > 0
        row = conn.execute(
            """
            SELECT * FROM ai_predictions
            WHERE device_id = ? AND boot_id = ? AND inference_id = ?
            """,
            (device_id, eff_boot, int(eff_inf_id)),
        ).fetchone()
    return (row_to_prediction(row) if row else None), inserted


def row_to_prediction(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "device_id": row["device_id"],
        "boot_id": row["boot_id"],
        "inference_id": row["inference_id"],
        "inference_timestamp": row["inference_timestamp"],
        "forecast_target_at": row["forecast_target_at"],
        "time_synced": bool(row["time_synced"]),
        "pred_temp_15m": row["pred_temp_15m"],
        "pred_humidity_15m": row["pred_humidity_15m"],
        "ai_status": row["ai_status"],
        "ai_error_message": row["ai_error_message"],
        "ai_samples": row["ai_samples"],
        "invoke_us": row["invoke_us"],
        "inference_time_ms": row["inference_time_ms"],
        "model_name": row["model_name"],
        "model_type": row["model_type"],
        "model_version": row["model_version"],
        "parameter_count": row["parameter_count"],
        "model_size_bytes": row["model_size_bytes"],
        "arena_allocated_bytes": row["arena_allocated_bytes"],
        "arena_used_bytes": row["arena_used_bytes"],
        "is_simulated": bool(row["is_simulated"]),
        "created_at": row["created_at"],
    }


def get_unique_predictions(
    limit: int = 200,
    model_version: Optional[str] = None,
    time_range: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 5000))
    clauses = []
    params: List[Any] = []
    if not include_simulated:
        clauses.append("is_simulated = 0")
    if model_version and model_version.lower() != "all":
        clauses.append("model_version = ?")
        params.append(model_version)
    if date_from:
        clauses.append("COALESCE(inference_timestamp, created_at) >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("COALESCE(inference_timestamp, created_at) <= ?")
        params.append(date_to)

    cutoff_dt: Optional[datetime] = None
    if time_range and time_range in TIME_RANGE_SECONDS:
        cutoff_dt = datetime.now(timezone.utc) - timedelta(seconds=TIME_RANGE_SECONDS[time_range])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    fetch_limit = limit if cutoff_dt is None else max(limit, 5000)
    params.append(fetch_limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM ai_predictions {where_sql} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()

    items = [row_to_prediction(r) for r in rows]
    if cutoff_dt is not None:
        filtered = []
        for p in items:
            dt = parse_iso_timestamp(p["inference_timestamp"] or p["created_at"])
            if dt is not None and dt.astimezone(timezone.utc) >= cutoff_dt:
                filtered.append(p)
        items = filtered[:limit]
    return items


def evaluate_auto_rules(
    settings: Dict[str, Any],
    prev_states: Dict[str, bool],
    pred_temp: Optional[float],
    pred_hum: Optional[float],
    light_lux: Optional[float],
    ai_valid: bool,
    sht30_ok: bool = True,
    bh1750_ok: bool = True,
    ai_samples: Optional[int] = None,
) -> Tuple[Dict[str, bool], Dict[str, str]]:
    new_states = dict(prev_states)
    reasons: Dict[str, str] = {}

    if ai_valid and pred_temp is not None and pred_hum is not None:
        if pred_temp >= settings["fan_temp_on"] and pred_hum >= settings["fan_hum_on"]:
            new_states["fan"] = True
            reasons["fan"] = f"Quạt bật vì dự báo đạt {pred_temp:.1f}°C và {pred_hum:.1f}%RH"
        elif pred_temp >= settings["fan_temp_on"]:
            new_states["fan"] = True
            reasons["fan"] = (
                f"Quạt bật vì nhiệt độ dự báo đạt {pred_temp:.1f}°C (≥ {settings['fan_temp_on']:g}°C)"
            )
        elif pred_hum >= settings["fan_hum_on"]:
            new_states["fan"] = True
            reasons["fan"] = (
                f"Quạt bật vì độ ẩm dự báo đạt {pred_hum:.1f}%RH (≥ {settings['fan_hum_on']:g}%RH)"
            )
        elif pred_temp <= settings["fan_temp_off"] and pred_hum <= settings["fan_hum_off"]:
            new_states["fan"] = False
            reasons["fan"] = (
                f"Quạt tắt vì dự báo giảm còn {pred_temp:.1f}°C (≤ {settings['fan_temp_off']:g}°C) "
                f"và {pred_hum:.1f}%RH (≤ {settings['fan_hum_off']:g}%RH)"
            )
        else:
            state_txt = "BẬT" if prev_states["fan"] else "TẮT"
            reasons["fan"] = (
                f"Giữ trạng thái Quạt ({state_txt}) trong vùng trễ ({pred_temp:.1f}°C, {pred_hum:.1f}%RH)"
            )

        if pred_temp >= settings["ac_temp_on"]:
            new_states["ac"] = True
            reasons["ac"] = (
                f"Điều hòa bật vì nhiệt độ dự báo đạt {pred_temp:.1f}°C (≥ {settings['ac_temp_on']:g}°C)"
            )
        elif pred_temp <= settings["ac_temp_off"]:
            new_states["ac"] = False
            reasons["ac"] = (
                f"Điều hòa tắt vì nhiệt độ dự báo giảm còn {pred_temp:.1f}°C (≤ {settings['ac_temp_off']:g}°C)"
            )
        else:
            state_txt = "BẬT" if prev_states["ac"] else "TẮT"
            reasons["ac"] = (
                f"Giữ trạng thái Điều hòa ({state_txt}) trong vùng trễ ({pred_temp:.1f}°C)"
            )
    else:
        if not sht30_ok:
            fallback_msg = "Lỗi SHT31 — giữ nguyên trạng thái an toàn"
        elif ai_samples is not None and ai_samples < 30:
            fallback_msg = f"AI đang thu thập ({ai_samples}/30 mẫu) — giữ nguyên trạng thái"
        else:
            fallback_msg = "Chưa có dự báo AI hợp lệ — giữ nguyên trạng thái"
        reasons["fan"] = fallback_msg
        reasons["ac"] = fallback_msg

    if bh1750_ok and light_lux is not None:
        if light_lux <= settings["lamp_lux_on"]:
            new_states["lamp"] = True
            reasons["lamp"] = (
                f"Đèn bật vì ánh sáng giảm xuống {light_lux:.0f} lux (≤ {settings['lamp_lux_on']:g} lux)"
            )
        elif light_lux >= settings["lamp_lux_off"]:
            new_states["lamp"] = False
            reasons["lamp"] = (
                f"Đèn tắt vì ánh sáng đạt {light_lux:.0f} lux (≥ {settings['lamp_lux_off']:g} lux)"
            )
        else:
            state_txt = "BẬT" if prev_states["lamp"] else "TẮT"
            reasons["lamp"] = (
                f"Giữ trạng thái Đèn ({state_txt}) trong vùng trễ ({light_lux:.0f} lux)"
            )
    else:
        reasons["lamp"] = "Cảm biến BH1750 không khả dụng — giữ nguyên trạng thái Đèn"

    return new_states, reasons


def get_device_states() -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM device_states").fetchall()
    states = {"fan": False, "ac": False, "lamp": False}
    updated_at: Dict[str, Optional[str]] = {}
    details: Dict[str, Dict[str, Any]] = {
        dev: {
            "requested_state": False,
            "actual_state": None,
            "effective_state": False,
            "pending": False,
            "last_reason": "",
            "last_switched_at": None,
            "last_confirmed_at": None,
            "updated_at": None,
        }
        for dev in VALID_DEVICES
    }
    for row in rows:
        name = row["device_name"]
        if name in states:
            req = bool(row["requested_state"]) if row["requested_state"] is not None else bool(row["state"])
            act = None if row["actual_state"] is None else bool(row["actual_state"])
            eff = act if act is not None else req
            states[name] = req
            updated_at[name] = row["updated_at"]
            details[name] = {
                "requested_state": req,
                "actual_state": act,
                "effective_state": eff,
                "pending": bool(row["pending"]),
                "last_reason": row["last_reason"] or "",
                "last_switched_at": row["last_switched_at"],
                "last_confirmed_at": row["last_confirmed_at"],
                "updated_at": row["updated_at"],
            }
    return {"states": states, "updated_at": updated_at, "details": details}


def set_device_state(
    device_name: str,
    state: bool,
    source: str = "web",
    note: str = "",
    reason: str = "",
    operating_mode: str = "manual",
    confirmed: Optional[bool] = None,
) -> Dict[str, Any]:
    dev = device_name.lower().strip()
    if dev not in VALID_DEVICES:
        raise ValueError(f"Thiết bị không hợp lệ: {device_name}")

    now = utc_now_iso()
    state_int = 1 if state else 0
    is_confirmed = (source == "esp32") if confirmed is None else bool(confirmed)

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM device_states WHERE device_name = ?", (dev,)
        ).fetchone()
        prev_actual = existing["actual_state"] if existing else None
        actual_val = state_int if is_confirmed else prev_actual
        pending_val = 0 if is_confirmed else 1
        confirmed_at = now if is_confirmed else (existing["last_confirmed_at"] if existing else None)
        reason_text = reason.strip() or note.strip()

        conn.execute(
            """
            INSERT INTO device_states (
                device_name, state, requested_state, actual_state, pending,
                last_reason, last_switched_at, last_confirmed_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(device_name) DO UPDATE SET
                state = excluded.state,
                requested_state = excluded.requested_state,
                actual_state = excluded.actual_state,
                pending = excluded.pending,
                last_reason = excluded.last_reason,
                last_switched_at = excluded.last_switched_at,
                last_confirmed_at = excluded.last_confirmed_at,
                updated_at = excluded.updated_at
            """,
            (dev, state_int, state_int, actual_val, pending_val, reason_text, now, confirmed_at, now),
        )
        conn.execute(
            """
            INSERT INTO device_logs (
                device_name, state, source, note, reason, operating_mode, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (dev, state_int, source, note, reason_text, operating_mode, now),
        )
    return get_device_states()


def sync_reported_devices(
    reported_devices: Optional[Dict[str, bool]],
    operating_mode: str,
    decision_reasons: Optional[Dict[str, str]] = None,
    source: str = "esp32",
) -> Dict[str, Any]:
    if not reported_devices:
        return get_device_states()

    now = utc_now_iso()
    reasons = decision_reasons or {}
    with get_conn() as conn:
        for dev in VALID_DEVICES:
            if dev not in reported_devices or reported_devices[dev] is None:
                continue
            act_int = 1 if bool(reported_devices[dev]) else 0
            row = conn.execute("SELECT * FROM device_states WHERE device_name = ?", (dev,)).fetchone()
            prev_actual = row["actual_state"] if row else None
            prev_req = row["requested_state"] if (row and row["requested_state"] is not None) else 0
            reason_text = str(reasons.get(dev) or (row["last_reason"] if row else "") or "").strip()

            if operating_mode == "auto":
                changed = (prev_actual is None) or (int(prev_actual) != act_int) or (int(prev_req) != act_int)
                switched_at = now if changed else (row["last_switched_at"] if row else now)
                conn.execute(
                    """
                    UPDATE device_states SET
                        state = ?, requested_state = ?, actual_state = ?, pending = 0,
                        last_reason = ?, last_switched_at = ?, last_confirmed_at = ?, updated_at = ?
                    WHERE device_name = ?
                    """,
                    (act_int, act_int, act_int, reason_text, switched_at, now, now, dev),
                )
                if changed:
                    conn.execute(
                        """
                        INSERT INTO device_logs (
                            device_name, state, source, note, reason, operating_mode, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, 'auto', ?)
                        """,
                        (
                            dev,
                            act_int,
                            source,
                            reason_text or f"Tự động {'BẬT' if act_int else 'TẮT'} {dev.upper()}",
                            reason_text,
                            now,
                        ),
                    )
            else:
                pending_val = 0 if int(prev_req) == act_int else 1
                conn.execute(
                    """
                    UPDATE device_states SET
                        actual_state = ?, pending = ?, last_confirmed_at = ?, updated_at = ?
                    WHERE device_name = ?
                    """,
                    (act_int, pending_val, now, now, dev),
                )
    return get_device_states()


def insert_sensor_reading(
    device_id: str,
    temperature: Optional[float],
    humidity: Optional[float],
    boot_id: Optional[str] = None,
    inference_id: Optional[int] = None,
    inference_timestamp: Optional[str] = None,
    time_synced: Optional[bool] = None,
    pred_temp_15m: Optional[float] = None,
    pred_humidity_15m: Optional[float] = None,
    ai_label: Optional[str] = None,
    ai_status: Optional[str] = None,
    ai_error_message: Optional[str] = None,
    ai_samples: Optional[int] = None,
    invoke_us: Optional[float] = None,
    inference_time_ms: Optional[float] = None,
    failed_inferences: Optional[int] = None,
    model_name: Optional[str] = None,
    model_type: Optional[str] = None,
    model_version: Optional[str] = None,
    parameter_count: Optional[int] = None,
    model_size_bytes: Optional[int] = None,
    model_size_kb: Optional[float] = None,
    arena_allocated_bytes: Optional[int] = None,
    arena_used_bytes: Optional[int] = None,
    free_heap_bytes: Optional[int] = None,
    min_free_heap_bytes: Optional[int] = None,
    flash_sketch_bytes: Optional[int] = None,
    flash_free_bytes: Optional[int] = None,
    cpu_freq_mhz: Optional[int] = None,
    wifi_rssi_dbm: Optional[int] = None,
    uptime_sec: Optional[int] = None,
    free_ram_kb: Optional[float] = None,
    inference_ram_kb: Optional[float] = None,
    fan_state: Optional[bool] = None,
    ac_state: Optional[bool] = None,
    lamp_state: Optional[bool] = None,
    operating_mode: Optional[str] = None,
    fan_reason: Optional[str] = None,
    ac_reason: Optional[str] = None,
    lamp_reason: Optional[str] = None,
    sensor_sht30_ok: bool = True,
    sensor_bh1750_ok: bool = True,
    is_simulated: bool = False,
    created_at: Optional[str] = None,
    forecast_target_at: Optional[str] = None,
    lux: Optional[float] = None,
) -> Dict[str, Any]:
    dev_snapshot = get_device_states()
    current_devices = dev_snapshot["states"]
    details = dev_snapshot["details"]

    fan = current_devices["fan"] if fan_state is None else bool(fan_state)
    ac = current_devices["ac"] if ac_state is None else bool(ac_state)
    lamp = current_devices["lamp"] if lamp_state is None else bool(lamp_state)

    norm_model = model_type.strip().upper() if model_type else None
    if norm_model not in VALID_MODEL_TYPES:
        norm_model = None

    norm_status = ai_status.strip().lower() if ai_status else None
    if norm_status not in VALID_AI_STATUSES:
        norm_status = None

    norm_mode = (operating_mode or "manual").strip().lower()
    if norm_mode not in VALID_MODES:
        norm_mode = "manual"

    timestamp = created_at or utc_now_iso()

    eff_free_kb = free_ram_kb if free_ram_kb is not None else (
        float(free_heap_bytes) / 1024.0 if free_heap_bytes is not None else None
    )
    eff_inf_kb = inference_ram_kb if inference_ram_kb is not None else (
        float(arena_used_bytes) / 1024.0 if arena_used_bytes is not None else None
    )
    eff_size_kb = model_size_kb if model_size_kb is not None else (
        float(model_size_bytes) / 1024.0 if model_size_bytes is not None else None
    )

    fan_r = fan_reason if fan_reason is not None else details["fan"]["last_reason"]
    ac_r = ac_reason if ac_reason is not None else details["ac"]["last_reason"]
    lamp_r = lamp_reason if lamp_reason is not None else details["lamp"]["last_reason"]

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sensor_readings (
                device_id, boot_id, inference_id, inference_timestamp, time_synced,
                temperature, humidity, lux,
                pred_temp_15m, pred_humidity_15m, forecast_target_at,
                ai_label, ai_status, ai_error_message, ai_samples,
                invoke_us, inference_time_ms, failed_inferences,
                model_name, model_type, model_version,
                parameter_count, model_size_bytes, model_size_kb,
                arena_allocated_bytes, arena_used_bytes,
                free_heap_bytes, min_free_heap_bytes,
                flash_sketch_bytes, flash_free_bytes,
                cpu_freq_mhz, wifi_rssi_dbm, uptime_sec,
                free_ram_kb, inference_ram_kb,
                fan_state, ac_state, lamp_state,
                operating_mode, fan_reason, ac_reason, lamp_reason,
                sensor_sht30_ok, sensor_bh1750_ok,
                is_simulated, created_at
            )
            VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?,
                ?, ?,
                ?, ?,
                ?, ?, ?,
                ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?,
                ?, ?
            )
            """,
            (
                device_id,
                boot_id,
                _int_opt(inference_id),
                inference_timestamp,
                None if time_synced is None else (1 if time_synced else 0),
                _round_opt(temperature, 2),
                _round_opt(humidity, 2),
                _round_opt(lux, 2),
                _round_opt(pred_temp_15m, 2),
                _round_opt(pred_humidity_15m, 2),
                forecast_target_at,
                ai_label,
                norm_status,
                ai_error_message,
                _int_opt(ai_samples),
                _round_opt(invoke_us, 1),
                _round_opt(inference_time_ms, 4),
                _int_opt(failed_inferences),
                model_name,
                norm_model,
                model_version.strip() if model_version else None,
                _int_opt(parameter_count),
                _int_opt(model_size_bytes),
                _round_opt(eff_size_kb, 3),
                _int_opt(arena_allocated_bytes),
                _int_opt(arena_used_bytes),
                _int_opt(free_heap_bytes),
                _int_opt(min_free_heap_bytes),
                _int_opt(flash_sketch_bytes),
                _int_opt(flash_free_bytes),
                _int_opt(cpu_freq_mhz),
                _int_opt(wifi_rssi_dbm),
                _int_opt(uptime_sec),
                _round_opt(eff_free_kb, 2),
                _round_opt(eff_inf_kb, 2),
                1 if fan else 0,
                1 if ac else 0,
                1 if lamp else 0,
                norm_mode,
                fan_r,
                ac_r,
                lamp_r,
                1 if sensor_sht30_ok else 0,
                1 if sensor_bh1750_ok else 0,
                1 if is_simulated else 0,
                timestamp,
            ),
        )
        row = conn.execute("SELECT * FROM sensor_readings WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_reading(row)


def row_to_reading(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    lux_val = row["lux"]

    def _g(col: str, default: Any = None) -> Any:
        return row[col] if col in keys else default

    ts_val = _g("time_synced")
    return {
        "id": row["id"],
        "device_id": row["device_id"],
        "boot_id": _g("boot_id"),
        "inference_id": _g("inference_id"),
        "inference_timestamp": _g("inference_timestamp"),
        "time_synced": None if ts_val is None else bool(ts_val),
        "temperature": row["temperature"],
        "humidity": row["humidity"],
        "lux": lux_val,
        "light_lux": lux_val,
        "pred_temp_15m": row["pred_temp_15m"],
        "pred_humidity_15m": row["pred_humidity_15m"],
        "forecast_target_at": _g("forecast_target_at"),
        "ai_label": row["ai_label"],
        "ai_status": row["ai_status"],
        "ai_error_message": row["ai_error_message"],
        "ai_samples": _g("ai_samples"),
        "invoke_us": _g("invoke_us"),
        "inference_time_ms": row["inference_time_ms"],
        "failed_inferences": _g("failed_inferences"),
        "model_name": _g("model_name"),
        "model_type": row["model_type"],
        "model_version": row["model_version"],
        "parameter_count": _g("parameter_count"),
        "model_size_bytes": _g("model_size_bytes"),
        "model_size_kb": row["model_size_kb"],
        "arena_allocated_bytes": _g("arena_allocated_bytes"),
        "arena_used_bytes": _g("arena_used_bytes"),
        "free_heap_bytes": _g("free_heap_bytes"),
        "min_free_heap_bytes": _g("min_free_heap_bytes"),
        "flash_sketch_bytes": _g("flash_sketch_bytes"),
        "flash_free_bytes": _g("flash_free_bytes"),
        "cpu_freq_mhz": _g("cpu_freq_mhz"),
        "wifi_rssi_dbm": _g("wifi_rssi_dbm"),
        "uptime_sec": _g("uptime_sec"),
        "free_ram_kb": row["free_ram_kb"],
        "inference_ram_kb": row["inference_ram_kb"],
        "fan_state": bool(row["fan_state"]),
        "ac_state": bool(row["ac_state"]),
        "lamp_state": bool(row["lamp_state"]),
        "operating_mode": _g("operating_mode", "manual"),
        "fan_reason": _g("fan_reason"),
        "ac_reason": _g("ac_reason"),
        "lamp_reason": _g("lamp_reason"),
        "sensor_sht30_ok": bool(_g("sensor_sht30_ok", 1)),
        "sensor_bh1750_ok": bool(_g("sensor_bh1750_ok", 1 if lux_val is not None else 0)),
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
    limit: int = 200,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    time_range: Optional[str] = None,
    include_simulated: bool = False,
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 5000))
    clauses = []
    params: List[Any] = []
    if not include_simulated:
        clauses.append("is_simulated = 0")

    cutoff_dt: Optional[datetime] = None
    if time_range and time_range in TIME_RANGE_SECONDS:
        cutoff_dt = datetime.now(timezone.utc) - timedelta(seconds=TIME_RANGE_SECONDS[time_range])

    if date_from:
        clauses.append("created_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("created_at <= ?")
        params.append(date_to)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    fetch_limit = limit if cutoff_dt is None else max(limit, 5000)
    params.append(fetch_limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM sensor_readings {where_sql} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()

    readings = [row_to_reading(r) for r in rows]
    if cutoff_dt is not None:
        filtered = []
        for item in readings:
            dt = parse_iso_timestamp(item["created_at"])
            if dt is not None and dt.astimezone(timezone.utc) >= cutoff_dt:
                filtered.append(item)
        readings = filtered[:limit]
    return readings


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
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM device_logs {where_sql} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()

    return [
        {
            "id": r["id"],
            "device_name": r["device_name"],
            "state": bool(r["state"]),
            "source": r["source"],
            "note": r["note"],
            "reason": r["reason"] if "reason" in r.keys() else "",
            "operating_mode": r["operating_mode"] if "operating_mode" in r.keys() else "manual",
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_summary_stats() -> Dict[str, Any]:
    today_prefix = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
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
                ROUND(MAX(humidity), 2) AS max_humidity,
                ROUND(AVG(lux), 2) AS avg_lux,
                ROUND(MIN(lux), 2) AS min_lux,
                ROUND(MAX(lux), 2) AS max_lux
            FROM sensor_readings
            WHERE is_simulated = 0
            """
        ).fetchone()
        daily_row = conn.execute(
            """
            SELECT
                ROUND(MIN(temperature), 2) AS min_temp,
                ROUND(MAX(temperature), 2) AS max_temp,
                ROUND(MIN(humidity), 2) AS min_humidity,
                ROUND(MAX(humidity), 2) AS max_humidity,
                ROUND(MIN(lux), 2) AS min_lux,
                ROUND(MAX(lux), 2) AS max_lux
            FROM sensor_readings
            WHERE is_simulated = 0 AND substr(created_at, 1, 10) = ?
            """,
            (today_prefix,),
        ).fetchone()
        log_count = conn.execute("SELECT COUNT(*) AS c FROM device_logs").fetchone()["c"]
        pred_count = conn.execute(
            "SELECT COUNT(*) AS c FROM ai_predictions WHERE is_simulated = 0"
        ).fetchone()["c"]

    return {
        "total_records": row["total_records"] or 0,
        "total_unique_predictions": pred_count or 0,
        "total_device_logs": log_count or 0,
        "avg_temp": row["avg_temp"],
        "min_temp": row["min_temp"],
        "max_temp": row["max_temp"],
        "avg_humidity": row["avg_humidity"],
        "min_humidity": row["min_humidity"],
        "max_humidity": row["max_humidity"],
        "avg_lux": row["avg_lux"],
        "min_lux": row["min_lux"],
        "max_lux": row["max_lux"],
        "daily_date": today_prefix,
        "daily_minmax": {
            "temp_min": daily_row["min_temp"],
            "temp_max": daily_row["max_temp"],
            "hum_min": daily_row["min_humidity"],
            "hum_max": daily_row["max_humidity"],
            "lux_min": daily_row["min_lux"],
            "lux_max": daily_row["max_lux"],
        },
    }


def _compute_regression_metrics(
    pairs: List[Tuple[float, float]]
) -> Dict[str, Optional[float]]:
    if not pairs:
        return {"mae": None, "mse": None, "rmse": None, "r2": None}
    n = len(pairs)
    errors = [actual - pred for pred, actual in pairs]
    abs_errors = [abs(e) for e in errors]
    sq_errors = [e * e for e in errors]
    mae = sum(abs_errors) / n
    mse = sum(sq_errors) / n
    rmse = math.sqrt(mse)

    actuals = [actual for _, actual in pairs]
    mean_actual = sum(actuals) / n
    ss_tot = sum((a - mean_actual) ** 2 for a in actuals)
    r2 = round(1.0 - (sum(sq_errors) / ss_tot), 4) if (n >= 2 and ss_tot > 1e-12) else None

    return {
        "mae": round(mae, 4),
        "mse": round(mse, 4),
        "rmse": round(rmse, 4),
        "r2": r2,
    }


def _compute_tolerance_rates(pairs: List[Dict[str, Any]]) -> Dict[str, Optional[float]]:
    temp_ok = [
        abs(p["actual_temp"] - p["pred_temp_15m"]) <= TEMP_TOLERANCE_C
        for p in pairs
        if p["pred_temp_15m"] is not None and p["actual_temp"] is not None
    ]
    hum_ok = [
        abs(p["actual_humidity"] - p["pred_humidity_15m"]) <= HUM_TOLERANCE_PCT
        for p in pairs
        if p["pred_humidity_15m"] is not None and p["actual_humidity"] is not None
    ]
    both_ok = [
        (abs(p["actual_temp"] - p["pred_temp_15m"]) <= TEMP_TOLERANCE_C)
        and (abs(p["actual_humidity"] - p["pred_humidity_15m"]) <= HUM_TOLERANCE_PCT)
        for p in pairs
        if (
            p["pred_temp_15m"] is not None
            and p["actual_temp"] is not None
            and p["pred_humidity_15m"] is not None
            and p["actual_humidity"] is not None
        )
    ]
    return {
        "temp_within_tol_pct": round(100.0 * sum(temp_ok) / len(temp_ok), 2) if temp_ok else None,
        "hum_within_tol_pct": round(100.0 * sum(hum_ok) / len(hum_ok), 2) if hum_ok else None,
        "both_within_tol_pct": round(100.0 * sum(both_ok) / len(both_ok), 2) if both_ok else None,
    }


def get_available_model_versions() -> List[str]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT model_version FROM (
                SELECT model_version FROM ai_predictions WHERE model_version IS NOT NULL
                UNION
                SELECT model_version FROM sensor_readings WHERE model_version IS NOT NULL
            )
            ORDER BY model_version ASC
            """
        ).fetchall()
    versions = [r[0] for r in rows if r[0]]
    if OFFICIAL_MODEL_VERSION not in versions:
        versions.insert(0, OFFICIAL_MODEL_VERSION)
    return versions


def get_ai_analytics(
    model_version: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    tolerance_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Evaluate ONLY unique predictions from ai_predictions against actual valid sensor_readings
    at forecast_target_at (inference_timestamp + 15 min) within ±tolerance_sec.
    Defaults to model_version='nlinear_v1' so historical NLinear+MLP records are NEVER mixed in.
    """
    settings = get_system_settings()
    tol = float(tolerance_sec) if tolerance_sec is not None else float(settings["eval_match_tolerance_sec"])
    selected_version = (model_version or OFFICIAL_MODEL_VERSION).strip()

    pred_clauses = ["is_simulated = 0"]
    pred_params: List[Any] = []
    if selected_version.lower() != "all":
        pred_clauses.append("model_version = ?")
        pred_params.append(selected_version)
    else:
        # Even in 'all', never mix legacy nlinear_mlp* with pure NLinear unless specifically asked
        pred_clauses.append("LOWER(COALESCE(model_version, '')) NOT LIKE '%mlp%'")

    if date_from:
        pred_clauses.append("COALESCE(inference_timestamp, created_at) >= ?")
        pred_params.append(date_from)
    if date_to:
        pred_clauses.append("COALESCE(inference_timestamp, created_at) <= ?")
        pred_params.append(date_to)

    with get_conn() as conn:
        pred_rows = conn.execute(
            f"""
            SELECT * FROM ai_predictions
            WHERE {' AND '.join(pred_clauses)}
            ORDER BY id ASC
            """,
            pred_params,
        ).fetchall()

        actual_rows = conn.execute(
            """
            SELECT id, temperature, humidity, sensor_sht30_ok, created_at
            FROM sensor_readings
            WHERE is_simulated = 0
              AND COALESCE(sensor_sht30_ok, 1) = 1
              AND temperature IS NOT NULL
              AND humidity IS NOT NULL
            ORDER BY created_at ASC, id ASC
            """
        ).fetchall()

    actuals: List[Tuple[float, sqlite3.Row]] = []
    for ar in actual_rows:
        dt = parse_iso_timestamp(ar["created_at"])
        if dt is not None:
            actuals.append((dt.timestamp(), ar))
    actuals.sort(key=lambda x: x[0])

    now_ts = datetime.now(timezone.utc).timestamp()
    total_unique = 0
    pending_count = 0
    invalid_or_unmatched = 0
    matched_pairs: List[Dict[str, Any]] = []

    j_start = 0
    n_act = len(actuals)

    for pr in pred_rows:
        p = row_to_prediction(pr)
        if p["ai_status"] != "success":
            invalid_or_unmatched += 1
            continue

        total_unique += 1

        if (
            not p["time_synced"]
            or not p["inference_timestamp"]
            or not p["forecast_target_at"]
            or (p["pred_temp_15m"] is None and p["pred_humidity_15m"] is None)
        ):
            invalid_or_unmatched += 1
            continue

        inf_dt = parse_iso_timestamp(p["inference_timestamp"])
        target_dt = parse_iso_timestamp(p["forecast_target_at"])
        if inf_dt is None or target_dt is None:
            invalid_or_unmatched += 1
            continue

        target_ts = target_dt.timestamp()
        # Guard against bad target timestamp equal to inference timestamp
        if abs(target_ts - inf_dt.timestamp()) < 60.0:
            invalid_or_unmatched += 1
            continue

        while j_start < n_act and actuals[j_start][0] < target_ts - tol:
            j_start += 1

        best_idx = None
        best_diff = tol + 1.0
        for j in range(j_start, n_act):
            diff = abs(actuals[j][0] - target_ts)
            if diff <= tol and diff < best_diff:
                best_diff = diff
                best_idx = j
            if actuals[j][0] > target_ts + tol:
                break

        if best_idx is not None:
            ar = actuals[best_idx][1]
            matched_pairs.append(
                {
                    "prediction_id": p["id"],
                    "boot_id": p["boot_id"],
                    "inference_id": p["inference_id"],
                    "actual_reading_id": ar["id"],
                    "inference_timestamp": p["inference_timestamp"],
                    "forecast_target_at": p["forecast_target_at"],
                    "actual_timestamp": ar["created_at"],
                    "time_offset_sec": round(best_diff, 2),
                    "model_version": p["model_version"],
                    "pred_temp_15m": p["pred_temp_15m"],
                    "actual_temp": ar["temperature"],
                    "pred_humidity_15m": p["pred_humidity_15m"],
                    "actual_humidity": ar["humidity"],
                }
            )
        else:
            if now_ts <= target_ts + tol:
                pending_count += 1
            else:
                invalid_or_unmatched += 1

    temp_pairs = [
        (m["pred_temp_15m"], m["actual_temp"])
        for m in matched_pairs
        if m["pred_temp_15m"] is not None and m["actual_temp"] is not None
    ]
    hum_pairs = [
        (m["pred_humidity_15m"], m["actual_humidity"])
        for m in matched_pairs
        if m["pred_humidity_15m"] is not None and m["actual_humidity"] is not None
    ]
    t_reg = _compute_regression_metrics(temp_pairs)
    h_reg = _compute_regression_metrics(hum_pairs)
    tol_rates = _compute_tolerance_rates(matched_pairs)

    summary_eval = {
        "model_version": selected_version,
        "available_model_versions": get_available_model_versions(),
        "matching_tolerance_sec": tol,
        "total_unique_predictions": total_unique,
        "evaluated_predictions": len(matched_pairs),
        "evaluated_count": len(matched_pairs),
        "pending_predictions": pending_count,
        "invalid_or_unmatched_predictions": invalid_or_unmatched,
        "mae_temp": t_reg["mae"],
        "mse_temp": t_reg["mse"],
        "rmse_temp": t_reg["rmse"],
        "r2_temp": t_reg["r2"],
        "mae_humidity": h_reg["mae"],
        "mse_humidity": h_reg["mse"],
        "rmse_humidity": h_reg["rmse"],
        "r2_humidity": h_reg["r2"],
        "temp_within_tol_pct": tol_rates["temp_within_tol_pct"],
        "hum_within_tol_pct": tol_rates["hum_within_tol_pct"],
        "both_within_tol_pct": tol_rates["both_within_tol_pct"],
    }

    return {
        "evaluation": summary_eval,
        "forecast_vs_actual": matched_pairs[-100:],
    }


def get_edge_ai_performance(model_version: str = OFFICIAL_MODEL_VERSION) -> Dict[str, Any]:
    """
    Compute Edge AI runtime, memory & hardware telemetry strictly from:
    - Unique inference events in ai_predictions (for latency statistics)
    - Latest non-simulated ESP32-S3 telemetry in sensor_readings (for memory & device health)
    Never fabricates unavailable metrics.
    """
    with get_conn() as conn:
        pred_rows = conn.execute(
            """
            SELECT invoke_us, inference_time_ms, arena_allocated_bytes, arena_used_bytes,
                   parameter_count, model_size_bytes, model_name, model_type, model_version,
                   inference_timestamp, created_at
            FROM ai_predictions
            WHERE is_simulated = 0 AND ai_status = 'success' AND model_version = ?
            ORDER BY id ASC
            """,
            (model_version,),
        ).fetchall()

        latest_sr = conn.execute(
            """
            SELECT * FROM sensor_readings
            WHERE is_simulated = 0
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()

        error_rows = conn.execute(
            """
            SELECT COUNT(*) FROM sensor_readings
            WHERE is_simulated = 0 AND ai_status = 'error'
            """
        ).fetchone()[0]

    # Keep timings for the current implementation separate even with shared weights.
    sr = row_to_reading(latest_sr) if latest_sr else None
    active_name = (sr.get("model_name") if sr and sr.get("model_version") == model_version else None)
    active_name = active_name or (pred_rows[-1]["model_name"] if pred_rows else None) or OFFICIAL_MODEL_NAME
    pred_rows = [r for r in pred_rows if (r["model_name"] or OFFICIAL_MODEL_NAME) == active_name]
    native = active_name in ("NLinear / cpp20", "NLinear / rust_no_std")

    lat_ms: List[float] = []
    lat_us: List[float] = []
    for r in pred_rows:
        ms = r["inference_time_ms"]
        us = r["invoke_us"]
        if ms is None and us is not None:
            ms = float(us) / 1000.0
        if us is None and ms is not None:
            us = float(ms) * 1000.0
        if ms is not None and us is not None:
            lat_ms.append(float(ms))
            lat_us.append(float(us))

    sorted_ms = sorted(lat_ms)
    sorted_us = sorted(lat_us)

    last_pred = pred_rows[-1] if pred_rows else None

    failed_cnt = (
        sr["failed_inferences"]
        if (sr and sr.get("failed_inferences") is not None)
        else (error_rows if error_rows > 0 else (0 if sr else None))
    )

    arena_alloc = (
        sr["arena_allocated_bytes"]
        if (sr and sr.get("arena_allocated_bytes") is not None)
        else (last_pred["arena_allocated_bytes"] if last_pred else None)
    )
    arena_used = (
        sr["arena_used_bytes"]
        if (sr and sr.get("arena_used_bytes") is not None)
        else (last_pred["arena_used_bytes"] if last_pred else None)
    )
    if arena_used is None and sr and sr.get("inference_ram_kb") is not None:
        arena_used = int(round(float(sr["inference_ram_kb"]) * 1024))

    arena_util_pct = (
        round(100.0 * float(arena_used) / float(arena_alloc), 2)
        if (arena_alloc and arena_used is not None and arena_alloc > 0)
        else None
    )

    free_heap = sr.get("free_heap_bytes") if sr else None
    if free_heap is None and sr and sr.get("free_ram_kb") is not None:
        free_heap = int(round(float(sr["free_ram_kb"]) * 1024))

    model_bytes = (
        (sr.get("model_size_bytes") if sr else None)
        or (last_pred["model_size_bytes"] if last_pred else None)
        or OFFICIAL_MODEL_BYTES
    )

    return {
        "model_info": {
            "model_name": active_name,
            "model_version": model_version,
            "quantization": "Full Integer INT8",
            "parameter_count": OFFICIAL_PARAM_COUNT,
            "model_size_bytes": None if native else int(model_bytes),
            "model_size_kib": None if native else round(float(model_bytes) / 1024.0, 2),
            "input_shape": "(1, 30, 2)",
            "output_shape": "(1, 2)",
            "sampling_interval_sec": 60,
            "forecast_horizon_min": 15,
        },
        "runtime": {
            "latest_invoke_us": round(lat_us[-1], 1) if lat_us else None,
            "latest_invoke_ms": round(lat_ms[-1], 4) if lat_ms else None,
            "avg_invoke_us": round(sum(lat_us) / len(lat_us), 1) if lat_us else None,
            "avg_invoke_ms": round(sum(lat_ms) / len(lat_ms), 4) if lat_ms else None,
            "min_invoke_us": round(sorted_us[0], 1) if sorted_us else None,
            "min_invoke_ms": round(sorted_ms[0], 4) if sorted_ms else None,
            "max_invoke_us": round(sorted_us[-1], 1) if sorted_us else None,
            "max_invoke_ms": round(sorted_ms[-1], 4) if sorted_ms else None,
            "median_invoke_us": _round_opt(_percentile(sorted_us, 0.50), 1),
            "median_invoke_ms": _round_opt(_percentile(sorted_ms, 0.50), 4),
            "p95_invoke_us": _round_opt(_percentile(sorted_us, 0.95), 1),
            "p95_invoke_ms": _round_opt(_percentile(sorted_ms, 0.95), 4),
            "successful_inferences": len(pred_rows),
            "failed_inferences": failed_cnt,
        },
        "memory": {
            "arena_allocated_bytes": arena_alloc,
            "arena_used_bytes": arena_used,
            "arena_utilization_pct": arena_util_pct,
            "free_heap_bytes": free_heap,
            "min_free_heap_bytes": sr.get("min_free_heap_bytes") if sr else None,
            "flash_sketch_bytes": sr.get("flash_sketch_bytes") if sr else None,
            "flash_free_bytes": sr.get("flash_free_bytes") if sr else None,
        },
        "esp32": {
            "device_id": sr.get("device_id") if sr else None,
            "boot_id": sr.get("boot_id") if sr else None,
            "time_synced": sr.get("time_synced") if sr else None,
            "cpu_freq_mhz": sr.get("cpu_freq_mhz") if sr else None,
            "wifi_rssi_dbm": sr.get("wifi_rssi_dbm") if sr else None,
            "uptime_sec": sr.get("uptime_sec") if sr else None,
            "last_successful_inference_at": (
                (last_pred["inference_timestamp"] or last_pred["created_at"]) if last_pred else None
            ),
            "last_communication_at": sr.get("created_at") if sr else None,
        },
        "benchmarks": get_benchmark_runs(),
    }


def save_benchmark_run(
    label: str,
    env_type: str,
    invoke_vals: List[float],
    pipeline_vals: List[float],
    http_vals: List[float],
    model_version: str = OFFICIAL_MODEL_VERSION,
    note: str = "",
) -> Dict[str, Any]:
    norm_env = env_type.strip().lower()
    if norm_env not in VALID_BENCHMARK_ENVS:
        raise ValueError(f"Môi trường benchmark không hợp lệ: {env_type}")
    if not invoke_vals:
        raise ValueError("Dữ liệu benchmark không có giá trị invoke_ms hợp lệ.")

    n = len(invoke_vals)
    s_inv = sorted(invoke_vals)
    s_pipe = sorted(pipeline_vals) if pipeline_vals else []
    s_http = sorted(http_vals) if http_vals else []

    prepost = [
        max(0.0, p - iv)
        for iv, p in zip(invoke_vals, pipeline_vals)
    ] if len(pipeline_vals) == n else []

    transport = [
        max(0.0, h - p)
        for p, h in zip(pipeline_vals, http_vals)
    ] if (len(pipeline_vals) == n and len(http_vals) == n) else []

    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO benchmark_runs (
                label, env_type, model_version, sample_count,
                invoke_mean_ms, invoke_median_ms, invoke_p95_ms, invoke_min_ms, invoke_max_ms,
                pipeline_mean_ms, pipeline_median_ms, pipeline_p95_ms, prepost_mean_ms,
                http_mean_ms, http_median_ms, http_p95_ms, transport_overhead_mean_ms,
                note, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                label.strip() or f"Benchmark {norm_env}",
                norm_env,
                model_version,
                n,
                round(sum(s_inv) / n, 4),
                _round_opt(_percentile(s_inv, 0.50), 4),
                _round_opt(_percentile(s_inv, 0.95), 4),
                round(s_inv[0], 4),
                round(s_inv[-1], 4),
                round(sum(s_pipe) / len(s_pipe), 4) if s_pipe else None,
                _round_opt(_percentile(s_pipe, 0.50), 4) if s_pipe else None,
                _round_opt(_percentile(s_pipe, 0.95), 4) if s_pipe else None,
                round(sum(prepost) / len(prepost), 4) if prepost else None,
                round(sum(s_http) / len(s_http), 4) if s_http else None,
                _round_opt(_percentile(s_http, 0.50), 4) if s_http else None,
                _round_opt(_percentile(s_http, 0.95), 4) if s_http else None,
                round(sum(transport) / len(transport), 4) if transport else None,
                note.strip(),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM benchmark_runs WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def get_benchmark_runs(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM benchmark_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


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
                model_type, model_version, model_size_kb,
                mae_temp, rmse_temp, mae_humidity, rmse_humidity,
                avg_inference_ms, inference_ram_kb, free_ram_kb,
                sample_count, note, created_at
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
                _int_opt(sample_count),
                note.strip(),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM model_evaluations WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)
