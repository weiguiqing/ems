"""MRS 式工艺路线执行：默认模板、站码归一、按路线顺序卡控。

目标：现场按 Wxx 过站运转；旧站码（plugin/smt…）仍兼容，映射到对应 W 站。
"""
from __future__ import annotations

import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from mrs_master_service import find_route, list_process_routes
from models import ProcessScanRecord, ProductionOrder

# 旧菜单站码 → 首选 MRS 工序（用于菜单兼容与进度显示）
LEGACY_TO_W: dict[str, str] = {
    "prep": "W01",
    "smt": "W07",
    "plugin": "W10",
    "pre_oven": "W05",
    "post_solder": "W14",
    "ict": "W13",
    "burn": "W15",
    "ate": "W16",
    "coating": "W17",
    "assy": "W21",
    "assy_fct": "W24",
}

# 默认单板工艺（按类型链抽关键站；库里没有的站自动跳过）
_DEFAULT_ROUTE_NOS = (
    "W01",  # SMT上板
    "W04",  # SMT绑料过站
    "W07",  # AOI检验
    "W10",  # DIP插件扫码
    "W14",  # 执锡QC检验
    "W13",  # ICT测试
    "W15",  # 软件烧录
    "W16",  # ATE测试
    "W17",  # 涂覆
    "W21",  # 组装投入
    "W24",  # 整机初测
    "W26",  # QA检验
)


def normalize_station_code(station: str) -> str:
    """返回规范站码：Wxx 保持大写；旧站码小写。"""
    raw = (station or "").strip()
    if not raw:
        return ""
    if raw.upper().startswith("W") and len(raw) <= 4 and raw[1:].replace("-", "").isdigit():
        return raw.upper()
    # W10 / w10 / W-10
    up = raw.upper().replace("-", "")
    if up.startswith("W") and up[1:].isdigit():
        return up
    return raw.lower()


def is_mrs_route_station(station: str) -> bool:
    code = normalize_station_code(station)
    return bool(code.startswith("W") and find_route(code))


def station_label(station: str) -> str:
    code = normalize_station_code(station)
    if code.startswith("W"):
        hit = find_route(code)
        if hit:
            return hit.get("route_name") or code
        return code
    # 旧站：优先显示映射后的 MRS 名
    w = LEGACY_TO_W.get(code)
    if w:
        hit = find_route(w)
        if hit:
            return hit.get("route_name") or code
    from board_gate import STATION_LABELS

    return STATION_LABELS.get(code, code)


def legacy_aliases_for_w(route_no: str) -> list[str]:
    """某 W 站对应的旧站码列表（扫码记录可能仍是旧码）。"""
    key = normalize_station_code(route_no)
    return [leg for leg, w in LEGACY_TO_W.items() if w == key]


def canonical_w(station: str) -> str:
    """任意站码 → W 码（能映射则映射，否则原样）。"""
    code = normalize_station_code(station)
    if code.startswith("W"):
        return code
    return LEGACY_TO_W.get(code, code)


def build_default_route_steps(*, source: str = "mrs_default") -> dict[str, Any]:
    """从 MRS routes.json 生成默认有序工艺（缺站则跳过）。"""
    by_no = {r["route_no"].upper(): r for r in list_process_routes()}
    steps: list[dict[str, Any]] = []
    seq = 0
    for no in _DEFAULT_ROUTE_NOS:
        hit = by_no.get(no.upper())
        if not hit:
            continue
        seq += 1
        steps.append(
            {
                "seq": seq,
                "route_no": hit["route_no"],
                "route_name": hit.get("route_name") or hit["route_no"],
                "type": hit.get("type") or "",
                "enabled": True,
                "smt_bind": hit.get("smt_bind") == "1",
                "test": hit.get("test") == "1",
                "repair": hit.get("repair") == "1",
            }
        )
    return {"version": 1, "source": source, "steps": steps}


def dumps_route_steps(data: dict[str, Any] | None) -> str:
    if not data:
        return ""
    return json.dumps(data, ensure_ascii=False)


