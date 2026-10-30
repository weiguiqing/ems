"""AOI 采集原始库（本机 D 盘），与 EMS 业务库分离。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from config import load_config

DEFAULT_DB_PATH = Path(r"D:\EMS-collector\aoi_ingest.db")


def collector_cfg() -> dict[str, Any]:
    cfg = load_config().get("aoi_collector") or {}
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "db_path": (cfg.get("db_path") or str(DEFAULT_DB_PATH)).strip(),
        "forward_base": (
            cfg.get("forward_base") or "http://192.168.110.200:8080/swiftmom/api"
        ).rstrip("/"),
        "forward_enabled": bool(cfg.get("forward_enabled", True)),
        # 默认异步转发：先回终端，再后台推 SwiftMOM，避免堵死采集/业务线程
        "forward_async": bool(cfg.get("forward_async", True)),
        "pilot_site": (cfg.get("pilot_site") or "HZJLC/SMT-AOI-L04").strip(),
        "pilot_line": (cfg.get("pilot_line") or "HZJLC/SMT-L04").strip(),
        "pilot_machine": (cfg.get("pilot_machine") or "B002").strip(),
        "forward_timeout_sec": float(cfg.get("forward_timeout_sec") or 15),
    }


def db_path() -> Path:
    p = Path(collector_cfg()["db_path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path()), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_collector_db() -> Path:
    path = db_path()
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS aoi_ingest_raw (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT NOT NULL,
                client_ip TEXT,
                site_id TEXT,
                line_no TEXT,
                machine_no TEXT,
                prod_no TEXT,
                pcb_seq TEXT,
                result TEXT,
                barcode TEXT,
                payload_json TEXT NOT NULL,
                forward_ok INTEGER DEFAULT 0,
                forward_status INTEGER,
                forward_body TEXT,
                ems_upserted INTEGER DEFAULT 0,
                note TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_aoi_ingest_received ON aoi_ingest_raw (received_at);
            CREATE INDEX IF NOT EXISTS ix_aoi_ingest_barcode ON aoi_ingest_raw (barcode);
            CREATE INDEX IF NOT EXISTS ix_aoi_ingest_pcb ON aoi_ingest_raw (pcb_seq);
            CREATE INDEX IF NOT EXISTS ix_aoi_ingest_prod ON aoi_ingest_raw (prod_no);
            """
        )
        conn.commit()
    return path


def insert_raw(
    *,
    client_ip: str,
    site_id: str,
    line_no: str,
    machine_no: str,
    prod_no: str,
    pcb_seq: str,
    result: str,
    barcode: str,
    payload: Any,
    note: str = "",
) -> int:
    init_collector_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload_json = json.dumps(payload, ensure_ascii=False, default=str)
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO aoi_ingest_raw (
                received_at, client_ip, site_id, line_no, machine_no, prod_no,
                pcb_seq, result, barcode, payload_json, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                client_ip or "",
                site_id or "",
                line_no or "",
                machine_no or "",
                prod_no or "",
                pcb_seq or "",
                result or "",
                barcode or "",
                payload_json,
                note or "",
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_forward(
    row_id: int,
    *,
    forward_ok: bool,
    forward_status: Optional[int],
    forward_body: str,
) -> None:
    with _connect() as conn:
        conn.execute(
            """
            UPDATE aoi_ingest_raw
            SET forward_ok = ?, forward_status = ?, forward_body = ?
            WHERE id = ?
            """,
            (1 if forward_ok else 0, forward_status, (forward_body or "")[:4000], row_id),
        )
        conn.commit()


def mark_ems_upserted(row_id: int) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE aoi_ingest_raw SET ems_upserted = 1 WHERE id = ?",
            (row_id,),
        )
        conn.commit()


def list_recent(limit: int = 50) -> list[dict[str, Any]]:
    init_collector_db()
    lim = max(1, min(int(limit or 50), 500))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT id, received_at, client_ip, site_id, line_no, machine_no, prod_no,
                   pcb_seq, result, barcode, forward_ok, forward_status, ems_upserted, note
            FROM aoi_ingest_raw
            ORDER BY id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    return [dict(r) for r in rows]


def stats() -> dict[str, Any]:
    init_collector_db()
    with _connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM aoi_ingest_raw").fetchone()[0]
        ok = conn.execute(
            "SELECT COUNT(*) FROM aoi_ingest_raw WHERE forward_ok = 1"
        ).fetchone()[0]
        ems = conn.execute(
            "SELECT COUNT(*) FROM aoi_ingest_raw WHERE ems_upserted = 1"
        ).fetchone()[0]
    cfg = collector_cfg()
    return {
        "db_path": str(db_path()),
        "total": int(total),
        "forward_ok": int(ok),
        "ems_upserted": int(ems),
        "pilot_site": cfg["pilot_site"],
        "forward_base": cfg["forward_base"],
        "forward_enabled": cfg["forward_enabled"],
        "enabled": cfg["enabled"],
    }
