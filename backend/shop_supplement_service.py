"""车间申补：生产超损补料 / 维修坏料补料；制单 → 一级(部门主管) → 二级(PMC/经理) → 推仓。"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    AppSetting,
    BoardRepairTicket,
    ProdMaterialDoc,
    ProdMaterialLine,
    ProductionBarcode,
    ProductionOrder,
    SmtBindRecord,
    User,
)
from sqlalchemy import or_

# loss=生产超损补料（可不挂维修票） / repair_fail=维修坏料补料（必须挂票）
CATEGORY_LOSS = "loss"
CATEGORY_REPAIR_FAIL = "repair_fail"
CATEGORY_LABELS = {
    CATEGORY_LOSS: "生产超损补料",
    CATEGORY_REPAIR_FAIL: "维修坏料补料",
}

SHOP_SEGMENTS: dict[str, dict[str, str]] = {
    "smt_repair": {"label": "SMT维修", "mount": "SMT"},
    "dip_solder": {"label": "DIP执锡维修", "mount": "DIP"},
    "board_func": {"label": "单板功能维修", "mount": "DIP"},
    "board_qa": {"label": "单板QA检验维修", "mount": "DIP"},
    "assy_loss": {"label": "整机组装补料", "mount": "ASSY"},
    "assy_repair": {"label": "整机不良维修", "mount": "ASSY"},
    # 工单申补：按加工单申领补料（非维修台）；入 SMT 线边
    "mo_supp": {"label": "工单申补", "mount": "SMT"},
}

SOURCE_SHOP = "shop_supp"
L1_SETTING_KEY = "shop_supp_l1_approvers"
L2_SETTING_KEY = "shop_supp_l2_approvers"
SHOP_SUPP_PATH = "/production/shop-supplements"

STATUS_LABELS = {
    "draft": "待一级审核",
    "l1_ok": "待二级审核",
    "audited": "已推仓待发",
    "received": "仓已发出",
    "confirmed": "已入线边",
    "void": "作废",
}

# 维修台视角进度（tone: pending / wait_wh / shipping / arrived / picked / void / info）
# confirmed 入线边后按是否部门领用再分 arrived / picked，rank 用下列键
_REPAIR_PROGRESS_RANK = {
    "draft": 1,
    "l1_ok": 2,
    "audited": 3,
    "received": 4,
    "confirmed": 5,  # 兼容旧调用
    "arrived": 5,  # 已入线边、待领用
    "picked": 6,  # 已领用
}


def _now() -> datetime:
    return datetime.utcnow()


def segment_options() -> list[dict[str, str]]:
    return [{"code": k, "label": v["label"], "mount": v["mount"]} for k, v in SHOP_SEGMENTS.items()]


def category_options() -> list[dict[str, str]]:
    return [{"code": k, "label": v} for k, v in CATEGORY_LABELS.items()]


def normalize_category(raw: str) -> str:
    t = (raw or "").strip().lower()
    if t in ("loss", "超损", "生产超损", "生产超损补料"):
        return CATEGORY_LOSS
    if t in ("repair_fail", "repair", "坏料", "维修坏料", "维修坏料补料"):
        return CATEGORY_REPAIR_FAIL
    raise ValueError("类别须为：生产超损补料 / 维修坏料补料")


def normalize_segment(raw: str) -> str:
    t = (raw or "").strip()
    aliases = {
        "smt": "smt_repair",
        "dip": "dip_solder",
        "assy": "assy_repair",
        "整机": "assy_repair",
        "test": "board_func",
        "单板测试": "board_func",
        "测试": "board_func",
        "单板功能": "board_func",
        "单板功能维修": "board_func",
        "工单申补": "mo_supp",
        "mo": "mo_supp",
        "workorder": "mo_supp",
        "wo_supp": "mo_supp",
    }
    key = t.lower()
    key = aliases.get(key) or aliases.get(t) or key
    if key not in SHOP_SEGMENTS:
        raise ValueError("请选择有效工段")
    return key


def mount_of_segment(segment: str) -> str:
    return SHOP_SEGMENTS.get(segment, {}).get("mount") or "SMT"


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if not row or not (row.value_json or "").strip():
        return default
    try:
        return json.loads(row.value_json)
    except Exception:
        return default


def set_setting(db: Session, key: str, value: Any, *, user: str = "") -> dict[str, Any]:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    payload = json.dumps(value, ensure_ascii=False)
    if not row:
        row = AppSetting(key=key, value_json=payload)
        db.add(row)
    else:
        row.value_json = payload
    row.updated_by = (user or "").strip()[:64]
    row.updated_at = _now()
    db.flush()
    return {"key": key, "value": value}


# 可勾选的推送角色（与 users.role 对齐）
APPROVER_ROLE_OPTIONS: list[dict[str, str]] = [
    {"code": "production", "label": "生产"},
    {"code": "floor", "label": "现场"},
    {"code": "planner", "label": "计划"},
    {"code": "pmc", "label": "PMC"},
    {"code": "quality", "label": "品质"},
    {"code": "warehouse", "label": "仓库"},
    {"code": "admin", "label": "管理员"},
]

DEFAULT_L1_ROLES = ("production", "floor")
DEFAULT_L2_ROLES = ("pmc",)


def _clean_str_list(values: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for u in values or []:
        s = str(u).strip()
        if not s:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(s)
    return cleaned


def _parse_approver_cfg(raw: Any) -> dict[str, list[str]]:
    """兼容旧版仅 usernames 列表 / {usernames}。"""
    roles: list[str] = []
    users: list[str] = []
    if isinstance(raw, list):
        users = _clean_str_list([str(x) for x in raw])
    elif isinstance(raw, dict):
        roles = _clean_str_list(
            [str(x) for x in (raw.get("roles") or raw.get("role") or [])]
        )
        users = _clean_str_list(
            [str(x) for x in (raw.get("usernames") or raw.get("users") or [])]
        )
    return {"roles": [r.lower() for r in roles], "usernames": users}


def get_approver_cfg(db: Session, key: str) -> dict[str, list[str]]:
    return _parse_approver_cfg(get_setting(db, key, {}))


def set_approver_cfg(
    db: Session,
    key: str,
    *,
    roles: list[str] | None = None,
    usernames: list[str] | None = None,
    user: str = "",
) -> dict[str, list[str]]:
    allowed = {o["code"] for o in APPROVER_ROLE_OPTIONS}
    clean_roles = [r.lower() for r in _clean_str_list(roles) if r.lower() in allowed]
    clean_users = _clean_str_list(usernames)
    payload = {"roles": clean_roles, "usernames": clean_users}
    set_setting(db, key, payload, user=user)
    return payload


def get_l1_approver_cfg(db: Session) -> dict[str, list[str]]:
    cfg = get_approver_cfg(db, L1_SETTING_KEY)
    if not cfg["roles"] and not cfg["usernames"]:
        return {"roles": list(DEFAULT_L1_ROLES), "usernames": []}
    return cfg


def get_l2_approver_cfg(db: Session) -> dict[str, list[str]]:
    cfg = get_approver_cfg(db, L2_SETTING_KEY)
    if not cfg["roles"] and not cfg["usernames"]:
        return {"roles": list(DEFAULT_L2_ROLES), "usernames": []}
    return cfg


# 兼容旧调用名
def get_l1_approvers(db: Session) -> list[str]:
    return list(get_l1_approver_cfg(db).get("usernames") or [])


def get_l2_approvers(db: Session) -> list[str]:
    return list(get_l2_approver_cfg(db).get("usernames") or [])


def set_l1_approvers(
    db: Session,
    usernames: list[str] | None = None,
    *,
    roles: list[str] | None = None,
    user: str = "",
) -> dict[str, list[str]]:
    return set_approver_cfg(db, L1_SETTING_KEY, roles=roles, usernames=usernames, user=user)


def set_l2_approvers(
    db: Session,
    usernames: list[str] | None = None,
    *,
    roles: list[str] | None = None,
    user: str = "",
) -> dict[str, list[str]]:
    return set_approver_cfg(db, L2_SETTING_KEY, roles=roles, usernames=usernames, user=user)


def _fallback_admin_users() -> list[str]:
    return ["wgq", "admin", "dx001", "10033"]


def resolve_recipients_from_cfg(db: Session, cfg: dict[str, list[str]]) -> list[str]:
    """按角色展开活跃账号 + 点名账号；无人则兜底管理员。"""
    roles = [str(r).strip().lower() for r in (cfg.get("roles") or []) if str(r).strip()]
    named = _clean_str_list(cfg.get("usernames") or [])
    found: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        key = name.strip().lower()
        if not key or key in seen:
            return
        seen.add(key)
        found.append(name.strip())

    if roles:
        rows = (
            db.query(User.username)
            .filter(User.is_active.is_(True), User.role.in_(roles))
            .limit(200)
            .all()
        )
        for row in rows:
            _add(getattr(row, "username", None) or (row[0] if row else "") or "")
    for u in named:
        _add(u)
    return found if found else _fallback_admin_users()


def resolve_l1_recipients(db: Session) -> list[str]:
    return resolve_recipients_from_cfg(db, get_l1_approver_cfg(db))


def resolve_l2_recipients(db: Session) -> list[str]:
    return resolve_recipients_from_cfg(db, get_l2_approver_cfg(db))


def can_l2_approve(db: Session, *, username: str, role: str = "") -> bool:
    name = (username or "").strip().lower()
    if not name:
        return False
    if name in {"admin", "wgq", "dx001", "10033"}:
        return True
    r = (role or "").strip().lower()
    if r == "admin":
        return True
    cfg = get_l2_approver_cfg(db)
    if name in {x.lower() for x in cfg.get("usernames") or []}:
        return True
    role_set = {x.lower() for x in cfg.get("roles") or []}
    if r and r in role_set:
        return True
    # 未显式配角色时保留 pmc 习惯
    if not role_set and not (cfg.get("usernames") or []):
        return r == "pmc"
    return False


def can_l1_approve(db: Session | None = None, *, role: str = "", username: str = "") -> bool:
    """一级：配置角色 / 点名账号 / admin。"""
    name = (username or "").strip().lower()
    if name in {"admin", "wgq", "dx001", "10033"}:
        return True
    r = (role or "").strip().lower()
    if r == "admin":
        return True
    if db is None:
        return r in {"pmc", "production", "planner", "floor", "quality"}
    cfg = get_l1_approver_cfg(db)
    if name in {x.lower() for x in cfg.get("usernames") or []}:
        return True
    role_set = {x.lower() for x in cfg.get("roles") or []}
    if r and r in role_set:
        return True
    if r == "pmc":
        return True
    return False

def _push_shop_todo(
    db: Session,
    *,
    biz_type: str,
    doc: ProdMaterialDoc,
    to_users: list[str],
    title: str,
    from_user: str = "",
) -> None:
    from sys_todo_service import push_todos

    cat = CATEGORY_LABELS.get((getattr(doc, "supplement_category", None) or ""), "")
    seg = SHOP_SEGMENTS.get((getattr(doc, "shop_segment", None) or ""), {}).get("label") or ""
    summary = " · ".join(x for x in (doc.doc_no or "", cat, seg, doc.mo_no or "") if x)
    push_todos(
        db,
        biz_type=biz_type,
        biz_id=doc.id,
        to_users=to_users,
        title=title,
        summary=summary[:512],
        path=f"{SHOP_SUPP_PATH}?doc_id={doc.id}",
        from_user=from_user,
    )

def is_shop_supplement(doc: ProdMaterialDoc) -> bool:
    src = (getattr(doc, "source", None) or "").strip()
    cat = (getattr(doc, "supplement_category", None) or "").strip()
    if src in (SOURCE_SHOP, "repair", "loss"):
        return True
    return bool(cat)


def _norm_key(s: str) -> str:
    return "".join((s or "").strip().upper().split())


def _pick_best_mo(rows: list[ProductionOrder]) -> Optional[ProductionOrder]:
    """优先已下达/在制，避开作废关闭；draft 垫底。"""
    if not rows:
        return None
    usable = [m for m in rows if (m.status or "") not in ("void", "closed")]
    pool = usable or rows
    rank = {
        "in_process": 0,
        "issuing": 1,
        "released": 2,
        "qa": 3,
        "fg_done": 4,
        "draft": 9,
    }
    pool = sorted(
        pool,
        key=lambda m: (rank.get((m.status or "").strip(), 5), -int(m.id or 0)),
    )
    return pool[0]


def _resolve_mo(
    db: Session,
    *,
    mo_id: int = 0,
    purchase_no: str = "",
    model_code: str = "",
    barcode: str = "",
) -> Optional[ProductionOrder]:
    """宽匹配加工单；找不到返回 None（由上层决定是否允许无单开申补）。"""
    if mo_id:
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(mo_id)).first()
        if not mo:
            raise ValueError("加工单不存在")
        return mo

    pn = (purchase_no or "").strip()
    model = (model_code or "").strip()
    bc = (barcode or "").strip()
    candidates: list[ProductionOrder] = []

    def _add_rows(rows: list[ProductionOrder]) -> None:
        seen = {m.id for m in candidates}
        for m in rows:
            if m.id not in seen:
                candidates.append(m)
                seen.add(m.id)

    if pn:
        # 1) 精确订单号
        _add_rows(
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_no == pn)
            .order_by(ProductionOrder.id.desc())
            .limit(20)
            .all()
        )
        # 2) 模糊订单号 / 加工单号
        like = f"%{pn}%"
        _add_rows(
            db.query(ProductionOrder)
            .filter(
                or_(
                    ProductionOrder.source_so_no.ilike(like),
                    ProductionOrder.mo_no.ilike(like),
                )
            )
            .order_by(ProductionOrder.id.desc())
            .limit(30)
            .all()
        )
        # 3) 去空格后内存比对（S-K113510 vs SK113510）
        want = _norm_key(pn)
        if want and len(candidates) < 5:
            rough = (
                db.query(ProductionOrder)
                .filter(ProductionOrder.source_so_no != "")
                .order_by(ProductionOrder.id.desc())
                .limit(400)
                .all()
            )
            _add_rows([m for m in rough if want in _norm_key(m.source_so_no or "") or want in _norm_key(m.mo_no or "")])

    if model:
        mq = db.query(ProductionOrder).filter(ProductionOrder.material_code == model)
        if pn:
            mq = mq.filter(
                or_(
                    ProductionOrder.source_so_no == pn,
                    ProductionOrder.source_so_no.ilike(f"%{pn}%"),
                )
            )
        _add_rows(mq.order_by(ProductionOrder.id.desc()).limit(20).all())

    if bc:
        bar = db.query(ProductionBarcode).filter(ProductionBarcode.barcode == bc).first()
        if bar and bar.mo_id:
            mo = db.query(ProductionOrder).filter(ProductionOrder.id == int(bar.mo_id)).first()
            if mo:
                _add_rows([mo])
        bind = (
            db.query(SmtBindRecord)
            .filter(SmtBindRecord.barcode == bc)
            .order_by(SmtBindRecord.id.desc())
            .first()
        )
        if bind:
            if (bind.mo_no or "").strip():
                mo = (
                    db.query(ProductionOrder)
                    .filter(ProductionOrder.mo_no == bind.mo_no.strip())
                    .order_by(ProductionOrder.id.desc())
                    .first()
                )
                if mo:
                    _add_rows([mo])
            if (bind.purchase_no or "").strip() and not pn:
                return _resolve_mo(
                    db,
                    purchase_no=bind.purchase_no or "",
                    model_code=model or (bind.model_code or ""),
                    barcode="",
                )

    if model and candidates:
        model_hits = [m for m in candidates if (m.material_code or "").strip() == model]
        if model_hits:
            return _pick_best_mo(model_hits)
    return _pick_best_mo(candidates)


def _create_supp_doc_without_mo(
    db: Session,
    *,
    lines: list[dict[str, Any]],
    mount_group: str,
    user: str,
    remark: str,
    ticket_id: int | None,
    purchase_no: str = "",
) -> ProdMaterialDoc:
    """维修坏料：暂无加工单也可先开申补（推仓前再绑）。"""
    from master_data_service import LINE_SIDE_BY_MOUNT
    from production_service import next_doc_number, stamp_mount_group_remark

    mg = (mount_group or "").strip().upper()
    remark_final = stamp_mount_group_remark(remark or "", mg) if mg else (remark or "")
    if (purchase_no or "").strip():
        remark_final = f"{remark_final} 订单:{(purchase_no or '').strip()}".strip()[:512]
    remark_final = f"{remark_final} [待绑加工单]".strip()[:512]
    doc = ProdMaterialDoc(
        doc_no=next_doc_number(db, "material_supplement"),
        kind="supplement",
        mo_id=0,
        mo_no="",
        status="draft",
        remark=remark_final,
        line_wh_code=LINE_SIDE_BY_MOUNT.get(mg, "") if mg else "",
        source=SOURCE_SHOP,
        ticket_id=ticket_id,
        created_by=user,
    )
    db.add(doc)
    db.flush()
    from material_display import material_display_name

    for raw in lines:
        qty = float(raw.get("qty") or 0)
        if qty <= 0:
            continue
        code = (raw.get("material_code") or "").strip()
        nm = material_display_name(
            code=code,
            name=(raw.get("material_name") or "").strip(),
            spec=(raw.get("spec") or "").strip(),
        )
        db.add(
            ProdMaterialLine(
                doc_id=doc.id,
                material_code=code,
                material_name=nm,
                qty=qty,
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                remark=(raw.get("remark") or "").strip(),
            )
        )
    db.flush()
    lines2 = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
    if not lines2:
        db.delete(doc)
        db.flush()
        raise ValueError("物料单无有效行")
    return doc


# 自动补建只是占位，不是已下达的正式加工单。发料必须绑到草稿/作废/关闭以外的正式单。
_REPAIR_BACKFILL_MARK = "维修补建"
_FORMAL_MO_BLOCKED = frozenset({"", "draft", "void", "closed"})


def _stamp_repair_backfill_draft(mo: Optional[ProductionOrder]) -> Optional[ProductionOrder]:
    """把本次自动补建的加工单打回草稿，并标记「维修补建」。

    ensure_mo_for_purchase 会把新单写成在制，这里改回草稿，避免拿占位单发料。
    备注里没有自动补建字样、或已经按正式流程离开草稿/在制的单，一律不动。
    """
    if mo is None:
        return None
    remark = (mo.remark or "").strip()
    auto = ("自动补建" in remark) or (_REPAIR_BACKFILL_MARK in remark)
    if not auto:
        return mo
    if (mo.status or "").strip() not in ("", "draft", "in_process"):
        return mo
    mo.status = "draft"
    if _REPAIR_BACKFILL_MARK not in remark:
        remark = f"{remark} [{_REPAIR_BACKFILL_MARK}]".strip()
    mo.remark = remark[:512]
    mo.updated_at = _now()
    return mo


def _is_formal_mo(mo: Optional[ProductionOrder]) -> bool:
    """已下达的正式加工单。未绑定、草稿、作废、关闭都不能发料。"""
    if mo is None:
        return False
    return (mo.status or "").strip() not in _FORMAL_MO_BLOCKED


def _try_bind_mo_to_doc(db: Session, doc: ProdMaterialDoc) -> bool:
    """推仓前再尝试绑定加工单；仍无则按维修池临时自动补建（仅草稿）。"""
    if int(getattr(doc, "mo_id", 0) or 0) > 0:
        return True
    pn = ""
    model = ""
    barcode = ""
    tid = int(getattr(doc, "ticket_id", 0) or 0)
    if tid > 0:
        ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
        if ticket:
            pn = (ticket.purchase_no or "").strip()
            model = (ticket.model_code or "").strip()
            barcode = (ticket.barcode or "").strip()
    if not pn and (doc.remark or ""):
        # 备注里「订单:xxx」
        import re

        m = re.search(r"订单[:：]\s*([^\s\]]+)", doc.remark or "")
        if m:
            pn = m.group(1).strip()
    mo = _resolve_mo(db, purchase_no=pn, model_code=model, barcode=barcode)
    if not mo and pn:
        try:
            from mo_backfill_service import ensure_mo_for_purchase

            mo = ensure_mo_for_purchase(
                db,
                purchase_no=pn,
                model_code=model,
                barcode=barcode,
                user="system-backfill",
            )
            # 补建单保持草稿并打「维修补建」，不能当作正式加工单发料
            mo = _stamp_repair_backfill_draft(mo)
        except ValueError:
            mo = None
    if not mo:
        return False
    # draft 也可先挂上，便于仓侧识别
    doc.mo_id = int(mo.id)
    doc.mo_no = mo.mo_no or ""
    remark = (doc.remark or "").replace("[待绑加工单]", "").strip()
    doc.remark = remark[:512]
    doc.updated_at = _now()
    db.flush()
    return True


def create_shop_supplement(
    db: Session,
    *,
    category: str,
    shop_segment: str,
    lines: list[dict[str, Any]],
    user: str,
    username: str = "",
    mo_id: int = 0,
    purchase_no: str = "",
    model_code: str = "",
    ticket_id: int = 0,
    repairer: str = "",
    remark: str = "",
) -> dict[str, Any]:
    from production_service import create_material_doc
    from sys_todo_service import BIZ_SHOP_L1

    cat = normalize_category(category)
    seg = normalize_segment(shop_segment)
    mg = mount_of_segment(seg)
    tid = int(ticket_id or 0)
    if cat == CATEGORY_REPAIR_FAIL and tid <= 0:
        raise ValueError("维修坏料补料必须挂维修单")
    ticket = None
    barcode = ""
    if tid > 0:
        ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
        if not ticket:
            raise ValueError("维修单不存在")
        if not purchase_no:
            purchase_no = ticket.purchase_no or ""
        if not model_code:
            model_code = ticket.model_code or ""
        barcode = (ticket.barcode or "").strip()
    mo = _resolve_mo(
        db,
        mo_id=mo_id,
        purchase_no=purchase_no,
        model_code=model_code,
        barcode=barcode,
    )
    if mo is None and (purchase_no or "").strip():
        # 缺正式加工单时只自动补建草稿，并标记「维修补建」。
        # 未改绑已下达的正式加工单前，下游发料会被拦住。
        try:
            from mo_backfill_service import ensure_mo_for_purchase

            mo = ensure_mo_for_purchase(
                db,
                purchase_no=purchase_no,
                model_code=model_code,
                barcode=barcode,
                user=username or user or "system-backfill",
            )
            mo = _stamp_repair_backfill_draft(mo)
        except ValueError:
            mo = None
    if mo is None:
        if cat != CATEGORY_REPAIR_FAIL:
            pn = (purchase_no or "").strip() or "（空）"
            raise ValueError(f"订单 {pn} 暂无对应加工单，无法开超损申补；请先下达加工单")
        # 维修坏料：补建失败时仍允许无加工单先开，推仓前再绑
    from material_display import material_display_name

    clean_lines = []
    for raw in lines or []:
        code = (raw.get("material_code") or "").strip()
        qty = float(raw.get("qty") or 0)
        if not code or qty <= 0:
            continue
        spec = (raw.get("spec") or "").strip()
        clean_lines.append(
            {
                "material_code": code,
                "material_name": material_display_name(
                    code=code,
                    name=(raw.get("material_name") or "").strip(),
                    spec=spec,
                ),
                "spec": spec,
                "qty": qty,
                "unit": (raw.get("unit") or "PCS").strip() or "PCS",
                "remark": " ".join(
                    x
                    for x in (
                        (raw.get("refdes") or "").strip(),
                        spec,
                        (raw.get("remark") or "").strip(),
                    )
                    if x
                )[:128],
            }
        )
    if not clean_lines:
        raise ValueError("请至少填写一行有效物料")

    cat_label = CATEGORY_LABELS[cat]
    seg_label = SHOP_SEGMENTS[seg]["label"]
    who = (repairer or "").strip()
    bits = [cat_label, seg_label]
    if ticket:
        bits.append(f"ticket#{ticket.id}")
        bits.append(f"板:{ticket.barcode}")
    if who:
        bits.append(f"维修员:{who}")
    if (remark or "").strip():
        bits.append((remark or "").strip())
    remark_text = " ".join(bits)[:480]

    # 草稿 / 维修补建占位单不是正式加工单，不走下达发料，只挂申补草稿
    if mo is not None and _is_formal_mo(mo):
        doc = create_material_doc(
            db,
            mo_id=int(mo.id),
            kind="supplement",
            lines=clean_lines,
            from_bom=False,
            mount_group=mg,
            user=user,
            remark=remark_text,
            source=SOURCE_SHOP,
            ticket_id=tid if tid > 0 else None,
            require_ticket=False,
        )
    elif mo is not None:
        # draft 加工单：直接挂单，不走 create_material_doc 的下达校验
        from master_data_service import LINE_SIDE_BY_MOUNT
        from production_service import next_doc_number, stamp_mount_group_remark

        remark_final = stamp_mount_group_remark(remark_text, mg) if mg else remark_text
        doc = ProdMaterialDoc(
            doc_no=next_doc_number(db, "material_supplement"),
            kind="supplement",
            mo_id=int(mo.id),
            mo_no=mo.mo_no or "",
            status="draft",
            remark=remark_final[:512],
            line_wh_code=LINE_SIDE_BY_MOUNT.get(mg, "") if mg else "",
            source=SOURCE_SHOP,
            ticket_id=tid if tid > 0 else None,
            created_by=user,
        )
        db.add(doc)
        db.flush()
        for raw in clean_lines:
            db.add(
                ProdMaterialLine(
                    doc_id=doc.id,
                    material_code=raw["material_code"],
                    material_name=raw.get("material_name") or "",
                    qty=float(raw["qty"]),
                    unit=raw.get("unit") or "PCS",
                    remark=raw.get("remark") or "",
                )
            )
        db.flush()
    else:
        doc = _create_supp_doc_without_mo(
            db,
            lines=clean_lines,
            mount_group=mg,
            user=user,
            remark=remark_text,
            ticket_id=tid if tid > 0 else None,
            purchase_no=purchase_no,
        )
    doc.supplement_category = cat
    doc.shop_segment = seg
    doc.source = SOURCE_SHOP
    if tid > 0:
        doc.ticket_id = tid
    doc.status = "draft"
    db.flush()
    actor = (username or user or "").strip()
    title = "车间申补待一级审核"
    if int(getattr(doc, "mo_id", 0) or 0) <= 0:
        title = "车间申补待一级审核（待绑加工单）"
    _push_shop_todo(
        db,
        biz_type=BIZ_SHOP_L1,
        doc=doc,
        to_users=resolve_l1_recipients(db),
        title=title,
        from_user=actor,
    )
    lines_db = db.query(ProdMaterialLine).filter(ProdMaterialLine.doc_id == doc.id).all()
    return enrich_shop_doc(db, doc, lines_db)


def audit_shop_l1(
    db: Session, doc_id: int, *, user: str, role: str = "", username: str = ""
) -> dict[str, Any]:
    from sys_todo_service import BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT, complete_biz_todos

    actor = (username or user or "").strip()
    if not can_l1_approve(db, role=role, username=actor):
        raise ValueError("无一级审核权限（需部门主管或已配置一级审核人）")
    doc, lines = _get_shop_doc(db, doc_id)
    if (doc.status or "") != "draft":
        raise ValueError(f"当前状态 {STATUS_LABELS.get(doc.status, doc.status)} 不可一级审核")
    doc.l1_by = (user or "").strip()[:64]
    doc.l1_at = _now()
    doc.status = "l1_ok"
    doc.updated_at = _now()
    db.flush()
    complete_biz_todos(db, biz_types=(BIZ_SHOP_L1, BIZ_SHOP_REJECT), biz_id=doc.id)
    _push_shop_todo(
        db,
        biz_type=BIZ_SHOP_L2,
        doc=doc,
        to_users=resolve_l2_recipients(db),
        title="车间申补待二级审核推仓",
        from_user=actor,
    )
    return enrich_shop_doc(db, doc, lines)


def audit_shop_l2(
    db: Session, doc_id: int, *, user: str, role: str = "", username: str = ""
) -> dict[str, Any]:
    """二级通过 = 推仓（status=audited，进入仓库待发队列）。"""
    from sys_todo_service import BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT, complete_biz_todos

    actor = (username or user or "").strip()
    if not can_l2_approve(db, username=actor, role=role):
        raise ValueError("无二级审核权限（需 PMC/经理级或已配置同权账号）")
    doc, lines = _get_shop_doc(db, doc_id)
    if (doc.status or "") != "l1_ok":
        raise ValueError("须先通过一级审核")
    if not _try_bind_mo_to_doc(db, doc):
        pn = ""
        tid = int(getattr(doc, "ticket_id", 0) or 0)
        if tid > 0:
            ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
            if ticket:
                pn = (ticket.purchase_no or "").strip()
        raise ValueError(
            f"订单 {pn or '（未知）'} 仍无加工单，请先下达加工单后再二级推仓"
        )
    # 未绑已下达的正式加工单不能发料；维修补建草稿只占位，推仓即进入仓库发料
    bound_mo = None
    bound_id = int(getattr(doc, "mo_id", 0) or 0)
    if bound_id > 0:
        bound_mo = db.query(ProductionOrder).filter(ProductionOrder.id == bound_id).first()
    if not _is_formal_mo(bound_mo):
        raise ValueError("未绑定正式加工单，不能发料。维修补建仅为草稿，请先下达或改绑已下达的正式加工单")
    doc.l2_by = (user or "").strip()[:64]
    doc.l2_at = _now()
    doc.audited_by = doc.l2_by
    doc.audited_at = doc.l2_at
    doc.status = "audited"
    doc.updated_at = _now()
    db.flush()
    complete_biz_todos(db, biz_types=(BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT), biz_id=doc.id)
    return enrich_shop_doc(db, doc, lines)


def void_shop_supplement(
    db: Session, doc_id: int, *, user: str, username: str = "", reason: str = ""
) -> dict[str, Any]:
    """作废车间申补：待审/已推仓可作废；仓已发出或已入线边不可。"""
    from sys_todo_service import BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT, complete_biz_todos

    doc, lines = _get_shop_doc(db, doc_id)
    st = (doc.status or "").strip()
    if st == "void":
        raise ValueError("单据已作废")
    if st in ("received", "confirmed"):
        raise ValueError("仓已发出或已入线边，请先走仓库反审后再作废")
    if st not in ("draft", "l1_ok", "audited"):
        raise ValueError(f"当前状态 {STATUS_LABELS.get(st, st)} 不可作废")
    actor = (username or user or "").strip() or "-"
    complete_biz_todos(db, biz_types=(BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT), biz_id=doc.id)
    doc.status = "void"
    doc.l1_by = ""
    doc.l1_at = None
    doc.l2_by = ""
    doc.l2_at = None
    doc.audited_by = ""
    doc.audited_at = None
    note = (reason or "").strip()
    tag = f"[[VOID by {actor}]]"
    if note:
        tag = f"{tag} {note}"
    remark = (doc.remark or "").strip()
    if tag not in remark:
        remark = f"{remark} {tag}".strip()
    doc.remark = remark[:512]
    doc.updated_at = _now()
    db.flush()
    return enrich_shop_doc(db, doc, lines)


def reject_shop_to_draft(
    db: Session, doc_id: int, *, user: str, reason: str = "", username: str = ""
) -> dict[str, Any]:
    """一级/二级退回草稿。"""
    from sys_todo_service import (
        BIZ_SHOP_L1,
        BIZ_SHOP_L2,
        BIZ_SHOP_REJECT,
        complete_biz_todos,
        creator_of_biz,
    )

    doc, lines = _get_shop_doc(db, doc_id)
    st = doc.status or ""
    if st not in ("l1_ok", "draft"):
        if st == "audited":
            raise ValueError("已推仓，请走仓库反审流程")
        raise ValueError("当前状态不可退回")
    actor = (username or user or "").strip()
    creator = creator_of_biz(db, biz_types=(BIZ_SHOP_L1, BIZ_SHOP_L2), biz_id=doc.id)
    complete_biz_todos(db, biz_types=(BIZ_SHOP_L1, BIZ_SHOP_L2, BIZ_SHOP_REJECT), biz_id=doc.id)
    doc.status = "draft"
    doc.l1_by = ""
    doc.l1_at = None
    doc.l2_by = ""
    doc.l2_at = None
    note = (reason or "").strip()
    if note:
        doc.remark = f"{(doc.remark or '').strip()} [退回:{note}]".strip()[:512]
    doc.updated_at = _now()
    db.flush()
    # 退回后重新推一级；并通知制单人
    _push_shop_todo(
        db,
        biz_type=BIZ_SHOP_L1,
        doc=doc,
        to_users=resolve_l1_recipients(db),
        title="车间申补已退回·待重审",
        from_user=actor,
    )
    if creator:
        _push_shop_todo(
            db,
            biz_type=BIZ_SHOP_REJECT,
            doc=doc,
            to_users=[creator],
            title="车间申补被退回",
            from_user=actor,
        )
    return enrich_shop_doc(db, doc, lines)


def _get_shop_doc(db: Session, doc_id: int) -> tuple[ProdMaterialDoc, list[ProdMaterialLine]]:
    doc = db.query(ProdMaterialDoc).filter(ProdMaterialDoc.id == int(doc_id)).first()
    if not doc:
        raise ValueError("单据不存在")
    if not is_shop_supplement(doc):
        raise ValueError("非车间申补单")
    lines = (
        db.query(ProdMaterialLine)
        .filter(ProdMaterialLine.doc_id == doc.id)
        .order_by(ProdMaterialLine.id.asc())
        .all()
    )
    return doc, lines


def line_side_label_for_doc(doc: ProdMaterialDoc) -> str:
    """SMT线边仓 / DIP线边仓 / 组装线边仓。"""
    from master_data_service import LINE_SIDE_BY_MOUNT, LINE_SIDE_LABELS
    from production_service import parse_doc_mount_group

    code = (getattr(doc, "line_wh_code", None) or "").strip().upper()
    if code in LINE_SIDE_LABELS:
        return LINE_SIDE_LABELS[code]
    seg = (getattr(doc, "shop_segment", None) or "").strip()
    mg = SHOP_SEGMENTS.get(seg, {}).get("mount") or ""
    if not mg:
        mg = parse_doc_mount_group(getattr(doc, "remark", None) or "")
    mg = (mg or "").strip().upper()
    if mg:
        return LINE_SIDE_LABELS.get(LINE_SIDE_BY_MOUNT.get(mg, ""), f"{mg}线边仓")
    return "线边仓"


def repair_progress_for_doc(doc: ProdMaterialDoc) -> dict[str, Any]:
    """维修员视角的申补进度文案与色调。

    与发料单一致：confirmed 再按 dept_received 区分
    - 未领用 → 已到线边 · 可取料（tone=arrived）
    - 已领用 → 补料已领用 · 继续修（tone=picked）
    """
    st = (doc.status or "").strip()
    side = line_side_label_for_doc(doc)
    dept_done = bool(getattr(doc, "dept_received_at", None))
    rank_key = st
    if st == "void":
        label, tone = "已作废", "void"
    elif st == "draft":
        label, tone = "待主管审", "pending"
    elif st == "l1_ok":
        label, tone = "待PMC推仓", "pending"
    elif st == "audited":
        label, tone = "仓待发", "wait_wh"
    elif st == "received":
        label, tone = f"已发出·待入{side}", "shipping"
    elif st == "confirmed":
        if dept_done:
            label, tone = "补料已领用 · 继续修", "picked"
            rank_key = "picked"
        else:
            label, tone = f"已到{side} · 可取料", "arrived"
            rank_key = "arrived"
    else:
        label, tone = STATUS_LABELS.get(st, st or "—"), "info"
    if int(getattr(doc, "mo_id", 0) or 0) <= 0 and st in ("draft", "l1_ok"):
        label = f"{label}·待绑加工单"
    return {
        "repair_progress_label": label,
        "repair_progress_tone": tone,
        "line_side_name": side,
        "dept_received": dept_done,
        "repair_progress_rank": _REPAIR_PROGRESS_RANK.get(rank_key, 0),
    }


def notify_repair_supp_arrived(db: Session, doc: ProdMaterialDoc, *, user: str = "") -> None:
    """补料入线边后通知维修员/制单人。"""
    if not is_shop_supplement(doc):
        return
    if (doc.status or "").strip() != "confirmed":
        return
    tid = int(getattr(doc, "ticket_id", 0) or 0)
    if tid <= 0:
        return
    from sys_todo_service import BIZ_SHOP_ARRIVED, push_todos

    ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
    if not ticket:
        return
    recipients: list[str] = []
    for raw in (
        getattr(ticket, "started_by", None),
        getattr(ticket, "opened_by", None),
        getattr(doc, "created_by", None),
    ):
        u = (raw or "").strip()
        if u and u not in recipients:
            recipients.append(u)
    if not recipients:
        return
    side = line_side_label_for_doc(doc)
    seg = ticket_segment_path(ticket)
    bc = (ticket.barcode or "").strip()
    path = f"/production/repairs/{seg}"
    if bc:
        path = f"{path}?barcode={bc}"
    push_todos(
        db,
        biz_type=BIZ_SHOP_ARRIVED,
        biz_id=doc.id,
        to_users=recipients,
        title=f"补料已到{side}",
        summary=f"{doc.doc_no or ''} · 板 {bc or '—'} · 订单 {(ticket.purchase_no or '').strip() or '—'}",
        path=path,
        from_user=user or "warehouse",
    )


def ticket_segment_path(ticket: BoardRepairTicket) -> str:
    seg = (getattr(ticket, "repair_segment", None) or "").strip().lower()
    if seg in ("smt", "dip", "test", "assy"):
        return seg
    try:
        from mrs_shopfloor_service import ticket_segment

        seg = ticket_segment(ticket) or "smt"
    except Exception:
        seg = "smt"
    return seg if seg in ("smt", "dip", "test", "assy") else "smt"


def summarize_supp_progress_for_tickets(
    db: Session, ticket_ids: list[int]
) -> dict[int, dict[str, Any]]:
    """票 → 本票申补最前进度（列表徽标用）。"""
    ids = [int(x) for x in ticket_ids if int(x or 0) > 0]
    if not ids:
        return {}
    rows = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.ticket_id.in_(ids),
            ProdMaterialDoc.status != "void",
            (
                ProdMaterialDoc.source.in_((SOURCE_SHOP, "repair", "loss"))
                | (ProdMaterialDoc.supplement_category != "")
            ),
        )
        .order_by(ProdMaterialDoc.id.desc())
        .limit(800)
        .all()
    )
    best: dict[int, dict[str, Any]] = {}
    for doc in rows:
        tid = int(getattr(doc, "ticket_id", 0) or 0)
        if tid <= 0:
            continue
        prog = repair_progress_for_doc(doc)
        rank = int(prog.get("repair_progress_rank") or 0)
        prev = best.get(tid)
        if prev and int(prev.get("repair_progress_rank") or 0) >= rank:
            continue
        tone = prog["repair_progress_tone"]
        # 列表短文案：到料催取 / 已领用不再催取料
        if tone == "picked":
            badge = "料已领"
        elif tone == "arrived":
            badge = "料已到"
        elif tone in ("wait_wh", "shipping", "pending"):
            badge = "补料中"
        else:
            badge = prog["repair_progress_label"]
        best[tid] = {
            "supp_badge": badge,
            "supp_tone": tone,
            "repair_progress_label": prog["repair_progress_label"],
            "repair_progress_tone": tone,
            "repair_progress_rank": rank,
            "doc_no": doc.doc_no or "",
            "line_side_name": prog["line_side_name"],
        }
    return best


def enrich_shop_doc(
    db: Session, doc: ProdMaterialDoc, lines: list[ProdMaterialLine] | None = None
) -> dict[str, Any]:
    import re

    from production_service import material_doc_to_dict

    d = material_doc_to_dict(doc, lines)
    cat = (getattr(doc, "supplement_category", None) or "").strip()
    seg = (getattr(doc, "shop_segment", None) or "").strip()
    st = (doc.status or "").strip()
    d["supplement_category"] = cat
    d["supplement_category_label"] = CATEGORY_LABELS.get(cat, cat)
    d["shop_segment"] = seg
    d["shop_segment_label"] = SHOP_SEGMENTS.get(seg, {}).get("label") or seg
    d["l1_by"] = getattr(doc, "l1_by", "") or ""
    d["l1_at"] = getattr(doc, "l1_at", None)
    d["l2_by"] = getattr(doc, "l2_by", "") or ""
    d["l2_at"] = getattr(doc, "l2_at", None)
    d["status_label"] = STATUS_LABELS.get(st) or d.get("status_label") or st
    d["is_shop_supplement"] = True
    d["needs_mo_bind"] = int(getattr(doc, "mo_id", 0) or 0) <= 0
    if d["needs_mo_bind"] and st in ("draft", "l1_ok"):
        d["status_label"] = f"{d['status_label']}·待绑加工单"
    d.update(repair_progress_for_doc(doc))
    # 无加工单时仍尽量带出订单号（维修票 / 备注）
    if not (d.get("source_so_no") or "").strip():
        tid = int(getattr(doc, "ticket_id", 0) or 0)
        if tid > 0:
            ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
            if ticket and (ticket.purchase_no or "").strip():
                d["source_so_no"] = (ticket.purchase_no or "").strip()
        if not (d.get("source_so_no") or "").strip():
            m = re.search(r"订单[:：]\s*([^\s\]]+)", doc.remark or "")
            if m:
                d["source_so_no"] = m.group(1).strip()
    d["ticket_id"] = getattr(doc, "ticket_id", None)
    if not d.get("mo_no"):
        d["mo_no"] = "—" if d["needs_mo_bind"] else (d.get("mo_no") or "")
    # 导出/列表：占位品名改用规格摘要
    from material_display import is_placeholder_material_name, material_display_name
    from models import WarehouseMaterial

    for ln in d.get("lines") or []:
        code = (ln.get("material_code") or "").strip()
        nm = (ln.get("material_name") or "").strip()
        if not is_placeholder_material_name(nm, code):
            continue
        spec = (ln.get("spec") or "").strip()
        if not spec:
            wh = (
                db.query(WarehouseMaterial)
                .filter(WarehouseMaterial.material_code == code)
                .first()
            )
            if wh:
                spec = (getattr(wh, "spec", None) or "").strip()
                if not nm:
                    nm = (wh.material_name or "").strip()
        ln["material_name"] = material_display_name(code=code, name=nm, spec=spec)
    return d


def list_shop_supplements(
    db: Session,
    *,
    status: str = "",
    category: str = "",
    shop_segment: str = "",
    purchase_no: str = "",
    mo_id: int = 0,
    ticket_id: int = 0,
    limit: int = 200,
) -> list[dict[str, Any]]:
    q = db.query(ProdMaterialDoc).filter(
        (ProdMaterialDoc.source.in_((SOURCE_SHOP, "repair", "loss")))
        | (ProdMaterialDoc.supplement_category != "")
    )
    st = (status or "").strip()
    if st:
        q = q.filter(ProdMaterialDoc.status == st)
    else:
        # 默认不展示已作废；筛「已作废」时显式传入 status=void
        q = q.filter(ProdMaterialDoc.status != "void")
    cat = (category or "").strip()
    if cat:
        q = q.filter(ProdMaterialDoc.supplement_category == normalize_category(cat))
    seg = (shop_segment or "").strip()
    if seg:
        q = q.filter(ProdMaterialDoc.shop_segment == normalize_segment(seg))
    if mo_id:
        q = q.filter(ProdMaterialDoc.mo_id == int(mo_id))
    tid = int(ticket_id or 0)
    if tid > 0:
        q = q.filter(ProdMaterialDoc.ticket_id == tid)
    pn = (purchase_no or "").strip()
    if pn:
        mo_ids = [
            r.id
            for r in db.query(ProductionOrder.id)
            .filter(ProductionOrder.source_so_no.like(f"%{pn}%"))
            .limit(500)
            .all()
        ]
        if mo_ids:
            q = q.filter(ProdMaterialDoc.mo_id.in_(mo_ids))
        else:
            return []
    rows = q.order_by(ProdMaterialDoc.id.desc()).limit(max(1, min(int(limit or 200), 500))).all()
    out = []
    for doc in rows:
        lines = (
            db.query(ProdMaterialLine)
            .filter(ProdMaterialLine.doc_id == doc.id)
            .order_by(ProdMaterialLine.id.asc())
            .all()
        )
        out.append(enrich_shop_doc(db, doc, lines))
    return out


def export_shop_supplement_csv(db: Session, doc_id: int) -> tuple[str, str]:
    """返回 (filename, csv_text) 供下载打印。"""
    doc, lines = _get_shop_doc(db, doc_id)
    d = enrich_shop_doc(db, doc, lines)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["车间申补单", d.get("doc_no") or ""])
    w.writerow(["类别", d.get("supplement_category_label") or ""])
    w.writerow(["工段", d.get("shop_segment_label") or ""])
    w.writerow(["加工单", d.get("mo_no") or ""])
    w.writerow(["订单", d.get("source_so_no") or ""])
    w.writerow(["状态", d.get("status_label") or ""])
    w.writerow(["制单人", d.get("created_by") or ""])
    w.writerow(["一级审核", d.get("l1_by") or "", str(d.get("l1_at") or "")])
    w.writerow(["二级审核", d.get("l2_by") or "", str(d.get("l2_at") or "")])
    w.writerow(["备注", d.get("remark") or ""])
    w.writerow([])
    w.writerow(["料号", "名称", "数量", "单位", "备注/位号"])
    for ln in d.get("lines") or []:
        w.writerow(
            [
                ln.get("material_code") or "",
                ln.get("material_name") or "",
                ln.get("qty") or "",
                ln.get("unit") or "",
                ln.get("remark") or "",
            ]
        )
    name = f"车间申补_{d.get('doc_no') or doc_id}.csv"
    return name, buf.getvalue()


def export_shop_supplement_html(db: Session, doc_id: int) -> str:
    doc, lines = _get_shop_doc(db, doc_id)
    d = enrich_shop_doc(db, doc, lines)
    rows = "".join(
        f"<tr><td>{ln.get('material_code') or ''}</td>"
        f"<td>{ln.get('material_name') or ''}</td>"
        f"<td>{ln.get('qty') or ''}</td>"
        f"<td>{ln.get('unit') or ''}</td>"
        f"<td>{ln.get('remark') or ''}</td></tr>"
        for ln in (d.get("lines") or [])
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{d.get('doc_no') or ''}</title>
<style>
body{{font-family:sans-serif;padding:24px;color:#111}}
h1{{font-size:20px;margin:0 0 12px}}
.meta{{font-size:13px;line-height:1.7;margin-bottom:16px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #333;padding:6px 8px;text-align:left}}
th{{background:#f3f4f6}}
@media print{{button{{display:none}}}}
</style></head><body>
<button onclick="window.print()">打印</button>
<h1>车间申补单 {d.get('doc_no') or ''}</h1>
<div class="meta">
<div>类别：{d.get('supplement_category_label') or ''}</div>
<div>工段：{d.get('shop_segment_label') or ''}</div>
<div>加工单：{d.get('mo_no') or ''}　订单：{d.get('source_so_no') or ''}</div>
<div>状态：{d.get('status_label') or ''}　制单：{d.get('created_by') or ''}</div>
<div>一级：{d.get('l1_by') or '—'}　二级：{d.get('l2_by') or '—'}</div>
<div>备注：{d.get('remark') or ''}</div>
</div>
<table><thead><tr><th>料号</th><th>名称</th><th>数量</th><th>单位</th><th>备注/位号</th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>"""
