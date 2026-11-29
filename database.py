import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "environment.db"

VALID_DEVICES = ("fan", "ac", "lamp")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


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


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL DEFAULT 'esp32-s3-01',
                temperature REAL NOT NULL,
                humidity REAL NOT NULL,
                pred_temp_15m REAL NOT NULL,
                pred_humidity_15m REAL NOT NULL,
                ai_label TEXT NOT NULL DEFAULT 'Ổn định',
                fan_state INTEGER NOT NULL DEFAULT 0,
                ac_state INTEGER NOT NULL DEFAULT 0,
                lamp_state INTEGER NOT NULL DEFAULT 0,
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
            """
        )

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


def insert_sensor_reading(
    device_id: str,
    temperature: float,
    humidity: float,
    pred_temp_15m: float,
    pred_humidity_15m: float,
    ai_label: str = "Ổn định",
    fan_state: Optional[bool] = None,
    ac_state: Optional[bool] = None,
    lamp_state: Optional[bool] = None,
) -> Dict[str, Any]:
    current_devices = get_device_states()["states"]
    fan = current_devices["fan"] if fan_state is None else bool(fan_state)
    ac = current_devices["ac"] if ac_state is None else bool(ac_state)
    lamp = current_devices["lamp"] if lamp_state is None else bool(lamp_state)

    now = utc_now_iso()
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
                fan_state,
                ac_state,
                lamp_state,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                device_id,
                round(float(temperature), 2),
                round(float(humidity), 2),
                round(float(pred_temp_15m), 2),
                round(float(pred_humidity_15m), 2),
                ai_label,
                1 if fan else 0,
                1 if ac else 0,
                1 if lamp else 0,
                now,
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
        "fan_state": bool(row["fan_state"]),
        "ac_state": bool(row["ac_state"]),
        "lamp_state": bool(row["lamp_state"]),
        "created_at": row["created_at"],
    }


def get_latest_reading() -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM sensor_readings ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row_to_reading(row) if row else None


def get_history_readings(
    limit: int = 100,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 1000))
    clauses = []
    params: List[Any] = []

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
