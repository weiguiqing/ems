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
    "post_oven": "post_oven",
    "post_solder": "W14",
    "ict": "W13",
    "burn": "W15",
    "ate": "W16",
    "coating": "W17",
    "assy": "W21",
    "assy_fct": "W24",
    "packing": "W28",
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
    from plant_station import plant_label, to_plant_station

    code = normalize_station_code(station)
    # 面别扫码保留展示名（勿先折叠成 smt）
    if code in ("smt_t", "smt_b"):
        return plant_label(code)
    plant = to_plant_station(station)
    if plant:
        return plant_label(plant)
    if code.startswith("W"):
        hit = find_route(code)
        if hit:
            return hit.get("route_name") or code
        return code
    from board_gate import STATION_LABELS

    return STATION_LABELS.get(code, code)


def legacy_aliases_for_w(route_no: str) -> list[str]:
    """某 W 站对应的旧站码列表（扫码记录可能仍是旧码）。"""
    key = normalize_station_code(route_no)
    return [leg for leg, w in LEGACY_TO_W.items() if w == key]


def equivalent_w_stations(route_no: str) -> list[str]:
    """兼容旧调用：改走本厂工序族别名。"""
    from plant_station import station_read_aliases, to_plant_station

    plant = to_plant_station(route_no)
    return station_read_aliases(plant) if plant else []


def station_scan_aliases(station: str) -> list[str]:
    """查已扫 / 列表过滤：本厂码 + 历史 W/旧别名（过渡双读）。

    smt_t / smt_b 仅本面互认，避免 T 面已扫挡住 B 面手工扫。
    """
    from plant_station import station_read_aliases

    code = normalize_station_code(station)
    if code in ("smt_t", "smt_b"):
        return [code, code.upper()]
    return station_read_aliases(station)


def canonical_w(station: str) -> str:
    """兼容旧调用名：现归一到本厂站码（不再映射成 W）。"""
    from plant_station import to_plant_station

    return to_plant_station(station) or normalize_station_code(station)


def canonical_store_station(station: str) -> str:
    """写库站码：只写本厂码；SMT 面别保留 smt_t / smt_b。"""
    from plant_station import to_plant_station

    code = normalize_station_code(station)
    if code in ("smt_t", "smt_b"):
        return code
    return to_plant_station(station) or code


