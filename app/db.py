"""SQLite 持久层：监听项、探测历史、飞书配置。"""
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from . import config

_conn: Optional[sqlite3.Connection] = None
_lock = threading.Lock()


def _now() -> int:
    return int(time.time())


def init() -> None:
    global _conn
    import os

    os.makedirs(config.DATA_DIR, exist_ok=True)
    _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    with _lock:
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS monitor_items (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                name             TEXT    NOT NULL,
                host             TEXT    NOT NULL,
                port             INTEGER NOT NULL,
                interval_seconds INTEGER NOT NULL DEFAULT 30,
                enabled          INTEGER NOT NULL DEFAULT 1,
                status           TEXT    NOT NULL DEFAULT 'unknown',
                last_ok_at       REAL,
                last_down_at     REAL,
                down_since       REAL,
                last_latency_ms  REAL,
                last_error       TEXT,
                last_checked_at  REAL,
                fail_count       INTEGER NOT NULL DEFAULT 0,
                alert_threshold  INTEGER NOT NULL DEFAULT 3,
                timeout_backoff  REAL    NOT NULL DEFAULT 0,
                created_at       REAL    NOT NULL,
                updated_at       REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS probe_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id    INTEGER NOT NULL,
                ts         REAL    NOT NULL,
                ok         INTEGER NOT NULL,
                latency_ms REAL,
                error      TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_history_item_ts
                ON probe_history(item_id, ts DESC);
            CREATE TABLE IF NOT EXISTS feishu_settings (
                id            INTEGER PRIMARY KEY CHECK (id = 1),
                webhook_url   TEXT NOT NULL DEFAULT '',
                webhook_secret TEXT NOT NULL DEFAULT '',
                updated_at    REAL
            );
            """
        )
        # 旧库迁移：补齐告警阈值与超时退避列
        existing_cols = {r["name"] for r in _conn.execute("PRAGMA table_info(monitor_items)")}
        if "alert_threshold" not in existing_cols:
            _conn.execute(
                "ALTER TABLE monitor_items ADD COLUMN alert_threshold"
                f" INTEGER NOT NULL DEFAULT {config.DEFAULT_ALERT_THRESHOLD}"
            )
        if "timeout_backoff" not in existing_cols:
            _conn.execute("ALTER TABLE monitor_items ADD COLUMN timeout_backoff REAL NOT NULL DEFAULT 0")
        _conn.commit()
        # 飞书配置缺省行：优先用环境变量初始化
        row = _conn.execute("SELECT id FROM feishu_settings WHERE id = 1").fetchone()
        if row is None:
            _conn.execute(
                "INSERT INTO feishu_settings (id, webhook_url, webhook_secret, updated_at)"
                " VALUES (1, ?, ?, ?)",
                (
                    os.environ.get(config.ENV_FEISHU_WEBHOOK_URL, ""),
                    os.environ.get(config.ENV_FEISHU_WEBHOOK_SECRET, ""),
                    _now(),
                ),
            )
            _conn.commit()


def row_to_item(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "interval_seconds": row["interval_seconds"],
        "enabled": bool(row["enabled"]),
        "status": row["status"],
        "last_ok_at": row["last_ok_at"],
        "last_down_at": row["last_down_at"],
        "down_since": row["down_since"],
        "last_latency_ms": row["last_latency_ms"],
        "last_error": row["last_error"],
        "last_checked_at": row["last_checked_at"],
        "fail_count": row["fail_count"],
        "alert_threshold": row["alert_threshold"],
        "timeout_backoff": row["timeout_backoff"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_items() -> List[Dict[str, Any]]:
    rows = _conn.execute("SELECT * FROM monitor_items ORDER BY id").fetchall()
    return [row_to_item(r) for r in rows]


def get_item(item_id: int) -> Optional[Dict[str, Any]]:
    row = _conn.execute("SELECT * FROM monitor_items WHERE id = ?", (item_id,)).fetchone()
    return row_to_item(row) if row else None


def create_item(name: str, host: str, port: int, interval: int, enabled: bool,
                alert_threshold: Optional[int] = None) -> Dict[str, Any]:
    now = _now()
    if alert_threshold is None:
        alert_threshold = config.DEFAULT_ALERT_THRESHOLD
    with _lock:
        cur = _conn.execute(
            "INSERT INTO monitor_items"
            " (name, host, port, interval_seconds, enabled, alert_threshold,"
            "  created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (name, host, port, interval, int(enabled), alert_threshold, now, now),
        )
        _conn.commit()
    return get_item(cur.lastrowid)


def update_item(item_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not fields:
        return get_item(item_id)
    allowed = {"name", "host", "port", "interval_seconds", "enabled", "alert_threshold"}
    cols, vals = [], []
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"非法字段: {key}")
        if key == "enabled":
            value = int(bool(value))
        cols.append(f"{key} = ?")
        vals.append(value)
    cols.append("updated_at = ?")
    vals.append(_now())
    vals.append(item_id)
    with _lock:
        _conn.execute(f"UPDATE monitor_items SET {', '.join(cols)} WHERE id = ?", vals)
        _conn.commit()
    return get_item(item_id)


def delete_item(item_id: int) -> bool:
    with _lock:
        cur = _conn.execute("DELETE FROM monitor_items WHERE id = ?", (item_id,))
        _conn.execute("DELETE FROM probe_history WHERE item_id = ?", (item_id,))
        _conn.commit()
    return cur.rowcount > 0


def record_probe(item_id: int, ok: bool, latency_ms: Optional[float],
                 error: Optional[str], new_status: str,
                 last_ok_at: Optional[float], last_down_at: Optional[float],
                 down_since: Optional[float], fail_count: int,
                 timeout_backoff: float) -> None:
    """写一条探测结果：更新 item 状态 + 追加历史（超限裁剪）。

    timeout_backoff：本次探测生效的超时追加量（秒），持久化供下次探测延续。
    """
    now = time.time()
    with _lock:
        _conn.execute(
            "UPDATE monitor_items SET status = ?, last_latency_ms = ?, last_error = ?,"
            " last_ok_at = ?, last_down_at = ?, down_since = ?, fail_count = ?,"
            " timeout_backoff = ?, last_checked_at = ? WHERE id = ?",
            (new_status, latency_ms, error, last_ok_at, last_down_at,
             down_since, fail_count, timeout_backoff, now, item_id),
        )
        _conn.execute(
            "INSERT INTO probe_history (item_id, ts, ok, latency_ms, error)"
            " VALUES (?, ?, ?, ?, ?)",
            (item_id, now, int(ok), latency_ms, error),
        )
        _conn.execute(
            "DELETE FROM probe_history WHERE item_id = ? AND id NOT IN ("
            "  SELECT id FROM probe_history WHERE item_id = ?"
            "  ORDER BY id DESC LIMIT ?)",
            (item_id, item_id, config.HISTORY_KEEP_PER_ITEM),
        )
        _conn.commit()


def list_history(item_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    rows = _conn.execute(
        "SELECT ts, ok, latency_ms, error FROM probe_history"
        " WHERE item_id = ? ORDER BY ts DESC LIMIT ?",
        (item_id, max(1, min(limit, config.HISTORY_KEEP_PER_ITEM))),
    ).fetchall()
    return [dict(r) for r in rows]


def get_feishu() -> Tuple[str, str]:
    row = _conn.execute(
        "SELECT webhook_url, webhook_secret FROM feishu_settings WHERE id = 1"
    ).fetchone()
    return row["webhook_url"], row["webhook_secret"]


def mask_secret(secret: str) -> str:
    """打码显示：空串返回空；≤8 字符整体遮蔽；否则前2+****+后2。"""
    if not secret:
        return ""
    if len(secret) <= 8:
        return "****"
    return secret[:2] + "****" + secret[-2:]


def set_feishu(webhook_url: str, webhook_secret: str) -> None:
    with _lock:
        _conn.execute(
            "UPDATE feishu_settings SET webhook_url = ?, webhook_secret = ?,"
            " updated_at = ? WHERE id = 1",
            (webhook_url, webhook_secret, _now()),
        )
        _conn.commit()
