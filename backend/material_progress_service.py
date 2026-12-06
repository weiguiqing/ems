"""仓库「物料进度」：按订单行看齐套/库存→锁料→SMT/DIP/组装调拨。

卡点唯一链（与齐套口径一致）：库存不够待入库 → 待齐套运算 → 待锁料 → 发料/领用 → 齐备。
入库汇合只作操作入口，不参与卡点。
默认按生产指挥台节拍（已排日计划 / 今日优先 / 加急顺序）；可选按下达时间。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import case
from sqlalchemy.orm import Session

from models import ProductionOrder, SrmOrder


def _fmt_released_at(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    text = str(value).strip()
    return text.replace(" ", "T")[:19] if text else ""


def _pick_done(status: str) -> bool:
    return (status or "").strip() in ("issued",)


def _pick_label(status: str, label: str, *, empty: str = "—") -> str:
    st = (status or "").strip()
    lab = (label or "").strip()
    if lab:
        return lab
    if st == "open":
        return "未发"
    if st == "partial":
        return "发料中"
    if st == "ready":
        return "待领用"
    if st == "issued":
        return "已领用"
    return empty


def compute_material_stuck(row: dict[str, Any]) -> tuple[str, str]:
    """返回 (stuck_code, stuck_label)。

    链：齐套 → 锁料 → 有工艺段的调拨/领用 → 齐备。
    pick_smt/dip/assy 为空 = 本单无该段（不卡）；只有有状态的段才参与卡点。
    """
    kit = (row.get("mc_kit_status") or "").strip().lower()
    if kit in ("", "pending", "none", "na"):
        return "kit", "待齐套运算"
    # 欠料/部分齐：库存不够，卡「待入库」
    if kit in ("shortage", "short", "unkit", "partial"):
        return "inbound", "待入库"

    lock = (row.get("material_lock_status") or "").strip().lower()
    if lock in ("", "none", "unlocked", "pending"):
        return "lock", "待锁料"

    for key, code, title in (
        ("pick_smt", "smt", "SMT调拨"),
        ("pick_dip", "dip", "DIP调拨"),
        ("pick_assy", "assy", "组装调拨"),
    ):
        st = (row.get(key) or "").strip()
        if not st:
            # 空 = 无此工艺段 / 列表不展示，不卡住点
            continue
        # issued=车间已领用；ready=已入线边待车间领用——仓库侧均已齐备，不卡「待领用」
        if _pick_done(st) or st == "ready":
            continue
        lab = _pick_label(st, row.get(f"{key}_label") or "")
        if st == "open":
            return code, f"待{title}"
        if st == "partial":
            return code, lab if lab and lab != "—" else f"{title}中"
        return code, lab if lab and lab != "—" else f"待{title}"

    if int(row.get("mo_id") or 0) <= 0:
        return "mo", "待下达加工单"
    return "done", "物料齐备"


def list_material_progress(
    db: Session,
    *,
    keyword: str = "",
    customer_id: str = "",
    workorder_filter: str = "has",
    completed: str = "incomplete",
    stuck: str = "all",
    beat: str = "command",
    so_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """分页物料进度。复用订单序列化（含 pick/kit/lock），再补汇合与卡点。

    beat=command：按生产指挥台节拍排（已排日计划/今日优先/加急顺序）；
    beat=released：按加工单下达时间（旧口径）。
    """
    from pmc_beat_service import attach_pmc_beat, beat_sort_key_for_order, sort_items_by_pmc_beat
    from routers.orders import _apply_filters, _ensure_so_progress, _serialize_orders

    if so_id and int(so_id) > 0:
        try:
            _ensure_so_progress(db, int(so_id))
        except Exception:
            pass

    q = _apply_filters(
        db,
        db.query(SrmOrder),
        keyword,
        completed,
        "",
        "",
        "",
        "all",
        customer_id,
        "all",
        new_only=False,
        biz_kind="processing",
        workorder_filter=workorder_filter or "has",
        date_field="purchase",
        device_data="all",
    )
    if so_id and int(so_id) > 0:
        prefix = f"ems_so|{int(so_id)}|"
        q = q.filter(SrmOrder.line_key.like(f"{prefix}%"))

    # 下达时间 = 加工单创建时间（PMC 下达）；未关联加工单排最后
    # mo_no 唯一，outerjoin 不扩行
    q = q.outerjoin(ProductionOrder, ProductionOrder.mo_no == SrmOrder.workorder_no)
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 50), 200))
    beat_mode = (beat or "command").strip().lower()
    use_command_beat = beat_mode in ("command", "pmc", "today", "plan", "1", "true")

    # 节拍排序需先取匹配集再内存排序分页（仓库侧量级可接受）
    if use_command_beat:
        orders_all = q.all()
        mo_nos_all = {
            (getattr(o, "workorder_no", None) or "").strip()
            for o in orders_all
            if (getattr(o, "workorder_no", None) or "").strip()
        }
        released_at_by_mo: dict[str, Any] = {}
        mo_id_by_no: dict[str, int] = {}
        if mo_nos_all:
            for mo_id, mo_no, created in (
                db.query(ProductionOrder.id, ProductionOrder.mo_no, ProductionOrder.created_at)
                .filter(ProductionOrder.mo_no.in_(list(mo_nos_all)))
                .all()
            ):
                key = (mo_no or "").strip()
                if not key:
                    continue
                released_at_by_mo[key] = created
                mo_id_by_no[key] = int(mo_id or 0)
        from pmc_beat_service import build_pmc_beat_index

        beat_index = build_pmc_beat_index(db)
        ranked = []
        for o in orders_all:
            mo_no = (getattr(o, "workorder_no", None) or "").strip()
            mo_id = mo_id_by_no.get(mo_no, 0)
            pn = (getattr(o, "purchase_no", None) or "").strip()
            # so_id 从 line_key ems_so|{id}| 解析
            sid = 0
            lk = (getattr(o, "line_key", None) or "").strip()
            if lk.startswith("ems_so|"):
                parts = lk.split("|")
                if len(parts) >= 2 and parts[1].isdigit():
                    sid = int(parts[1])
            ranked.append(
                (
                    beat_sort_key_for_order(
                        beat_index,
                        mo_id=mo_id,
                        mo_no=mo_no,
                        so_id=sid,
                        purchase_no=pn,
                        released_at=released_at_by_mo.get(mo_no),
                        order_id=int(getattr(o, "id") or 0),
                    ),
                    o,
                )
            )
        ranked.sort(key=lambda x: x[0])
        total = len(ranked)
        # beat=today：只保留今日有计划的
        if beat_mode in ("today",):
            kept = []
            for key, o in ranked:
                # key[1]==0 表示今日有计划
                if key[1] == 0:
                    kept.append((key, o))
            ranked = kept
            total = len(ranked)
        page_rows = ranked[(page - 1) * page_size : page * page_size]
        orders = [o for _, o in page_rows]
    else:
        total = int(q.count())
        orders = (
            q.order_by(
                case((ProductionOrder.created_at.is_(None), 1), else_=0).asc(),
                ProductionOrder.created_at.desc(),
                SrmOrder.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )

    serialized = _serialize_orders(
        orders, db, include_device_stats=False, include_live_kit=False, lean=True
    )

    # 下达时间 = 加工单创建时间；进度行 lean 序列化常只有 workorder_no、无 mo_no
    released_by_mo: dict[str, str] = {}
    mo_id_by_no: dict[str, int] = {}
    mo_nos = {
        (getattr(o, "workorder_no", None) or "").strip()
        for o in orders
        if (getattr(o, "workorder_no", None) or "").strip()
    }
    if mo_nos:
        for mo_id, mo_no, created in (
            db.query(ProductionOrder.id, ProductionOrder.mo_no, ProductionOrder.created_at)
            .filter(ProductionOrder.mo_no.in_(list(mo_nos)))
            .all()
        ):
            key = (mo_no or "").strip()
            if not key:
                continue
            released_by_mo[key] = _fmt_released_at(created)
            mo_id_by_no[key] = int(mo_id or 0)

    items: list[dict[str, Any]] = []
    stuck_filter = (stuck or "all").strip().lower()
    for o in serialized:
        d = o.model_dump() if hasattr(o, "model_dump") else dict(o)
        pn = (d.get("purchase_no") or "").strip()
        mo_no = (d.get("mo_no") or d.get("workorder_no") or "").strip()
        mo_id = int(d.get("mo_id") or 0) or mo_id_by_no.get(mo_no, 0)
        d["mo_no"] = mo_no
        d["mo_id"] = mo_id or None
        code, label = compute_material_stuck(d)
        d["material_stuck"] = code
        d["material_stuck_label"] = label
        # 仅有状态时规范化文案；空状态勿写成「—」，否则前端会当真标签盖住「调拨」
        for _pk in ("pick_smt", "pick_dip", "pick_assy"):
            _st = (d.get(_pk) or "").strip()
            _lab_key = f"{_pk}_label"
            if _st:
                d[_lab_key] = _pick_label(_st, d.get(_lab_key) or "")
            else:
                d[_lab_key] = ""
        if stuck_filter and stuck_filter != "all":
            if stuck_filter == "open" and code == "done":
                continue
            if stuck_filter not in ("open", "all") and code != stuck_filter:
                continue
        # 入库列只作入口文案：欠料→去入库，否则入库
        inbound_lab = "去入库" if code == "inbound" else "入库"
        items.append(
            {
                "id": d.get("id"),
                "line_key": d.get("line_key") or "",
                "purchase_no": pn,
                "so_id": d.get("so_id"),
                "customer_code": d.get("customer_code") or "",
                "customer_name": d.get("customer_name") or "",
                "product_goods_no": d.get("product_goods_no") or "",
                "product_goods_name": d.get("product_goods_name") or "",
                "batch_pur_qty": d.get("batch_pur_qty") or 0,
                "mo_id": mo_id or None,
                "mo_no": mo_no,
                "released_at": released_by_mo.get(mo_no)
                or (d.get("pmc_released_at") or "").strip()
                or "",
                "inbound_hub_status": "need" if code == "inbound" else "ok",
                "inbound_hub_status_label": inbound_lab,
                "mc_kit_status": d.get("mc_kit_status") or "",
                "mc_kit_status_label": d.get("mc_kit_status_label") or "",
                "material_lock_status": d.get("material_lock_status") or "",
                "material_lock_status_label": d.get("material_lock_status_label") or "",
                "material_lock_no": d.get("material_lock_no") or "",
                "pick_smt": d.get("pick_smt") or "",
                "pick_smt_label": d.get("pick_smt_label") or "",
                "pick_smt_doc_id": int(d.get("pick_smt_doc_id") or 0),
                "pick_dip": d.get("pick_dip") or "",
                "pick_dip_label": d.get("pick_dip_label") or "",
                "pick_dip_doc_id": int(d.get("pick_dip_doc_id") or 0),
                "pick_assy": d.get("pick_assy") or "",
                "pick_assy_label": d.get("pick_assy_label") or "",
                "pick_assy_doc_id": int(d.get("pick_assy_doc_id") or 0),
                "material_stuck": code,
                "material_stuck_label": label,
            }
        )

    attach_pmc_beat(db, items)
    if use_command_beat:
        # 页内再稳一次顺序（与指挥台一致）
        items = sort_items_by_pmc_beat(items)

    # stuck=open 在内存过滤后 total 用原 total；精确分页成本高，MVP 用页内过滤提示
    return {
        "items": items,
        "total": total,
        "beat": "command" if use_command_beat else "released",
        "page": page,
        "page_size": page_size,
    }