def build_default_route_steps(*, source: str = "plant_default") -> dict[str, Any]:
    """默认本厂工艺路线（不再以智硕 W 为落库站码）。"""
    from plant_station import PLANT_ROUTE_ORDER, PLANT_STATION_LABELS, normalize_route_steps_to_plant

    # 默认主链：SMT AOI→成型→插件→后焊→ICT→包装（可被销售工程工序覆盖）
    default_on = ("smt", "prep", "plugin", "post_solder", "ict", "packing")
    steps: list[dict[str, Any]] = []
    seq = 0
    for no in PLANT_ROUTE_ORDER:
        if no not in default_on:
            continue
        seq += 1
        steps.append(
            {
                "seq": seq,
                "route_no": no,
                "route_name": PLANT_STATION_LABELS.get(no, no),
                "type": "",
                "enabled": True,
                "smt_bind": no == "smt_bind",
                "test": no in ("ict", "ate", "assy_fct"),
                "repair": no in ("repair", "repair_qa"),
            }
        )
    data = {"version": 1, "source": source, "steps": steps, "station_scheme": "plant"}
    return normalize_route_steps_to_plant(data) or data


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
    """加工单路线快照：只认机型工艺流程图。

    有已维护流程图 → 返回并回写 mo.route_steps（展示与闸门一致）。
    未维护 → 返回空 steps（扫码顺序不拦）；不回落销售行/整单 eng / 默认主链。
    """
    sess = db
    if sess is None:
        try:
            from sqlalchemy.orm.session import object_session

            sess = object_session(mo)
        except Exception:
            sess = None

    empty = {
        "version": 1,
        "source": "model_process_flow_missing",
        "steps": [],
        "station_scheme": "plant",
    }
    if sess is None:
        return empty

    mc = (getattr(mo, "material_code", None) or "").strip()
    so_id = getattr(mo, "source_so_id", None)
    so_no = (getattr(mo, "source_so_no", None) or "").strip()
    ic = ""
    customer_id = ""
    try:
        from models import ErpSalesOrder

        so = sess.get(ErpSalesOrder, int(so_id)) if so_id else None
        if so is None and so_no:
            so = (
                sess.query(ErpSalesOrder)
                .filter(ErpSalesOrder.so_no == so_no)
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
            if so is not None and so_id != so.id:
                mo.source_so_id = int(so.id)
        if so is not None:
            ic = (getattr(so, "customer_code", None) or "").strip().upper()
            customer_id = (getattr(so, "customer_id", None) or "") or ""
            so_id = int(so.id)
            so_no = so.so_no or so_no
    except Exception:
        pass

    if not mc:
        # 无料号：尝试 BOM
        try:
            bom_id = getattr(mo, "bom_model_id", None)
            if bom_id:
                from models import BomModel

                bom = sess.get(BomModel, int(bom_id))
                if bom is not None:
                    mc = (bom.model_code or "").strip()
                    ic = ic or (bom.internal_code or "").strip().upper()
        except Exception:
            pass

    if not mc:
        return empty

    try:
        from model_process_flow_service import resolve_flow_mrs_route

        mrs = resolve_flow_mrs_route(
            sess,
            model_code=mc,
            internal_code=ic,
            customer_id=customer_id,
            so_no=so_no,
            so_id=int(so_id) if so_id else None,
        )
        if mrs and enabled_steps(mrs):
            data = {**mrs, "source": "model_process_flow"}
            mo.route_steps = dumps_route_steps(data)
            return data
    except Exception:
        pass
    return empty


def enabled_steps(route: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not route:
        return []
    from plant_station import PLANT_ROUTE_ORDER, to_plant_station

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
    # 以本厂标准序为准（SMT AOI 在成型前）；旧单 seq 反了也会纠过来
    plant_rank = {no: i for i, no in enumerate(PLANT_ROUTE_ORDER)}
    out.sort(
        key=lambda x: (
            plant_rank.get(to_plant_station(str(x.get("route_no") or "")) or str(x.get("route_no") or ""), 999),
            int(x.get("seq") or 0),
        )
    )
    return out


def _barcode_has_station(
    db: Session,
    barcode: str,
    route_no: str,
    *,
    purchase_no: str = "",
    model_code: str = "",
) -> bool:
    """条码是否已过该工序（本厂码；过渡期认历史 W/旧别名）。

    ProcessScanRecord 无 result 列：合格过站才写记录，不良走维修单不过站。
    SMT-AOI（smt）：机台 AoiBoardResult PASS 也算已过，避免「机台已测却显示未过 AOI」。
    成型：须带上扫码上下文的订单/料号，避免板码反查到品名串行后误判未确认。
    """
    from plant_station import station_read_aliases, to_plant_station

    code = (barcode or "").strip()
    if not code:
        return False
    aliases = station_read_aliases(route_no)
    if not aliases:
        return False
    hit = (
        db.query(ProcessScanRecord.id)
        .filter(ProcessScanRecord.barcode == code, ProcessScanRecord.station.in_(aliases))
        .first()
    )
    if hit:
        return True
    plant = to_plant_station(route_no)
    # 成型：订单行人工确认（兼容历史扫码，上面 hit 已覆盖）
    if plant == "prep":
        try:
            from station_manual_confirm_service import is_prep_done_for_barcode

            if is_prep_done_for_barcode(
                db,
                code,
                purchase_no=purchase_no,
                model_code=model_code,
            ):
                return True
        except Exception:
            pass
    # 机台 AOI PASS 顶 smt：不必再手工扫 AOI 站
    if plant == "smt":
        try:
            from board_gate import check_aoi_pass

            if check_aoi_pass(db, code).get("ok"):
                return True
        except Exception:
            pass
    # 机台 ATE 合格顶 ate：测完即可过三防/涂覆，不必再扫 ATE 站
    # 成品机台整测合格顶 assy_fct（历史同表 ate_board_results，按成品订单区分）
    if plant in ("ate", "assy_fct"):
        try:
            from ate_sync import is_finished_purchase_no
            from board_gate import is_pass, norm_barcode
            from models import AteBoardResult

            bc = norm_barcode(code) or code
            row = (
                db.query(AteBoardResult)
                .filter(AteBoardResult.barcode.in_([bc, code] if bc != code else [bc]))
                .order_by(AteBoardResult.tested_at.desc(), AteBoardResult.id.desc())
                .first()
            )
            if row and is_pass(getattr(row, "result", None)):
                finished = is_finished_purchase_no(db, getattr(row, "purchase_no", None) or "")
                if plant == "assy_fct" and finished:
                    return True
                if plant == "ate" and not finished:
                    return True
        except Exception:
            pass
    # 包装入库写 OrderScan，不写 process_scan_records；组装上一道是包装时靠此认过站
    if plant == "packing":
        try:
            from board_gate import norm_barcode
            from models import OrderScan

            bc = norm_barcode(code) or code
            codes = [code] if bc == code else [code, bc]
            if (
                db.query(OrderScan.id)
                .filter(OrderScan.barcode.in_(codes))
                .first()
            ):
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
    purchase_no: str = "",
    model_code: str = "",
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

    from plant_station import is_plant_station, to_plant_station

    steps = enabled_steps(route)
    if not steps:
        return None
    cur = to_plant_station(station) or normalize_station_code(station)
    idxs = [
        i
        for i, s in enumerate(steps)
        if to_plant_station(str(s.get("route_no") or "")) == cur
        or normalize_station_code(str(s.get("route_no") or "")).upper() == cur.upper()
    ]
    if not idxs:
        # 当前站不在路线里：本厂工序 / 历史 W 站拒绝；其它留给原有 gate
        if is_plant_station(station) or is_mrs_route_station(station):
            return f"本单工艺不含工序 {station_label(station)}（{cur}）"
        return None
    i = idxs[0]
    if i <= 0:
        return None
    prev = steps[i - 1]
    prev_no = prev["route_no"]
    if _barcode_has_station(
        db,
        barcode,
        prev_no,
        purchase_no=purchase_no,
        model_code=model_code,
    ):
        return None
    return f"请先过「{prev.get('route_name') or prev_no}」再过「{station_label(cur)}」"


def resolve_mo_for_barcode(
    db: Session,
    *,
    barcode: str,
    purchase_no: str = "",
    material_code: str = "",
) -> Optional[ProductionOrder]:
    """尽量用订单/料号找到在制加工单（用于取 route_steps）。

    一单多机型时必须按料号对齐；只按订单取最新加工单会串到别的料号路线
   （例如别的料号仍勾了成型，本料号已确认成型却被「请先过成型」误拦）。
    """
    from sqlalchemy import or_

    from engineering_service import normalize_code

    q = db.query(ProductionOrder).filter(
        ProductionOrder.status.in_(("released", "issuing", "in_process", "qa")),
    )
    pn = (purchase_no or "").strip()
    mc = (material_code or "").strip()
    code = (barcode or "").strip()

    # 板码打印登记优先补料号（区间里 model_code 可能是品名，以 pcba_code 为准）
    if not mc and code:
        try:
            from barcode_print_service import lookup_barcode

            pr = lookup_barcode(db, code)
            if pr.get("ok"):
                mc = (pr.get("pcba_code") or pr.get("model_code") or "").strip()
                if not pn:
                    pn = (pr.get("purchase_no") or pr.get("order_no") or "").strip()
        except Exception:
            pass

    mc_n = normalize_code(mc) if mc else ""

    def _pick_by_material(base_q) -> Optional[ProductionOrder]:
        if not mc_n:
            return base_q.order_by(ProductionOrder.id.desc()).first()
        hit = (
            base_q.filter(ProductionOrder.material_code == mc)
            .order_by(ProductionOrder.id.desc())
            .first()
        )
        if hit:
            return hit
        for row in base_q.order_by(ProductionOrder.id.desc()).limit(80).all():
            if normalize_code(getattr(row, "material_code", None) or "") == mc_n:
                return row
        return None

    if pn:
        base = q.filter(or_(ProductionOrder.source_so_no == pn, ProductionOrder.mo_no == pn))
        hit = _pick_by_material(base)
        if hit:
            return hit
        # 有料号却对不上本单加工单：不要退回「同单其它料号」的路线
        if not mc_n:
            return base.order_by(ProductionOrder.id.desc()).first()
        # 本单无此料号加工单：禁止串到其它采购单同料号（会把组装单带到「仅后焊」兄弟单上，误报三防/ATE）
        return None
    if mc_n:
        hit = _pick_by_material(q)
        if hit:
            return hit
    # 从已有扫码记录反查 purchase_no
    prior = (
        db.query(ProcessScanRecord)
        .filter(
            ProcessScanRecord.barcode == code,
            ProcessScanRecord.purchase_no.isnot(None),
            ProcessScanRecord.purchase_no != "",
        )
        .order_by(ProcessScanRecord.id.desc())
        .first()
    )
    if prior and (prior.purchase_no or "").strip():
        prior_pn = prior.purchase_no.strip()
        prior_mc = (prior.model_code or mc or "").strip()
        base = q.filter(ProductionOrder.source_so_no == prior_pn)
        if prior_mc:
            mc = prior_mc
            mc_n = normalize_code(mc)
            hit = _pick_by_material(base)
            if hit:
                return hit
        return base.order_by(ProductionOrder.id.desc()).first()
    return None


def menu_station_entries() -> list[dict[str, str]]:
    """工序菜单：本厂工序中文名 + 本厂站码。

    SMT AOI 额外提供 T/B 面手工扫入口（写库 smt_t / smt_b，闸门仍归 smt）。
    """
    from plant_station import PLANT_ROUTE_ORDER, PLANT_STATION_LABELS, plant_label

    # ate：人工过站只从订单进度 ATE「扫」进，菜单/工位目录不列
    skip = {"smt_bind", "repair", "repair_qa", "ate"}
    out: list[dict[str, str]] = []
    for no in PLANT_ROUTE_ORDER:
        if no in skip:
            continue
        if no == "smt":
            for face in ("smt_t", "smt_b"):
                out.append(
                    {
                        "key": f"prd-st-{face}",
                        "title": plant_label(face),
                        "path": f"/production/stations?station={face}",
                        "route_no": face,
                    }
                )
            continue
        out.append(
            {
                "key": f"prd-st-{no}",
                "title": PLANT_STATION_LABELS.get(no, no),
                "path": f"/production/stations?station={no}",
                "route_no": no,
            }
        )
    return out