def loads_route_steps(raw: str | None) -> Optional[dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    steps = data.get("steps")
    if not isinstance(steps, list):
        return None
    return data


def ensure_mo_route_steps(mo: ProductionOrder, db: Session | None = None) -> dict[str, Any]:
    """加工单路线：销售单已确认的工程工序为真理；否则用已有路线 / 默认模板。"""
    sess = db
    if sess is None:
        try:
            from sqlalchemy.orm.session import object_session

            sess = object_session(mo)
        except Exception:
            sess = None

    if sess is not None and getattr(mo, "source_so_id", None):
        try:
            from models import ErpSalesOrder
            from so_eng_process_service import ensure_dip_plugin_scan_in_mrs, parse_so_mrs_route

            so = sess.get(ErpSalesOrder, int(mo.source_so_id))
            if so and (getattr(so, "eng_process_confirmed", False) or (getattr(so, "eng_process_json", None) or "").strip()):
                mrs = parse_so_mrs_route(so)
                mrs = ensure_dip_plugin_scan_in_mrs(mrs)
                if mrs and enabled_steps(mrs):
                    data = {**mrs, "source": mrs.get("source") or "so_eng"}
                    # 销售单工序变更后扫码即时生效（含补 W10）
                    mo.route_steps = dumps_route_steps(data)
                    return data
        except Exception:
            pass

    existing = loads_route_steps(getattr(mo, "route_steps", None))
    if existing and existing.get("steps"):
        try:
            from so_eng_process_service import ensure_dip_plugin_scan_in_mrs

            fixed = ensure_dip_plugin_scan_in_mrs(existing) or existing
            if dumps_route_steps(fixed) != dumps_route_steps(existing):
                mo.route_steps = dumps_route_steps(fixed)
            return fixed
        except Exception:
            return existing

    data = build_default_route_steps()
    mo.route_steps = dumps_route_steps(data)
    return data


def enabled_steps(route: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not route:
        return []
    out = []
    for s in route.get("steps") or []:
        if not isinstance(s, dict):
            continue
        if s.get("enabled") is False:
            continue
        no = normalize_station_code(str(s.get("route_no") or ""))
        if not no:
            continue
        out.append({**s, "route_no": no})
    out.sort(key=lambda x: int(x.get("seq") or 0))
    return out


def _barcode_has_station(db: Session, barcode: str, route_no: str) -> bool:
    """条码是否已过该 W 站（含旧站码别名）。

    ProcessScanRecord 无 result 列：合格过站才写记录，不良走维修单不过站。
    SMT-AOI（W07）：机台 AoiBoardResult PASS 也算已过，避免「机台已测却显示未过 AOI」。
    """
    code = (barcode or "").strip()
    if not code:
        return False
    w = normalize_station_code(route_no)
    aliases = [w] + legacy_aliases_for_w(w)
    # 也接受小写 w
    aliases = list({a for a in aliases if a} | {a.lower() for a in aliases if a})
    hit = (
        db.query(ProcessScanRecord.id)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(aliases))
        .first()
    )
    if hit:
        return True
    # 机台 AOI PASS 顶 W07：不必再手工扫 AOI 站（现场常见「机台已测、系统仍卡未过 AOI」）
    cur = canonical_w(w).upper()
    if cur == "W07" or "smt" in {a.lower() for a in aliases}:
        try:
            from board_gate import check_aoi_pass

            if check_aoi_pass(db, code).get("ok"):
                return True
        except Exception:
            pass
    return False


def assert_route_order(
    db: Session,
    *,
    barcode: str,
    station: str,
    route: dict[str, Any] | None,
) -> Optional[str]:
    """按加工单工艺路线卡上一道。返回错误文案；None=放行。

    仅当当前站落在路线 enabled 列表中时强制；不在列表中的站（临时旧站）不拦。
    维修站（repair=1 / W40/W41）不走正常顺序，另有维修单约束。
    """
    from mrs_shopfloor_service import active_repair_ticket, station_is_repair

    if station_is_repair(station):
        ticket = active_repair_ticket(db, barcode)
        if not ticket:
            return "没有未关闭的维修单，不能扫维修站"
        return None

    # 有未关维修单时，禁止继续正常过站（须先修完/关闭）
    ticket = active_repair_ticket(db, barcode)
    if ticket:
        return f"板在维修中（卡在{station_label(ticket.fail_station) or ticket.fail_station}），请先过维修站"

    steps = enabled_steps(route)
    if not steps:
        return None
    cur = canonical_w(station)
    idxs = [i for i, s in enumerate(steps) if s["route_no"].upper() == cur.upper()]
    if not idxs:
        # 当前站不在路线里：若是纯 W 站则拒绝；旧站留给原有 gate
        if is_mrs_route_station(station):
            return f"本单工艺不含工序 {station_label(station)}（{cur}）"
        return None
    i = idxs[0]
    if i <= 0:
        return None
    prev = steps[i - 1]
    prev_no = prev["route_no"]
    if _barcode_has_station(db, barcode, prev_no):
        return None
    return f"请先过「{prev.get('route_name') or prev_no}」再过「{station_label(cur)}」"


def resolve_mo_for_barcode(
    db: Session,
    *,
    barcode: str,
    purchase_no: str = "",
    material_code: str = "",
) -> Optional[ProductionOrder]:
    """尽量用订单/料号找到在制加工单（用于取 route_steps）。"""
    from sqlalchemy import or_

    q = db.query(ProductionOrder).filter(
        ProductionOrder.status.in_(("released", "issuing", "in_process", "qa")),
    )
    pn = (purchase_no or "").strip()
    mc = (material_code or "").strip()
    if pn:
        hit = (
            q.filter(or_(ProductionOrder.source_so_no == pn, ProductionOrder.mo_no == pn))
            .order_by(ProductionOrder.id.desc())
            .first()
        )
        if hit:
            return hit
    if mc:
        hit = q.filter(ProductionOrder.material_code == mc).order_by(ProductionOrder.id.desc()).first()
        if hit:
            return hit
    # 从已有扫码记录反查 purchase_no
    prior = (
        db.query(ProcessScanRecord)
        .filter(
            ProcessScanRecord.barcode == (barcode or "").strip(),
            ProcessScanRecord.purchase_no.isnot(None),
            ProcessScanRecord.purchase_no != "",
        )
        .order_by(ProcessScanRecord.id.desc())
        .first()
    )
    if prior and (prior.purchase_no or "").strip():
        return (
            q.filter(ProductionOrder.source_so_no == prior.purchase_no.strip())
            .order_by(ProductionOrder.id.desc())
            .first()
        )
    return None


def menu_station_entries() -> list[dict[str, str]]:
    """工序菜单：MRS 中文名 + W 站码（现场入口）。"""
    prefer = list(_DEFAULT_ROUTE_NOS)
    by_no = {r["route_no"].upper(): r for r in list_process_routes()}
    out: list[dict[str, str]] = []
    for no in prefer:
        hit = by_no.get(no.upper())
        if not hit:
            continue
        out.append(
            {
                "key": f"prd-st-{no.lower()}",
                "title": hit.get("route_name") or no,
                "path": f"/production/stations?station={hit['route_no']}",
                "route_no": hit["route_no"],
            }
        )
    return out
