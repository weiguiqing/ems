"""惠州 AOI 采集：收终端上传 → 写 D 盘原始库 → 写 EMS 业务库（默认不外发）。

DIP 炉后 AOI（192.168.110.173 / DIPB001）：合格写入后焊 process_scan，不写 SMT aoi_board_results。
SMT AOI（本厂站位 SMT-AOI-* / 机台档案）一律走 aoi_board_results，不记后焊。
local_mes_enabled=True 时：登录/拼版/过站由 EMS 本地处理。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import threading
import time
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

_AOI_TOKEN_SECRET = b"ems-aoi-local-mes-v1"


def is_post_oven_aoi(
    *,
    client_ip: str = "",
    machine_no: str = "",
    site_id: str = "",
    cfg: Optional[dict[str, Any]] = None,
) -> bool:
    """是否 DIP 炉后 AOI 推送（映射后焊）。

    SMT AOI 与 DIP 炉后可能共用机台号（如 B001），不能只靠 machine_no。
    优先：来源 IP ∈ post_oven_client_ips（DIP=173）；
    且 site_id 不是 SMT-AOI 前缀。
    """
    c = cfg or collector_cfg()
    site = (site_id or "").strip().upper()
    for prefix in c.get("post_oven_exclude_site_prefixes") or []:
        if prefix and site.startswith(prefix):
            return False

    ip = (client_ip or "").strip()
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    # 网关可能写成 "a, b"；取最左真实客户端
    if "," in ip:
        ip = ip.split(",")[0].strip()
    ips = c.get("post_oven_client_ips") or set()
    if ip and ip in ips:
        return True

    machines = c.get("post_oven_machines") or set()
    mno = (machine_no or "").strip().upper()
    if mno and mno in machines:
        return True
    return False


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


def _profile_for_machine(
    cfg: dict[str, Any],
    *,
    machine_no: str = "",
    client_ip: str = "",
) -> dict[str, str]:
    """按本厂机台档案补站位/线别；不再回落智硕默认。"""
    mno = (machine_no or "").strip().upper()
    ip = (client_ip or "").strip()
    for p in cfg.get("machine_profiles") or []:
        if not isinstance(p, dict):
            continue
        p_mno = str(p.get("machine_no") or p.get("machineNo") or "").strip().upper()
        ips = p.get("client_ips") or p.get("clientIps") or []
        if not isinstance(ips, list):
            ips = [ips]
        ip_hit = ip and any(str(x).strip() == ip for x in ips if str(x).strip())
        mno_hit = mno and p_mno and mno == p_mno
        if not (ip_hit or mno_hit):
            continue
        return {
            "site": str(p.get("site") or p.get("site_id") or p.get("siteNo") or "").strip(),
            "line": str(p.get("line") or p.get("line_no") or p.get("lineNo") or "").strip(),
            "machine": str(p.get("machine_no") or p.get("machineNo") or p_mno or "").strip(),
        }
    return {"site": "", "line": "", "machine": ""}


def extract_meta(payload: Any, *, client_ip: str = "") -> dict[str, str]:
    d = _as_dict(payload)
    cfg = collector_cfg()
    result_raw = _pick(
        d, "result", "oriResult", "testResult", "status", "aoiResult", "judge"
    )
    machine_no = _pick(d, "machineNo", "machine", "machineId") or (cfg.get("pilot_machine") or "")
    site_id = _pick(d, "siteId", "siteNo", "stationId", "stationNo")
    line_no = _pick(d, "lineNo", "lineName", "line")
    if not site_id or not line_no or not machine_no:
        prof = _profile_for_machine(cfg, machine_no=machine_no, client_ip=client_ip)
        site_id = site_id or prof.get("site") or (cfg.get("pilot_site") or "")
        line_no = line_no or prof.get("line") or (cfg.get("pilot_line") or "")
        machine_no = machine_no or prof.get("machine") or (cfg.get("pilot_machine") or "")
    return {
        "site_id": site_id,
        "line_no": line_no,
        "machine_no": machine_no,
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


# 与 aoi_sync.side_from_program_name 同口径：独立面别段，多命中取最后一个
_SIDE_TOKEN_RE = re.compile(
    r"(?:^|[-_/])(T面|B面|TOP|BOTTOM|BOT|(?:T|B)(?=\d*(?:[-_./]|$)))",
    re.IGNORECASE,
)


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


def _side_from_program(program: str) -> str:
    """从程序/模板名解析面别，如 A103-315401921-B-261112-1 → B面。"""
    name = (program or "").strip()
    if not name:
        return ""
    hits = _SIDE_TOKEN_RE.findall(name)
    if not hits:
        return ""
    tok = str(hits[-1]).strip().upper()
    if tok in ("B", "BOT", "BOTTOM", "B面"):
        return "B面"
    if tok in ("T", "TOP", "T面"):
        return "T面"
    return ""


def _resolve_aoi_side(payload: Any) -> str:
    """面别：优先程序名中的 -T-/-B-（本厂模板可靠），再回落报文 board 字段。

    二号机常见：board 固定报 T面，但 programName=…-B-… 才是真面别。
    """
    d = _as_dict(payload)
    prog = _pick(d, "programName", "program", "recipeName", "boardName", "templateName")
    from_prog = _side_from_program(prog)
    from_board = _fix_side(_pick(d, "board", "side", "pcbSide"))
    if from_prog:
        return from_prog
    return from_board or ""


def extract_aoi_judgments(payload: Any, meta: Optional[dict[str, str]] = None) -> dict[str, Optional[str]]:
    """从 AOI 报文提取原始/人工/最终判定。

    - oriResult = 机判
    - result = 站内复判后的最终结果
    - manual_result = 仅报文显式人工字段（manualResult 等），**不再**用 result 回填，
      避免 SMT 维修把「机台 result」误当成「人工判定」字段。
    SMT 维修入池请用 mrs_shopfloor_service.aoi_is_manual_fail（认复判结论+判定人）。
    """
    d = _as_dict(payload)
    meta = meta or {}
    ori_raw = _pick(d, "oriResult", "originResult", "originalResult", "machineResult")
    final_raw = (
        _pick(d, "result", "finalResult", "aoiResult", "testResult", "judge")
        or (meta.get("result") or "")
    )
    manual_raw = _pick(
        d, "manualResult", "manuResult", "humanResult", "rejudgeResult", "reviewResult"
    )
    ori = (_normalize_result(ori_raw) if ori_raw else "") or (ori_raw or "").strip().upper() or None
    final = (
        (_normalize_result(final_raw) if final_raw else "")
        or (final_raw or "").strip().upper()
        or None
    )
    manual = (
        (_normalize_result(manual_raw) if manual_raw else "")
        or (manual_raw or "").strip().upper()
        or None
    )
    return {"ori_result": ori, "manual_result": manual, "final_result": final}


def _upsert_post_oven_board(
    db: Session,
    *,
    barcode: str,
    parsed: Optional[dict[str, Any]],
    d: dict[str, Any],
    meta: dict[str, str],
    judgments: dict[str, Optional[str]],
    tested_at: datetime,
    purchase_no: Optional[str],
    customer_id: Optional[str],
    model_code: Optional[str],
    laser_batch_id: Optional[int],
) -> None:
    """炉后 AOI 明细表：按条码 upsert，供订单抽屉 SMT 样式展示。"""
    from models import PostOvenAoiBoardResult

    remark = _pick(d, "remark", "memo", "note")
    defect_summary = format_aoi_defect_summary(remark) or None
    final = (
        judgments.get("final_result")
        or (meta.get("result") or "").strip().upper()
        or "UNKNOWN"
    )
    if final in ("FALL", "NG"):
        final = "FAIL"
    machine = (
        meta.get("machine_no")
        or _pick(d, "machineNo", "machine", "machineId")
        or None
    )
    site_no = _pick(d, "siteNo", "siteId") or meta.get("site_id") or None
    line_name = (
        _pick(d, "threadNo", "lineNo", "lineName", "line")
        or meta.get("line_no")
        or None
    )
    prod_raw = meta.get("prod_no") or _pick(
        d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder"
    )
    from aoi_match_service import is_placeholder_prod_no

    prod_no = None if (prod_raw and is_placeholder_prod_no(prod_raw)) else (prod_raw or None)
    fields = {
        "model_mid": parsed["model_mid"] if parsed else None,
        "model_ver": parsed["model_ver"] if parsed else None,
        "laser_date": parsed["laser_date"] if parsed else None,
        "seq": parsed["seq"] if parsed else None,
        "model_code": model_code,
        "side": _resolve_aoi_side(d) or None,
        "result": final,
        "ori_result": judgments.get("ori_result"),
        "manual_result": judgments.get("manual_result"),
        "machine": machine,
        "site_no": site_no,
        "line_name": line_name,
        "prod_no": prod_no or purchase_no,
        "program_name": _pick(d, "programName", "program", "recipeName") or None,
        "point_qty": _as_int(_pick(d, "pointQty", "pointCount")),
        "bad_point_qty": _as_int(_pick(d, "badPointQty", "ngPointQty", "failPointQty")),
        "aoi_remark": (remark[:512] if remark else None),
        "defect_summary": defect_summary,
        "defect_detail": remark or None,
        "tested_at": tested_at,
        "purchase_no": purchase_no,
        "customer_id": customer_id,
        "laser_batch_id": laser_batch_id,
        "synced_at": datetime.utcnow(),
    }
    row = (
        db.query(PostOvenAoiBoardResult)
        .filter(PostOvenAoiBoardResult.barcode == barcode)
        .one_or_none()
    )
    if row:
        for k, v in fields.items():
            if v is None or v == "":
                continue
            setattr(row, k, v)
    else:
        row = PostOvenAoiBoardResult(barcode=barcode, **fields)
        db.add(row)
    try:
        from order_barcode_lookup import enrich_row_sales_line

        enrich_row_sales_line(db, row, barcode)
    except Exception:
        pass


def upsert_post_oven_scans(db: Session, payload: Any, meta: dict[str, str]) -> int:
    """炉后 AOI → 本厂站 post_oven（二期起与后焊手工扫码拆开）。

    与 SMT-AOI（aoi_board_results）分流。历史曾写入 post_solder 的机台记录仍双读兼容。
    post_oven_credit_on=all：PASS/FAIL 都记过站；pass：仅合格记过站。
    同步写入 post_oven_aoi_board_results 明细。
    """
    from aoi_match_service import attach_from_payload, is_placeholder_prod_no
    from board_gate import STATION_POST_OVEN, STATION_POST_SOLDER
    from laser_service import find_laser_batch_for_barcode
    from models import ProcessScanRecord
    from process_scan_service import _existing_scan_compat
    from sqlalchemy import or_

    d = _as_dict(payload)
    cfg = collector_cfg()
    credit_on = (cfg.get("post_oven_credit_on") or "all").strip().lower()
    result = (meta.get("result") or "").strip().upper()
    if credit_on not in ("all", "any", "pass_fail", "pass+fail"):
        # 仅合格/复判合格记过站
        if result not in ("PASS", "OK", "REPASS", "SUCCESS") and not (
            result.startswith("P") and "FAIL" not in result and "NG" not in result
        ):
            return 0
    elif result in ("", "UNKNOWN"):
        return 0

    barcodes = extract_barcodes(payload)
    if not barcodes and meta.get("pcb_seq"):
        barcodes = [meta["pcb_seq"].upper()]
    tested_at = _parse_tested_at(d) or datetime.utcnow()
    judgments = extract_aoi_judgments(payload, meta)
    store_station = STATION_POST_OVEN
    count = 0
    for code_raw in barcodes:
        parsed = parse_pcba_barcode(code_raw)
        barcode = (parsed["barcode"] if parsed else code_raw).strip()
        if parsed:
            barcode = barcode.upper()
        if not barcode:
            continue
        attach = attach_from_payload(db, d, barcode=barcode)
        batch = find_laser_batch_for_barcode(db, barcode)

        attach_pn = (attach.get("purchase_no") or "").strip()
        meta_pn = (meta.get("prod_no") or "").strip()
        if attach_pn and is_placeholder_prod_no(attach_pn):
            attach_pn = ""
        if meta_pn and is_placeholder_prod_no(meta_pn):
            meta_pn = ""
        # 镭雕优先于机台占位工单，避免 work001 盖住真实采购单
        pn = (
            (batch.purchase_no if batch and (batch.purchase_no or "").strip() else "")
            or attach_pn
            or meta_pn
            or None
        )
        cid = (
            (batch.customer_id if batch and (batch.customer_id or "").strip() else "")
            or (attach.get("customer_id") or "").strip()
            or None
        )
        model_code = (
            (batch.model_code if batch and batch.model_code else None)
            or (attach.get("model_code") or "").strip()
            or (parsed.get("model_code_guess") if parsed else None)
        )
        existing = _existing_scan_compat(db, barcode, STATION_POST_OVEN)
        if not existing:
            # 历史双读：机台曾写入后焊
            existing = (
                db.query(ProcessScanRecord)
                .filter(
                    ProcessScanRecord.barcode == barcode,
                    ProcessScanRecord.station.in_((STATION_POST_SOLDER, "W14", "W44")),
                    or_(
                        ProcessScanRecord.operator.like("post-oven-aoi:%"),
                        ProcessScanRecord.operator.like("post-oven:%"),
                    ),
                )
                .order_by(ProcessScanRecord.id.desc())
                .first()
            )
        if existing:
            # 补写判定字段（历史只记了过站）
            changed = False
            for field in ("ori_result", "manual_result", "final_result"):
                val = judgments.get(field)
                if val and not (getattr(existing, field, None) or "").strip():
                    setattr(existing, field, val)
                    changed = True
            if not (existing.purchase_no or "").strip() and pn:
                existing.purchase_no = pn
                changed = True
            _upsert_post_oven_board(
                db,
                barcode=barcode,
                parsed=parsed,
                d=d,
                meta=meta,
                judgments=judgments,
                tested_at=tested_at,
                purchase_no=(existing.purchase_no or pn),
                customer_id=(existing.customer_id or cid),
                model_code=(existing.model_code or model_code),
                laser_batch_id=existing.laser_batch_id or (batch.id if batch else None),
            )
            try:
                from stuck_snapshot_service import safe_touch_stuck

                if pn or existing.purchase_no:
                    safe_touch_stuck(
                        db,
                        purchase_no=str(existing.purchase_no or pn or ""),
                        model_code=str(existing.model_code or model_code or ""),
                        debounce=True,
                    )
            except Exception:
                pass
            from database import suppress_data_revision

            with suppress_data_revision():
                db.commit()
            if changed:
                count += 1
            continue
        db.add(
            ProcessScanRecord(
                barcode=barcode,
                station=store_station,
                purchase_no=pn,
                customer_id=cid,
                laser_batch_id=batch.id if batch else None,
                model_code=model_code,
                operator=f"post-oven-aoi:{meta.get('machine_no') or 'DIP'}"[:64],
                scanned_at=tested_at,
                ori_result=judgments.get("ori_result"),
                manual_result=judgments.get("manual_result"),
                final_result=judgments.get("final_result"),
            )
        )
        _upsert_post_oven_board(
            db,
            barcode=barcode,
            parsed=parsed,
            d=d,
            meta=meta,
            judgments=judgments,
            tested_at=tested_at,
            purchase_no=pn,
            customer_id=cid,
            model_code=model_code,
            laser_batch_id=batch.id if batch else None,
        )
        try:
            from stuck_snapshot_service import safe_touch_stuck

            if pn:
                safe_touch_stuck(
                    db,
                    purchase_no=str(pn),
                    model_code=str(model_code or ""),
                    debounce=True,
                )
        except Exception:
            pass
        count += 1
    if count:
        from database import suppress_data_revision

        with suppress_data_revision():
            db.commit()
    return count


# 兼容旧 import 名
upsert_post_solder_scans = upsert_post_oven_scans


def counts_by_purchase_model(db: Session, purchase_nos: list[str]) -> dict[tuple[str, str], int]:
    """订单列表：按 (purchase_no, model_norm) 统计炉后 AOI 板数。"""
    from engineering_service import normalize_code
    from models import PostOvenAoiBoardResult
    from sqlalchemy import func as sa_func

    out: dict[tuple[str, str], int] = {}
    if not purchase_nos:
        return out
    rows = (
        db.query(
            PostOvenAoiBoardResult.purchase_no,
            PostOvenAoiBoardResult.model_code,
            sa_func.count(PostOvenAoiBoardResult.id),
        )
        .filter(
            PostOvenAoiBoardResult.purchase_no.in_(purchase_nos),
            PostOvenAoiBoardResult.purchase_no.isnot(None),
            PostOvenAoiBoardResult.purchase_no != "",
        )
        .group_by(PostOvenAoiBoardResult.purchase_no, PostOvenAoiBoardResult.model_code)
        .all()
    )
    for pn, model, n in rows:
        pk = (pn or "").strip()
        mk = normalize_code(model)
        if pk and mk:
            out[(pk, mk)] = out.get((pk, mk), 0) + int(n or 0)
    return out


def boards_for_post_oven_purchase(
    db: Session,
    purchase_no: str,
    *,
    customer_id: str = "",
    model_code: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = True,
    limit: int = 5000,
) -> dict[str, Any]:
    """DIP 炉后 AOI 明细：合计 + PASS/FAIL + SMT 同款字段。"""
    from aoi_yield_export import (
        format_aoi_defect_items,
        format_aoi_defect_pairs,
        format_aoi_defect_phenomena,
    )
    from engineering_service import normalize_code
    from models import PostOvenAoiBoardResult
    from sqlalchemy import func as sa_func

    pn = (purchase_no or "").strip()
    mc = (model_code or "").strip()
    _ = (customer_id or "").strip()
    model_norm = normalize_code(mc) if mc else ""

    def _scoped_q():
        q = db.query(PostOvenAoiBoardResult).filter(PostOvenAoiBoardResult.purchase_no == pn)
        if mc:
            cand = q.all()
            ids = [
                r.id
                for r in cand
                if normalize_code(r.model_code) == model_norm or (r.model_code or "").strip() == mc
            ]
            if not ids:
                return db.query(PostOvenAoiBoardResult).filter(sa_func.false())
            return db.query(PostOvenAoiBoardResult).filter(PostOvenAoiBoardResult.id.in_(ids))
        return q

    result_u = sa_func.upper(PostOvenAoiBoardResult.result)
    total_n = int(_scoped_q().count() or 0)
    pass_n = int(_scoped_q().filter(result_u == "PASS").count() or 0)
    fail_n = int(_scoped_q().filter(result_u.in_(("FAIL", "FALL", "NG"))).count() or 0)

    items: list[dict] = []
    items_truncated = False
    result_filter = (result or "").strip().upper()
    kw = (keyword or "").strip()
    if include_items:
        q = _scoped_q()
        if kw:
            q = q.filter(PostOvenAoiBoardResult.barcode.like(f"%{kw}%"))
        if result_filter in ("FAIL", "FALL", "NG"):
            q = q.filter(result_u.in_(("FAIL", "FALL", "NG")))
        elif result_filter == "PASS":
            q = q.filter(result_u == "PASS")
        elif result_filter and result_filter not in ("ALL", ""):
            q = q.filter(result_u == result_filter)
        lim = max(1, min(int(limit or 5000), 20000))
        item_total = int(q.count() or 0)
        rows = (
            q.order_by(PostOvenAoiBoardResult.tested_at.desc(), PostOvenAoiBoardResult.id.desc())
            .limit(lim)
            .all()
        )
        items_truncated = item_total > len(rows)
        for r in rows:
            remark = (r.aoi_remark or r.defect_detail or "").strip()
            defect_summary = (r.defect_summary or "").strip() or (
                format_aoi_defect_summary(remark) or None
            )
            raw_for_ph = (r.defect_detail or remark or defect_summary or "").strip()
            items.append(
                {
                    "barcode": r.barcode,
                    "prod_no": r.prod_no or r.purchase_no,
                    "model_code": r.model_code,
                    "program_name": r.program_name,
                    "laser_date": r.laser_date,
                    "seq": r.seq,
                    "side": r.side,
                    "result": (
                        "FAIL" if (r.result or "").upper() in ("FALL", "NG") else (r.result or "")
                    ),
                    "ori_result": r.ori_result,
                    "manual_result": r.manual_result,
                    "machine": r.machine,
                    "site_no": r.site_no,
                    "line_name": r.line_name,
                    "point_qty": r.point_qty,
                    "bad_point_qty": r.bad_point_qty,
                    "aoi_remark": r.aoi_remark,
                    "defect_summary": defect_summary,
                    "defect_detail": r.defect_detail or remark or None,
                    "defect_phenomenon": format_aoi_defect_phenomena(raw_for_ph) or None,
                    "defect_pairs": format_aoi_defect_pairs(raw_for_ph) or None,
                    "defect_items": format_aoi_defect_items(raw_for_ph),
                    "tested_at": r.tested_at.isoformat() if r.tested_at else None,
                }
            )

    return {
        "purchase_no": pn,
        "total": total_n,
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unknown_count": max(0, total_n - pass_n - fail_n),
        "items_limit": limit,
        "items_truncated": items_truncated,
        "result_filter": result_filter or "",
        "model_code": mc or "",
        "items": items,
    }


def upsert_ems_boards(db: Session, payload: Any, meta: dict[str, str]) -> int:
    """写入 EMS 业务库 aoi_board_results，供进度/品质使用。

    挂单：有条码打印→打印权威；无打印（含自动码）→机台工单/批次。
    面别：一律程序名 T/B；机型优先程序名（自动码禁止用时间戳当料号）。
    """
    from aoi_match_service import (
        attach_from_payload,
        extract_model_code,
        is_auto_device_sn,
        is_placeholder_prod_no,
        normalize_loose,
    )
    from aoi_order_integrity import resolve_collect_purchase_no
    from laser_service import find_laser_batch_for_barcode
    from models import SrmOrder

    d = _as_dict(payload)
    barcodes = extract_barcodes(payload)
    if not barcodes and meta.get("pcb_seq"):
        barcodes = [meta["pcb_seq"].upper()]
    tested_at = _parse_tested_at(d) or datetime.utcnow()
    judgments = extract_aoi_judgments(payload, meta)
    result = judgments.get("final_result") or meta.get("result") or "UNKNOWN"
    # 本厂站位/线别优先用已解析 meta，避免空报文或旧智硕字段盖掉
    line_name = (
        meta.get("line_no")
        or _pick(d, "lineNo", "lineName", "line", "threadNo")
        or None
    )
    site_id = meta.get("site_id") or _pick(d, "siteNo", "siteId") or "AOI"
    prod_no = meta.get("prod_no") or _pick(
        d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder"
    )
    operator_no = (meta.get("operator_no") or "").strip() or None
    operator_name = (meta.get("operator_name") or "").strip() or None
    count = 0
    for code in barcodes:
        parsed = parse_pcba_barcode(code)
        barcode = (parsed["barcode"] if parsed else code).strip()
        # 客户板号保留原样大小写；标准镭雕再 upper
        if parsed:
            barcode = barcode.upper()

        batch = find_laser_batch_for_barcode(db, barcode)
        # 机台工单常在 meta.prod_no，报文体可能没有 prodNo；挂单前并入 payload
        meta_prod = (prod_no or "").strip()
        if meta_prod and is_placeholder_prod_no(meta_prod):
            meta_prod = ""
        attach_payload = d
        if meta_prod and not (
            _pick(d, "prodNo", "orderNo", "workOrder", "moNo", "planSeq", "custOrder") or ""
        ).strip():
            attach_payload = {**d, "prodNo": meta_prod}
        attach = attach_from_payload(db, attach_payload, barcode=barcode)
        bc_model = (extract_model_code(attach_payload, barcode=barcode) or "").strip()
        attach_model = (attach.get("model_code") or "").strip()
        attach_pn = (attach.get("purchase_no") or "").strip()
        if attach_pn and is_placeholder_prod_no(attach_pn):
            attach_pn = ""

        def _srm_purchase(cand: str) -> str:
            c = (cand or "").strip()
            if not c or is_placeholder_prod_no(c):
                return ""
            if db.query(SrmOrder.id).filter(SrmOrder.purchase_no == c).limit(1).first():
                return c
            return ""

        # 机台工单号若能对应 EMS 采购单，优先挂全连路
        device_pn = _srm_purchase(attach_pn) or _srm_purchase(meta_prod)
        # 解析不到 SRM 时仍保留机台工单号，避免维修台/带料订单列全空
        raw_pn = device_pn or attach_pn or meta_prod or ""
        auto_sn = is_auto_device_sn(barcode)
        batch_pn = (batch.purchase_no or "").strip() if batch else ""

        # 机型：程序名/条码料号；自动码禁止时间戳当料号
        prog_model = bc_model
        if auto_sn and prog_model and is_auto_device_sn(prog_model):
            prog_model = ""
        if auto_sn and attach_model and is_auto_device_sn(attach_model):
            attach_model = ""

        program_name = _pick(d, "programName", "program", "recipeName") or None
        if batch and batch_pn and not auto_sn:
            model_code = (batch.model_code or attach_model or prog_model or None) or (
                parsed["model_code_guess"] if parsed else None
            )
            purchase_no = resolve_collect_purchase_no(
                db,
                barcode=barcode,
                batch_pn=batch_pn,
                device_pn=device_pn or attach_pn,
                raw_pn=raw_pn,
                model_code=prog_model or (model_code or ""),
                program_name=program_name or "",
            )
            customer_id = (batch.customer_id or "").strip() or attach.get("customer_id")
            if (customer_id or "") == "barcode_print" and attach.get("customer_id"):
                customer_id = attach.get("customer_id")
        elif (
            not auto_sn
            and prog_model
            and attach_model
            and normalize_loose(prog_model) != normalize_loose(attach_model)
            and not device_pn
            and not meta_prod
        ):
            # 正式板码料号与机台工单推出料号冲突，且工单也挂不上：不写死错单
            model_code = prog_model
            purchase_no = resolve_collect_purchase_no(
                db,
                barcode=barcode,
                batch_pn="",
                device_pn="",
                raw_pn="",
                model_code=prog_model,
                program_name=program_name or "",
            )
            customer_id = None
        else:
            model_code = attach_model or prog_model or (
                None if auto_sn else (parsed["model_code_guess"] if parsed else None)
            )
            purchase_no = resolve_collect_purchase_no(
                db,
                barcode=barcode,
                batch_pn=batch_pn if not auto_sn else "",
                device_pn=device_pn or attach_pn,
                raw_pn=raw_pn,
                model_code=prog_model or (model_code or ""),
                program_name=program_name or "",
            )
            customer_id = attach.get("customer_id") if purchase_no else None
            if purchase_no and not model_code and not auto_sn:
                try:
                    from barcode_print_service import lookup_barcode as _pl

                    _pr = _pl(db, barcode)
                    if _pr.get("ok"):
                        model_code = (
                            (_pr.get("model_code") or _pr.get("pcba_code") or "").strip()
                            or model_code
                        )
                except Exception:
                    pass
            # 挂上后：展示机型以程序名为准；无机型则用订单料号
            if purchase_no and prog_model:
                model_code = prog_model
        remark = _pick(d, "remark", "memo", "note")
        defect_summary = format_aoi_defect_summary(remark) or None
        board = {
            "barcode": barcode,
            "product_name": attach.get("product_name")
            or _pick(d, "itemName", "productName", "itemNo")
            or None,
            "side": _resolve_aoi_side(d) or None,
            "result": result or "UNKNOWN",
            "ori_result": judgments.get("ori_result"),
            "manual_result": judgments.get("manual_result"),
            "machine": meta.get("machine_no")
            or _pick(d, "machineNo", "machine")
            or None,
            "line_name": line_name,
            "site_no": site_id,
            "operator_no": operator_no,
            "operator_name": operator_name,
            "prod_no": prod_no or None,
            "program_name": program_name,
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
            "purchase_no": purchase_no,
            "customer_id": customer_id,
        }
        _upsert_board(db, board)
        count += 1
        # 卡点回写：同单短时防抖，避免每板现算
        try:
            from stuck_snapshot_service import safe_touch_stuck

            if purchase_no:
                safe_touch_stuck(
                    db,
                    purchase_no=str(purchase_no),
                    model_code=str(model_code or ""),
                    debounce=True,
                )
        except Exception:
            pass
    if count:
        from database import suppress_data_revision

        with suppress_data_revision():
            db.commit()
    return count


def forward_upstream(path: str, body: Any, headers: Optional[dict] = None) -> dict[str, Any]:
    """仅当显式开启 forward_enabled 且配置了 forward_base 才外发；默认关闭。"""
    cfg = collector_cfg()
    base = (cfg.get("forward_base") or "").strip()
    if not cfg.get("forward_enabled") or not base:
        return {"ok": False, "status": None, "body": {"message": "forward disabled"}, "skipped": True}
    url = f"{base}/{path.lstrip('/')}"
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
        logger.warning("外发失败 %s: %s", url, e)
        return {"ok": False, "status": None, "body": {"message": str(e)}}


def handle_create_aoi_data(
    db: Session,
    payload: Any,
    *,
    client_ip: str = "",
    forward_headers: Optional[dict] = None,
) -> dict[str, Any]:
    """采集主入口：落 D 盘库 → EMS 库 → 可选外发 → 返回本地回执。"""
    cfg = collector_cfg()
    if not cfg["enabled"]:
        return {"result": 1, "taskID": "createAoiData", "message": "采集端已关闭"}

    meta = extract_meta(payload, client_ip=client_ip)
    op_no, op_name = resolve_aoi_operator(payload, forward_headers=forward_headers)
    if op_no:
        meta["operator_no"] = op_no
        meta["operator_name"] = op_name or op_no
    barcodes = extract_barcodes(payload)
    primary = barcodes[0] if barcodes else (meta.get("pcb_seq") or "")
    post_oven = is_post_oven_aoi(
        client_ip=client_ip,
        machine_no=meta.get("machine_no") or "",
        site_id=meta.get("site_id") or "",
        cfg=cfg,
    )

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
        note="post-oven→post_oven" if post_oven else "smt-aoi",
    )

    ems_n = 0
    try:
        if post_oven:
            ems_n = upsert_post_oven_scans(db, payload, meta)
        else:
            ems_n = upsert_ems_boards(db, payload, meta)
        if ems_n:
            mark_ems_upserted(row_id)
    except Exception:
        logger.exception(
            "写入 EMS %s 失败",
            "炉后AOI process_scan" if post_oven else "aoi_board_results",
        )
        # 不阻断本机回执
        try:
            db.rollback()
        except Exception:
            pass

    local_ack = {
        "result": 0,
        "taskID": "createAoiData",
        "message": "EMS采集已接收" + ("（炉后AOI）" if post_oven else ""),
        "errcode": "",
        "_ems": {
            "ingest_id": row_id,
            "ems_upserted": ems_n,
            "map_to": "post_oven" if post_oven else "smt_aoi",
            "forward_ok": False,
            "forward_async": False,
            "db": str(cfg["db_path"]),
        },
    }

    # 默认不外发；仅显式 forward_enabled 时才双写上游
    do_forward = bool(cfg.get("forward_enabled"))
    if post_oven and not cfg.get("post_oven_forward_enabled", False):
        do_forward = False
    if not do_forward:
        local_ack["_ems"]["forward_skipped"] = "post_oven" if post_oven else "disabled"
        return local_ack

    # 异步外发：不占用请求线程（可达 15s），避免堵死明细/进度
    if cfg.get("forward_async", True):
        headers_copy = dict(forward_headers or {})
        payload_ref = payload

        def _forward_bg() -> None:
            try:
                fwd = forward_upstream("createAOIData", payload_ref, headers_copy)
                update_forward(
                    row_id,
                    forward_ok=bool(fwd.get("ok")),
                    forward_status=fwd.get("status"),
                    forward_body=json.dumps(fwd.get("body"), ensure_ascii=False, default=str),
                )
            except Exception:
                logger.exception("AOI 异步外发失败 ingest_id=%s", row_id)

        threading.Thread(target=_forward_bg, name=f"aoi-fwd-{row_id}", daemon=True).start()
        local_ack["_ems"]["forward_async"] = True
        return local_ack

    fwd = forward_upstream("createAOIData", payload, forward_headers)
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


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _issue_aoi_token(user_no: str) -> str:
    header = _b64url(b'{"typ":"JWT","alg":"HS256"}')
    payload = _b64url(
        json.dumps(
            {"exp": int(time.time()) + 86400 * 365, "username": user_no},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    sig = _b64url(
        hmac.new(
            _AOI_TOKEN_SECRET, f"{header}.{payload}".encode("utf-8"), hashlib.sha256
        ).digest()
    )
    return f"{header}.{payload}.{sig}"


def _b64url_decode(raw: str) -> bytes:
    s = (raw or "").strip()
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def _decode_aoi_token_user(token: str) -> str:
    """从机台登录 token 解出工号；验签失败仍尽量读 payload（兼容旧票）。"""
    parts = (token or "").strip().split(".")
    if len(parts) != 3:
        return ""
    header, payload, sig = parts
    try:
        expect = _b64url(
            hmac.new(
                _AOI_TOKEN_SECRET, f"{header}.{payload}".encode("utf-8"), hashlib.sha256
            ).digest()
        )
        if not hmac.compare_digest(expect, sig):
            logger.warning("AOI token 验签失败，仍尝试读取工号")
    except Exception:
        logger.exception("AOI token 验签异常")
    try:
        data = json.loads(_b64url_decode(payload).decode("utf-8"))
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("username") or data.get("userNo") or data.get("user") or "").strip()


def resolve_aoi_operator(
    payload: Any,
    *,
    forward_headers: Optional[dict] = None,
) -> tuple[str, str]:
    """解析测试员工号/姓名：报文 > token > 本系统用户名。"""
    d = _as_dict(payload)
    user_no = _pick(d, "userNo", "UserNo", "username", "userName", "user", "operatorNo", "opNo")
    display = _pick(d, "userName", "displayName", "operatorName", "opName", "operator")
    if not user_no and forward_headers:
        token = ""
        for k, v in (forward_headers or {}).items():
            if str(k).lower() in ("token", "authorization") and v:
                token = str(v).strip()
                break
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        user_no = _decode_aoi_token_user(token)
    if not user_no:
        return "", ""
    if display and display != user_no:
        return user_no, display
    cfg = collector_cfg()
    for item in cfg.get("local_mes_users") or []:
        if not isinstance(item, dict):
            continue
        u = str(item.get("user_no") or item.get("userNo") or item.get("username") or "").strip()
        if u == user_no:
            name = str(item.get("display_name") or item.get("name") or u).strip() or u
            return user_no, name
    try:
        from database import SessionLocal
        from user_service import get_user_by_username

        db = SessionLocal()
        try:
            row = get_user_by_username(db, user_no)
            if row:
                return user_no, (row.display_name or user_no).strip() or user_no
        finally:
            db.close()
    except Exception:
        logger.exception("AOI 工号查姓名失败 user=%s", user_no)
    return user_no, user_no


def _payload_dict(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def _local_mes_user(payload: Any) -> tuple[bool, str, str]:
    """校验 AOI 工号密码。返回 (ok, user_no, display_name)。

    优先本地白名单（产线临时号），否则验 EMS 用户表（网页能登的账号均可）。
    """
    d = _payload_dict(payload)
    user_no = str(_pick(d, "userNo", "UserNo", "username", "userName", "user") or "").strip()
    password = str(_pick(d, "password", "Password", "pwd", "passWord") or "")
    if not user_no:
        return False, "", ""

    cfg = collector_cfg()
    for item in cfg.get("local_mes_users") or []:
        if not isinstance(item, dict):
            continue
        u = str(item.get("user_no") or item.get("userNo") or item.get("username") or "").strip()
        p = str(item.get("password") or "")
        if u and u == user_no and p == password:
            name = str(item.get("display_name") or item.get("name") or u).strip() or u
            return True, user_no, name

    if cfg.get("local_mes_accept_ems_users", True):
        try:
            from database import SessionLocal
            from user_service import get_user_by_username, verify_password

            db = SessionLocal()
            try:
                row = get_user_by_username(db, user_no)
                if row and verify_password(password, row.password_hash or ""):
                    return True, user_no, (row.display_name or user_no).strip() or user_no
            finally:
                db.close()
        except Exception:
            logger.exception("AOI 本地登录查 EMS 用户失败 user=%s", user_no)
    return False, user_no, ""


def handle_client_login(payload: Any) -> dict[str, Any]:
    """AOI 登录：EMS 本地验号（msgId/token/msgStr 协议）。"""
    cfg = collector_cfg()
    if not cfg.get("local_mes_enabled", True):
        return proxy_upstream("clientLogin", payload)

    ok, user_no, display = _local_mes_user(payload)
    if not ok:
        return {"msgId": 1, "msgStr": "UserNo or password error"}
    company = cfg.get("local_mes_company") or "EMS"
    org = cfg.get("local_mes_org") or "景立创"
    msg = f"{display}|ems|{user_no}|{company}|{org}|||null|0"
    return {"msgId": 0, "msgStr": msg, "token": _issue_aoi_token(user_no)}


def handle_get_relation(payload: Any) -> dict[str, Any]:
    """获拼版码：本地放行，条码原样返回。"""
    cfg = collector_cfg()
    if not cfg.get("local_mes_enabled", True):
        return proxy_upstream("getRelationPcbSeqAndSn", payload)

    d = _payload_dict(payload)
    pcb = _pick(d, "pcbSeq", "mpcbSeq", "barcode", "barCode", "sn", "SN")
    codes = extract_barcodes(payload) or ([pcb] if pcb else [])
    primary = codes[0] if codes else (pcb or "")
    return {
        "msgId": 0,
        "msgStr": "OK",
        "pcbSeq": primary,
        "mpcbSeq": primary,
        "snList": codes or ([primary] if primary else [""]),
    }


def handle_check_route(payload: Any) -> dict[str, Any]:
    """过站检查：本地放行（DIP 炉后由 createAOIData 记后焊）。"""
    cfg = collector_cfg()
    if not cfg.get("local_mes_enabled", True):
        return proxy_upstream("checkRoute", payload)

    d = _payload_dict(payload)
    pcb = _pick(d, "pcbSeq", "mpcbSeq", "barcode", "barCode", "sn", "SN")
    codes = extract_barcodes(payload) or ([pcb] if pcb else [])
    primary = codes[0] if codes else (pcb or "")
    return {
        "msgId": 0,
        "msgStr": "OK",
        "mpcbSeq": primary,
        "snList": codes or ([primary] if primary else [""]),
    }


def proxy_upstream(
    path: str,
    payload: Any,
    *,
    forward_headers: Optional[dict] = None,
) -> Any:
    """登录 / 拼版 / 过站：local_mes 关闭时才走外发（默认关闭）。"""
    fwd = forward_upstream(path, payload if payload is not None else {}, forward_headers)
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
