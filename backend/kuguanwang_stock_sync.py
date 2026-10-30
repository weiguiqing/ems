"""库管王库存数量快照 → EMS WarehouseMaterial（按客户货主）。

数据源：infoGoods/GetPage 的 availableNumber / whNumber + whName。
货主策略：
- 仓名含客户码（如 A061物料仓 / A103(YB21)…）→ customer_id = Axxx
- 厂内仓（景立创/钢网治具/半成品等无客户码）→ customer_id = internal
- 不再把全部库存堆进笼统 kgw；全量同步后清掉旧 kgw 快照，避免齐套双计

订单维度：库存挂在客户货主上；具体哪张 SO 用订单号 + 客户货主追溯（不在库存行挂 so_id）。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from kuguanwang_client import KuguanwangClient
from models import ErpCustomer, WarehouseMaterial

logger = logging.getLogger(__name__)

KGW_OWNER_ID = "kgw"
KGW_OWNER_NAME = "库管王"
INTERNAL_OWNER_ID = "internal"
INTERNAL_OWNER_NAME = "自购/厂内"

# 仓名中的客户码：A061、A103 …
_CUSTOMER_CODE_RE = re.compile(r"A\d{2,4}", re.IGNORECASE)
_REMARK_PREFIX = "kgw_import"


def _now() -> datetime:
    return datetime.utcnow()


def _s(v: Any, limit: int = 0) -> str:
    t = "" if v is None else str(v).strip()
    if limit and len(t) > limit:
        return t[:limit]
    return t


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def owner_from_wh_name(wh_name: str) -> tuple[str, str]:
    """仓名 → (customer_id, 展示用仓名片段)。

    返回的 customer_id：客户码大写，或 internal。
    """
    name = _s(wh_name)
    if not name:
        return INTERNAL_OWNER_ID, ""
    m = _CUSTOMER_CODE_RE.search(name)
    if m:
        return m.group(0).upper(), name
    return INTERNAL_OWNER_ID, name


def _customer_name_map(db: Session) -> dict[str, str]:
    out: dict[str, str] = {INTERNAL_OWNER_ID: INTERNAL_OWNER_NAME, KGW_OWNER_ID: KGW_OWNER_NAME}
    for row in db.query(ErpCustomer.code, ErpCustomer.short_name, ErpCustomer.name).all():
        code = _s(row.code).upper()
        if not code:
            continue
        out[code] = _s(row.short_name or row.name or code) or code
    return out


def _clear_kgw_snapshot(db: Session) -> int:
    """清掉历史笼统 kgw 快照，避免与按客户落账双计。"""
    rows = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == KGW_OWNER_ID)
        .all()
    )
    n = 0
    for row in rows:
        if abs(float(row.qty or 0)) > 1e-12 or abs(float(row.locked_qty or 0)) > 1e-12:
            row.qty = 0.0
            row.locked_qty = 0.0
            row.updated_at = _now()
            row.remark = _s(f"{_REMARK_PREFIX} cleared_legacy_kgw", 256)
            n += 1
    return n


def _zero_stale_import_rows(db: Session, kept: set[tuple[str, str]]) -> int:
    """全量同步后，把本次未再写入的旧 kgw_import 行清零。"""
    rows = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.remark.like(f"{_REMARK_PREFIX}%"))
        .all()
    )
    n = 0
    for row in rows:
        key = ((row.customer_id or "").strip(), (row.material_code or "").strip())
        if key in kept:
            continue
        if row.customer_id == KGW_OWNER_ID:
            continue  # 已由 _clear_kgw_snapshot 处理
        if abs(float(row.qty or 0)) < 1e-12 and abs(float(row.locked_qty or 0)) < 1e-12:
            continue
        row.qty = 0.0
        row.updated_at = _now()
        row.remark = _s(f"{_REMARK_PREFIX} stale_zeroed", 256)
        n += 1
    return n


def sync_stock_qty(
    db: Session,
    client: KuguanwangClient,
    *,
    page_size: int = 200,
    max_pages: int = 0,
    start_page: int = 1,
    only_nonzero: bool = True,
    commit_every: int = 500,
    clear_legacy_kgw: bool = True,
) -> dict[str, int]:
    """从库管王货品分页同步可用库存到 WarehouseMaterial（按仓名解析货主）。"""
    name_map = _customer_name_map(db)
    # (owner, material_code) → 聚合行
    bucket: dict[tuple[str, str], dict[str, Any]] = {}
    fetched = nonzero = skipped = 0
    owner_hits: dict[str, int] = {}

    for raw in client.iter_goods(page_size=page_size, max_pages=max_pages, start_page=start_page):
        fetched += 1
        code = _s(raw.get("goodsSerial") or raw.get("id"), 128)
        if not code:
            skipped += 1
            continue
        qty = _f(raw.get("availableNumber"))
        if qty == 0:
            qty = _f(raw.get("whNumber"))
        if qty > 0:
            nonzero += 1
        if only_nonzero and qty <= 0:
            skipped += 1
            continue

        wh_name = _s(raw.get("whName"))
        owner, wh_label = owner_from_wh_name(wh_name)
        owner_hits[owner] = owner_hits.get(owner, 0) + 1
        key = (owner, code)
        cur = bucket.get(key)
        if not cur:
            bucket[key] = {
                "owner": owner,
                "code": code,
                "qty": qty,
                "material_name": _s(raw.get("goodsName") or raw.get("name"), 256),
                "spec": _s(raw.get("specValue") or raw.get("extSpecValue"), 512),
                "unit": _s(raw.get("unit") or "PCS", 16) or "PCS",
                "wh_names": [wh_label] if wh_label else [],
                "avail": _f(raw.get("availableNumber")),
                "wh_number": _f(raw.get("whNumber")),
                "goods_id": raw.get("id"),
            }
        else:
            cur["qty"] = float(cur["qty"]) + qty
            if wh_label and wh_label not in cur["wh_names"]:
                cur["wh_names"].append(wh_label)
            if not cur.get("material_name"):
                cur["material_name"] = _s(raw.get("goodsName") or raw.get("name"), 256)

        if commit_every and fetched % commit_every == 0:
            logger.info(
                "库存同步扫描: fetched=%s nonzero=%s bucket=%s owners=%s",
                fetched,
                nonzero,
                len(bucket),
                len(owner_hits),
            )

    created = updated = 0
    kept: set[tuple[str, str]] = set()
    written = 0
    for (owner, code), item in bucket.items():
        cname = name_map.get(owner) or (INTERNAL_OWNER_NAME if owner == INTERNAL_OWNER_ID else owner)
        row = (
            db.query(WarehouseMaterial)
            .filter(
                WarehouseMaterial.customer_id == owner,
                WarehouseMaterial.material_code == code,
            )
            .first()
        )
        if not row:
            row = WarehouseMaterial(
                customer_id=owner,
                customer_name=cname,
                material_code=code,
            )
            db.add(row)
            created += 1
        else:
            updated += 1

        row.customer_name = cname
        row.material_name = item.get("material_name") or None
        row.spec = item.get("spec") or None
        row.unit = item.get("unit") or "PCS"
        row.qty = round(float(item["qty"]), 4)
        whs = " / ".join(item.get("wh_names") or [])[:120]
        row.remark = _s(
            f"{_REMARK_PREFIX} owner={owner} wh={whs} "
            f"avail={item.get('avail')} whNumber={item.get('wh_number')} "
            f"goodsId={item.get('goods_id')}",
            256,
        )
        row.excel_synced_at = _now()
        row.updated_at = _now()
        kept.add((owner, code))
        written += 1
        if commit_every and written % commit_every == 0:
            db.commit()
            logger.info(
                "库存同步写入: written=%s created=%s updated=%s",
                written,
                created,
                updated,
            )

    cleared_kgw = 0
    stale_zeroed = 0
    # 仅全量（max_pages=0）时清旧快照，避免灰度限页误清
    if clear_legacy_kgw and not max_pages:
        cleared_kgw = _clear_kgw_snapshot(db)
        stale_zeroed = _zero_stale_import_rows(db, kept)

    db.flush()
    top_owners = sorted(owner_hits.items(), key=lambda x: -x[1])[:20]
    return {
        "fetched": fetched,
        "nonzero": nonzero,
        "skipped": skipped,
        "bucket": len(bucket),
        "created": created,
        "updated": updated,
        "cleared_kgw": cleared_kgw,
        "stale_zeroed": stale_zeroed,
        "start_page": start_page,
        "owner_kinds": len(owner_hits),
        "top_owners": {k: v for k, v in top_owners},
    }
