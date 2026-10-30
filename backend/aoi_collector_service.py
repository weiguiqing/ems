"""惠州 AOI 采集：收终端上传 → 写 D 盘原始库 → 写 EMS aoi_board_results → 转发 SwiftMOM。"""
from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from aoi_collector_db import (
    collector_cfg,
    insert_raw,
    mark_ems_upserted,
    update_forward,
)
from aoi_sync import _normalize_result, _upsert_board, format_aoi_defect_summary
from pcba_barcode import parse_pcba_barcode

logger = logging.getLogger(__name__)


def _as_dict(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {"_raw": payload}


def _pick(d: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        if k in d and d[k] is not None and str(d[k]).strip():
            return str(d[k]).strip()
        v = lower.get(k.lower())
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _walk_strings(obj: Any, out: list[str]) -> None:
    if isinstance(obj, dict):
        for v in obj.values():
            _walk_strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_strings(v, out)
    elif isinstance(obj, str) and obj.strip():
        out.append(obj.strip())


def extract_barcodes(payload: Any) -> list[str]:
    d = _as_dict(payload)
    found: list[str] = []
    direct = [
        _pick(
            d,
            "pcbSeq",
            "pcb_seq",
            "barcode",
            "barCode",
            "sn",
            "SN",
            "mpcbSeq",
            "mainPcbSeq",
            "boardBarcode",
        )
    ]
    for s in direct:
        if s:
            found.append(s)
    # snList / barcodeList
    for key in ("snList", "barcodeList", "pcbSeqList", "barcodes", "sns"):
        val = d.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    found.append(item.strip())
                elif isinstance(item, dict):
                    b = _pick(item, "pcbSeq", "barcode", "sn", "SN")
                    if b:
                        found.append(b)
    # 兜底：从整包里找像条码的串
    if not found:
        strings: list[str] = []
        _walk_strings(payload, strings)
        for s in strings:
            if parse_pcba_barcode(s) or (len(s) >= 10 and s.isalnum()):
                found.append(s)
    # 去重保序
    seen = set()
    out: list[str] = []
    for b in found:
        u = b.strip().upper()
        if not u or u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


def extract_meta(payload: Any) -> dict[str, str]:
    d = _as_dict(payload)
    cfg = collector_cfg()
    result_raw = _pick(
        d, "result", "oriResult", "testResult", "status", "aoiResult", "judge"
    )
    return {
        "site_id": _pick(d, "siteId", "siteNo", "stationId", "stationNo")
        or cfg["pilot_site"],
        "line_no": _pick(d, "lineNo", "lineName", "line") or cfg["pilot_line"],
        "machine_no": _pick(d, "machineNo", "machine", "machineId")
        or cfg["pilot_machine"],
        "prod_no": _pick(
            d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder"
        ),
        "pcb_seq": _pick(d, "pcbSeq", "mpcbSeq", "mainPcbSeq", "barcode"),
        "result": _normalize_result(result_raw) if result_raw else "",
    }


def _parse_tested_at(d: dict[str, Any]) -> Optional[datetime]:
    raw = _pick(d, "testedAt", "testTime", "beginTime", "endTime", "createdDateTime")
    if not raw:
        return None
    for fmt, n in (
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y/%m/%d %H:%M:%S", 19),
        ("%Y-%m-%dT%H:%M:%S", 19),
        ("%Y%m%d%H%M%S", 14),
    ):
        try:
            return datetime.strptime(raw[:n], fmt)
        except ValueError:
            continue
    return None


def _as_int(raw: str) -> Optional[int]:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def _fix_side(raw: str) -> str:
    """机台偶发把「T面/B面」打成乱码，尽量还原。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if s in ("T面", "B面", "T", "B", "TOP", "BOT", "BOTTOM"):
        return s
    try:
        fixed = s.encode("latin1").decode("gbk")
        if fixed:
            return fixed.strip()
    except (UnicodeDecodeError, UnicodeEncodeError):
        pass
    return s


def upsert_ems_boards(db: Session, payload: Any, meta: dict[str, str]) -> int:
    """写入 EMS 业务库 aoi_board_results，供进度/品质使用。"""
    from aoi_match_service import attach_from_payload

    d = _as_dict(payload)
    barcodes = extract_barcodes(payload)
    if not barcodes and meta.get("pcb_seq"):
        barcodes = [meta["pcb_seq"].upper()]
    tested_at = _parse_tested_at(d) or datetime.utcnow()
    result = meta.get("result") or "UNKNOWN"
    ori_raw = _pick(d, "oriResult", "originResult")
    # 线别优先报文 threadNo（现场真实线），其次站点配置
    line_name = (
        _pick(d, "threadNo", "lineNo", "lineName", "line")
        or meta.get("line_no")
        or None
    )
    site_id = _pick(d, "siteNo", "siteId") or meta.get("site_id") or "AOI"
    prod_no = meta.get("prod_no") or _pick(
        d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder"
    )
    count = 0
    for code in barcodes:
        parsed = parse_pcba_barcode(code)
        barcode = (parsed["barcode"] if parsed else code).strip()
        # 客户板号保留原样大小写；标准镭雕再 upper
        if parsed:
            barcode = barcode.upper()
        attach = attach_from_payload(db, d, barcode=barcode)
        model_code = attach.get("model_code") or (
            parsed["model_code_guess"] if parsed else None
        )
        remark = _pick(d, "remark", "memo", "note")
        defect_summary = format_aoi_defect_summary(remark) or None
        board = {
            "barcode": barcode,
            "product_name": attach.get("product_name")
            or _pick(d, "itemName", "productName", "itemNo")
            or None,
            "side": _fix_side(_pick(d, "board", "side", "pcbSide")) or None,
            "result": result or "UNKNOWN",
            "ori_result": (_normalize_result(ori_raw) if ori_raw else None) or (ori_raw or None),
            "machine": meta.get("machine_no")
            or _pick(d, "machineNo", "machine")
            or None,
            "line_name": line_name,
            "site_no": site_id,
            "prod_no": prod_no or None,
            "program_name": _pick(d, "programName", "program", "recipeName") or None,
            "main_pcb_seq": _pick(d, "mainPcbSeq", "mpcbSeq") or None,
            "part_sn": _pick(d, "partSn", "panelSn", "arrayNo") or None,
            "track_name": _pick(d, "trackName", "track") or None,
            "company_no": _pick(d, "companyNo", "orgId", "orgNo") or None,
            "point_qty": _as_int(_pick(d, "pointQty", "pointCount")),
            "bad_point_qty": _as_int(_pick(d, "badPointQty", "ngPointQty", "failPointQty")),
            "begin_time": _pick(d, "beginTime", "startTime") or None,
            "end_time": _pick(d, "endTime", "finishTime") or None,
            "created_datetime": _pick(d, "createdDateTime", "createdAt") or None,
            "aoi_remark": remark or None,
            "defect_detail": remark or None,
            "defect_summary": defect_summary,
            "tested_at": tested_at,
            "source_file": f"collector:{site_id}",
            "model_mid": parsed["model_mid"] if parsed else None,
            "model_ver": parsed["model_ver"] if parsed else None,
            "laser_date": parsed["laser_date"] if parsed else None,
            "seq": parsed["seq"] if parsed else None,
            "model_code": model_code,
            "purchase_no": attach.get("purchase_no") or prod_no or None,
            "customer_id": attach.get("customer_id"),
        }
        _upsert_board(db, board)
        count += 1
    if count:
        db.commit()
    return count


def forward_to_swiftmom(path: str, body: Any, headers: Optional[dict] = None) -> dict[str, Any]:
    """原样转发到 SwiftMOM，保证现网不断。"""
    cfg = collector_cfg()
    url = f"{cfg['forward_base']}/{path.lstrip('/')}"
    data = json.dumps(body if body is not None else {}, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        for k, v in headers.items():
            if k.lower() in ("host", "content-length"):
                continue
            if v is not None:
                req_headers[k] = v
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=cfg["forward_timeout_sec"]) as resp:
            raw = resp.read()
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = {"_text": raw.decode("utf-8", "replace")[:2000]}
            return {
                "ok": True,
                "status": getattr(resp, "status", 200),
                "body": parsed,
            }
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"_text": raw.decode("utf-8", "replace")[:2000]}
        return {"ok": False, "status": e.code, "body": parsed}
    except Exception as e:
        logger.warning("转发 SwiftMOM 失败 %s: %s", url, e)
        return {"ok": False, "status": None, "body": {"message": str(e)}}


def handle_create_aoi_data(
    db: Session,
    payload: Any,
    *,
    client_ip: str = "",
    forward_headers: Optional[dict] = None,
) -> dict[str, Any]:
    """采集主入口：落 D 盘库 → EMS 库 → 转发 SwiftMOM → 返回转发结果（或本地回执）。"""
    cfg = collector_cfg()
    if not cfg["enabled"]:
        return {"result": 1, "taskID": "createAoiData", "message": "采集端已关闭"}

    meta = extract_meta(payload)
    barcodes = extract_barcodes(payload)
    primary = barcodes[0] if barcodes else (meta.get("pcb_seq") or "")

    row_id = insert_raw(
        client_ip=client_ip,
        site_id=meta["site_id"],
        line_no=meta["line_no"],
        machine_no=meta["machine_no"],
        prod_no=meta["prod_no"],
        pcb_seq=meta["pcb_seq"] or primary,
        result=meta["result"],
        barcode=primary,
        payload=payload,
        note="L04-pilot",
    )

    ems_n = 0
    try:
        ems_n = upsert_ems_boards(db, payload, meta)
        if ems_n:
            mark_ems_upserted(row_id)
    except Exception as e:
        logger.exception("写入 EMS aoi_board_results 失败")
        # 不阻断转发
        try:
            db.rollback()
        except Exception:
            pass

    local_ack = {
        "result": 0,
        "taskID": "createAoiData",
        "message": "EMS采集已接收",
        "errcode": "",
        "_ems": {
            "ingest_id": row_id,
            "ems_upserted": ems_n,
            "forward_ok": False,
            "forward_async": False,
            "db": str(cfg["db_path"]),
        },
    }

    if not cfg["forward_enabled"]:
        return local_ack

    # 异步转发：不占用请求线程等 SwiftMOM（可达 15s），根治堵死明细/进度
    if cfg.get("forward_async", True):
        headers_copy = dict(forward_headers or {})
        payload_ref = payload

        def _forward_bg() -> None:
            try:
                fwd = forward_to_swiftmom("createAOIData", payload_ref, headers_copy)
                update_forward(
                    row_id,
                    forward_ok=bool(fwd.get("ok")),
                    forward_status=fwd.get("status"),
                    forward_body=json.dumps(fwd.get("body"), ensure_ascii=False, default=str),
                )
            except Exception:
                logger.exception("AOI 异步转发失败 ingest_id=%s", row_id)

        threading.Thread(target=_forward_bg, name=f"aoi-fwd-{row_id}", daemon=True).start()
        local_ack["_ems"]["forward_async"] = True
        return local_ack

    fwd = forward_to_swiftmom("createAOIData", payload, forward_headers)
    update_forward(
        row_id,
        forward_ok=bool(fwd.get("ok")),
        forward_status=fwd.get("status"),
        forward_body=json.dumps(fwd.get("body"), ensure_ascii=False, default=str),
    )
    if isinstance(fwd.get("body"), dict):
        body = dict(fwd["body"])
        body["_ems"] = {
            "ingest_id": row_id,
            "ems_upserted": ems_n,
            "forward_ok": bool(fwd.get("ok")),
            "forward_async": False,
        }
        return body
    local_ack["_ems"]["forward_ok"] = bool(fwd.get("ok"))
    return local_ack


def proxy_swiftmom(
    path: str,
    payload: Any,
    *,
    forward_headers: Optional[dict] = None,
) -> Any:
    """登录 / 拼版 / 过站检查：透传 SwiftMOM，不改现网逻辑。"""
    fwd = forward_to_swiftmom(path, payload if payload is not None else {}, forward_headers)
    body = fwd.get("body")
    if isinstance(body, dict):
        return body
    return {"msgId": 1 if not fwd.get("ok") else 0, "msgStr": str(body)}


def backfill_from_collector_raw(db: Session, *, limit: int = 500) -> dict[str, Any]:
    """用 D 盘原始报文重挂 EMS aoi_board_results（补机型/采购单）。"""
    import sqlite3

    from aoi_collector_db import db_path, init_collector_db

    init_collector_db()
    lim = max(1, min(int(limit or 500), 5000))
    conn = sqlite3.connect(str(db_path()))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT id, payload_json, site_id, line_no, machine_no, prod_no, pcb_seq, result
            FROM aoi_ingest_raw
            ORDER BY id DESC
            LIMIT ?
            """,
            (lim,),
        ).fetchall()
    finally:
        conn.close()

    ok = fail = 0
    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {"_raw": payload}
        # 补全关键字段（旧报文缺省时用采集表列）
        payload.setdefault("siteNo", r["site_id"] or "")
        payload.setdefault("threadNo", r["line_no"] or "")
        payload.setdefault("machineNo", r["machine_no"] or "")
        payload.setdefault("prodNo", r["prod_no"] or "")
        payload.setdefault("pcbSeq", r["pcb_seq"] or "")
        if r["result"] and not payload.get("result"):
            payload["result"] = r["result"]
        meta = extract_meta(payload)
        try:
            n = upsert_ems_boards(db, payload, meta)
            ok += 1 if n else 0
            if not n:
                fail += 1
        except Exception:
            logger.exception("backfill ingest_id=%s", r["id"])
            try:
                db.rollback()
            except Exception:
                pass
            fail += 1
    return {"scanned": len(rows), "upserted_ok": ok, "failed": fail}
