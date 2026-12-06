"""账号子页权限：勾选即开、去掉即关，立即写库生效。"""
from __future__ import annotations

import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import User
from system_auth import is_global_admin_username

# 子页目录（与前端 menu key 对齐）
PAGE_CATALOG: list[dict[str, str]] = [
    {"key": "dashboard", "group": "首页", "title": "首页看板"},
    {"key": "quotation", "group": "报价", "title": "订单报价"},
    {"key": "orders-list", "group": "订单中心", "title": "订单列表"},
    {"key": "laser-register", "group": "订单中心", "title": "镭雕登记"},
    {"key": "production-daily", "group": "生产", "title": "生产日报"},
    {"key": "warehouse-materials", "group": "仓库管理", "title": "物料明细"},
    {"key": "warehouse-finished", "group": "仓库管理", "title": "成品库存"},
    {"key": "warehouse-pack-boxes", "group": "仓库管理", "title": "批次记录"},
    {"key": "warehouse-tooling", "group": "仓库管理", "title": "工装登记"},
    {"key": "eng-docs", "group": "前端工程", "title": "工程资料"},
    {"key": "eng-control", "group": "前端工程", "title": "替代料管制"},
    {"key": "eng-sub", "group": "前端工程", "title": "替代料"},
    {"key": "eng-process", "group": "前端工程", "title": "工序对照"},
    {"key": "plan-home", "group": "计划", "title": "计划首页"},
    {"key": "plan-mc-kitting", "group": "计划", "title": "MC齐套运算"},
    {"key": "plan-mc-workbench", "group": "PMC", "title": "MC工作台"},
    {"key": "plan-pmc-pool", "group": "PMC", "title": "待排池"},
    {"key": "plan-pmc-schedule", "group": "PMC", "title": "生产指挥台"},
    {"key": "qc-aoi-repair", "group": "品质管理", "title": "AOI维修改判"},
    {"key": "qc-process-defects", "group": "品质管理", "title": "制程不良看板"},
    {"key": "qc-complaints", "group": "品质管理", "title": "客诉看板"},
    {"key": "qc-barcode-trace", "group": "品质", "title": "板码追溯"},
    {"key": "qc-dip-first-article", "group": "品质管理", "title": "DIP首件"},
    {"key": "qc-smt-ipqc", "group": "品质管理", "title": "SMT巡检"},
    {"key": "hr-staff", "group": "人事管理", "title": "员工档案"},
    {"key": "hr-attendance", "group": "人事管理", "title": "请假登记"},
    {"key": "settings-sync", "group": "系统设置", "title": "同步状态"},
    {"key": "pda", "group": "PDA", "title": "PDA 扫码"},
    # 现行侧栏（SOP 流程）
    {"key": "info-customer", "group": "业务", "title": "客户档案"},
    {"key": "sales-order-board", "group": "业务", "title": "PCBA订单"},
    {"key": "sales-order-finished", "group": "业务", "title": "成品订单"},
    {"key": "sales-order-repair", "group": "业务", "title": "返修订单"},
    {"key": "sales-order-self", "group": "业务", "title": "自购料订单"},
    {"key": "eng-order-confirm", "group": "工程", "title": "订单核对"},
    {"key": "info-bom-import", "group": "工程", "title": "BOM导入"},
    {"key": "info-bom", "group": "工程", "title": "BOM清单"},
    {"key": "eng-placement-import", "group": "工程", "title": "坐标导入"},
    {"key": "eng-placement", "group": "工程", "title": "坐标清单"},
    {"key": "eng-gerber-import", "group": "工程", "title": "Gerber导入"},
    {"key": "eng-gerber", "group": "工程", "title": "Gerber清单"},
    {"key": "eng-material-control", "group": "工程", "title": "替代料管制"},
    {"key": "eng-process-flow", "group": "工程", "title": "工艺流程"},
    {"key": "eng-std-hours", "group": "工程", "title": "标准工时"},
    {"key": "eng-work-sop", "group": "工程", "title": "作业指导书"},
    {"key": "eng-barcode-print", "group": "工程", "title": "条码打印登记"},
    {"key": "so-flow", "group": "流程", "title": "订单进度"},
    {"key": "prd-plan", "group": "PMC", "title": "排产计划(已并入指挥台)"},
    {"key": "prd-pick", "group": "仓库", "title": "发料计划"},
    {"key": "prd-kit", "group": "PMC", "title": "物料齐套"},
    {"key": "prd-order-track", "group": "生产", "title": "订单进度"},
    {"key": "prd-purchase-plan", "group": "采购", "title": "采购计划"},
    {"key": "prd-purchase-order", "group": "采购", "title": "采购单"},
    {"key": "prd-purchase-inspect", "group": "采购", "title": "采购送检"},
    {"key": "prd-purchase-receipt", "group": "采购", "title": "采购收货"},
    {"key": "prd-purchase-return", "group": "采购", "title": "采购退货"},
    {"key": "plan-outsource", "group": "委外", "title": "委外计划"},
    {"key": "prd-outsource-order", "group": "委外", "title": "委外单"},
    {"key": "prd-outsource-inspect", "group": "委外", "title": "委外送检"},
    {"key": "prd-outsource-receipt", "group": "委外", "title": "委托入库"},
    {"key": "prd-outsource-return", "group": "委外", "title": "委外退货"},
    {"key": "scan-resolve", "group": "仓库", "title": "扫码认码/追溯"},
    {"key": "scan-wh-inbound", "group": "仓库", "title": "扫码入库"},
    {"key": "scan-wh-pick", "group": "仓库", "title": "SMT/DIP/组装扫码领料"},
    {"key": "scan-wh-issue", "group": "仓库", "title": "领料/退料扫码"},
    {"key": "stock-inbound", "group": "仓库", "title": "物料入库"},
    {"key": "stock-material-progress", "group": "仓库", "title": "物料进度"},
    {"key": "stock-customer-supply", "group": "仓库", "title": "订单物料核实"},
    {"key": "info-goods", "group": "仓库", "title": "货品库存"},
    {"key": "stock-lineside", "group": "仓库", "title": "线边仓"},
    {"key": "stock-fg-self", "group": "仓库", "title": "整机成品仓"},
    {"key": "stock-stocktake", "group": "仓库", "title": "库存盘点"},
    {"key": "stock-wh", "group": "仓库", "title": "仓库档案"},
    {"key": "plan-pmc-today", "group": "PMC", "title": "今日生产"},
    {"key": "plan-pmc-clearance", "group": "PMC", "title": "清尾看板"},
    {"key": "plan-ship-plan", "group": "PMC", "title": "发货计划"},
    {"key": "prd-process", "group": "生产", "title": "生产制令单"},
    {"key": "prd-tasks", "group": "生产", "title": "生产任务"},
    {"key": "prd-line-receive", "group": "仓库", "title": "车间领用（进度/发料计划）"},
    {"key": "prd-floor", "group": "生产", "title": "现场过站"},
    {"key": "prd-repair-smt", "group": "生产", "title": "SMT维修"},
    {"key": "prd-repair-dip", "group": "生产", "title": "DIP维修"},
    {"key": "prd-repair-test", "group": "生产", "title": "单板功能维修"},
    {"key": "prd-repair-assy", "group": "生产", "title": "整机维修"},
    {"key": "prd-shop-supp", "group": "生产", "title": "车间申补"},
    {"key": "prd-binds", "group": "生产", "title": "绑料明细"},
    {"key": "prd-smt-board", "group": "车间看板", "title": "SMT车间看板"},
    {"key": "qc-dashboard", "group": "品质", "title": "品质看板"},
    {"key": "qc-monthly-sync", "group": "品质", "title": "月报同步"},
    {"key": "qc-lot-inspect", "group": "品质", "title": "IPQC批检"},
    {"key": "qc-repair", "group": "品质", "title": "维修管理"},
    {"key": "qc-process-qc", "group": "品质", "title": "制程QC"},
    {"key": "qc-events", "group": "品质", "title": "异常与巡检"},
    {"key": "prd-in", "group": "出货", "title": "生产入库"},
    {"key": "prd-in-board", "group": "出货", "title": "PCBA半成品仓"},
    {"key": "prd-in-finished", "group": "出货", "title": "整机成品仓"},
    {"key": "ship-issue", "group": "出货", "title": "销售出库"},
    {"key": "ship-packing-scan", "group": "出货", "title": "包装扫码"},
    {"key": "ship-delivery", "group": "出货", "title": "发货单"},
    {"key": "fin-order-confirm", "group": "财务", "title": "订单确认"},
    {"key": "ship-so-recon", "group": "财务", "title": "核算对账"},
    {"key": "org-roles", "group": "系统", "title": "角色管理"},
    {"key": "org-departments", "group": "系统", "title": "部门管理"},
    {"key": "org-positions", "group": "系统", "title": "岗位管理"},
    {"key": "ship-finished-packing", "group": "出货", "title": "成品装箱"},
    {"key": "qc-type5", "group": "品质", "title": "制程异常"},
    {"key": "qc-type9", "group": "品质", "title": "IPQC巡检"},
]

ALL_PAGE_KEYS = frozenset(p["key"] for p in PAGE_CATALOG)

# 旧 key → 现行 key（1:1 兼容，不扩权）。鉴权只走 canonicalize，不走 PAGE_ALIASES。
LEGACY_PAGE_REMAP: dict[str, str] = {
    "fin-order-approve": "fin-order-confirm",
    "plan-pre-production": "plan-mc-workbench",
    "qa-production": "qc-dashboard",
    "qa-purchase-inspect": "qc-dashboard",
    "scan-station": "prd-floor",
    "scan-sn": "prd-floor",
    "prd-wip": "prd-floor",
    "prd-repair": "prd-repair-smt",
    "prd-battlefield": "prd-floor",
}

# 仅供菜单软关联 / 历史脚本；禁止用于 effective_pages / OrgRole 鉴权
PAGE_ALIASES: dict[str, tuple[str, ...]] = {
    "fin-order-approve": ("fin-order-confirm",),
    "orders-list": ("sales-order-board", "sales-order-finished", "prd-order-track", "so-flow"),
    "warehouse-materials": ("info-goods", "stock-inbound", "stock-lineside", "stock-material-progress"),
    "stock-material-progress": ("stock-inbound", "prd-pick", "plan-mc-workbench", "prd-order-track"),
    "warehouse-finished": ("prd-in", "prd-in-board", "prd-in-finished", "info-goods"),
    "prd-in": ("prd-in-board", "prd-in-finished"),
    "prd-in-board": ("prd-in",),
    "prd-in-finished": ("prd-in",),
    "plan-home": ("plan-pmc-schedule", "plan-pmc-pool", "plan-mc-workbench", "prd-plan"),
    "plan-pre-production": ("plan-mc-workbench", "plan-pmc-pool"),
    "info-goods": ("stock-lineside",),
    "plan-mc-kitting": ("prd-kit", "plan-mc-workbench"),
    "prd-kit": ("plan-mc-workbench", "plan-mc-kitting"),
    "plan-mc-workbench": ("prd-kit", "plan-mc-kitting", "plan-pmc-schedule", "plan-pmc-pool"),
    "plan-pmc-schedule": (
        "plan-pmc-pool",
        "plan-mc-workbench",
        "prd-plan",
        "prd-process",
        "prd-tasks",
        "plan-outsource",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
    ),
    "plan-pmc-pool": (
        "plan-pmc-schedule",
        "plan-mc-workbench",
        "prd-plan",
        "plan-outsource",
    ),
    "prd-plan": ("plan-pmc-schedule", "plan-pmc-pool", "plan-mc-workbench", "plan-outsource"),
    "prd-purchase-plan": (
        "prd-purchase-inspect",
        "prd-purchase-receipt",
        "prd-purchase-return",
        "plan-outsource",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
    ),
    "prd-purchase-order": (
        "prd-purchase-inspect",
        "prd-purchase-receipt",
        "prd-purchase-return",
        "plan-outsource",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
    ),
    "prd-purchase-inspect": ("prd-purchase-receipt", "prd-purchase-return"),
    "prd-purchase-receipt": ("prd-purchase-inspect", "prd-purchase-return"),
    "prd-purchase-return": ("prd-purchase-inspect", "prd-purchase-receipt"),
    "plan-outsource": (
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
    ),
    "prd-outsource-order": (
        "plan-outsource",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
    ),
    "prd-outsource-inspect": ("prd-outsource-receipt", "prd-outsource-return"),
    "prd-outsource-receipt": ("prd-outsource-inspect", "prd-outsource-return"),
    "prd-outsource-return": ("prd-outsource-inspect", "prd-outsource-receipt"),
    "stock-inbound": ("prd-outsource-receipt", "prd-outsource-return", "stock-material-progress"),
    "ship-issue": ("ship-packing-scan", "ship-delivery", "warehouse-pack-boxes"),
    "ship-delivery": ("ship-packing-scan", "ship-issue"),
    "ship-packing-scan": ("ship-issue", "ship-delivery"),
    "qc-dashboard": ("prd-outsource-inspect",),
    "prd-tasks": ("prd-process", "plan-pmc-schedule", "plan-pmc-pool"),
    "qa-production": ("qc-dashboard", "qc-monthly-sync", "qc-lot-inspect", "qc-repair", "qc-process-qc", "qc-events", "qc-barcode-trace"),
    "qa-purchase-inspect": ("qc-dashboard", "qc-monthly-sync"),
    "eng-docs": ("info-bom", "info-bom-import"),
    "eng-control": ("eng-material-control",),
    "pda": (
        "scan-resolve",
        "scan-wh-inbound",
        "scan-wh-pick",
        "scan-wh-issue",
    ),
    "production-daily": ("prd-floor", "prd-order-track", "prd-smt-board"),
    "prd-floor": (
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
        "prd-smt-board",
    ),
    "prd-process": (
        "prd-tasks",
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
        "prd-smt-board",
    ),
    "prd-battlefield": (
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
        "prd-smt-board",
    ),
    "prd-wip": ("prd-floor",),
    "prd-repair": (
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
    ),
    "scan-station": ("prd-floor",),
    "scan-sn": ("prd-floor",),
}

# 敏感页：非对应角色不得出现在 effective 矩阵（防 OrgRole 脏数据越权）
SENSITIVE_FIN_PAGES = frozenset({"fin-order-confirm", "ship-so-recon", "fin-order-approve"})
SENSITIVE_ENG_PAGES = frozenset({"eng-order-confirm"})
FIN_ROLE_CODES = frozenset({"admin", "finance", "pmc"})
ENG_CONFIRM_ROLE_CODES = frozenset(
    {"admin", "pmc", "planner", "engineering", "eng_importer", "eng_auditor"}
)


def canonicalize_page_key(raw: str) -> Optional[str]:
    """目录内 key 或旧 key 1:1 映射；不做别名扩权。"""
    k = (raw or "").strip()
    if not k:
        return None
    if k in ALL_PAGE_KEYS:
        return k
    mapped = LEGACY_PAGE_REMAP.get(k)
    if mapped and mapped in ALL_PAGE_KEYS:
        return mapped
    return None


def expand_pages(keys: list[str]) -> list[str]:
    """菜单软关联用；鉴权请用 filter_auth_matrix / canonicalize_page_key。"""
    out: set[str] = set()
    for raw in keys:
        k = (raw or "").strip()
        if not k:
            continue
        ck = canonicalize_page_key(k) or k
        out.add(ck)
        out.update(PAGE_ALIASES.get(k, ()))
        out.update(PAGE_ALIASES.get(ck, ()))
    return sorted(out)


# MRS 界面动作（名称固定，不另起词）
# ops=列表「操作」列显隐；与增删改审分开勾选
MRS_ACTIONS: list[tuple[str, str]] = [
    ("view", "查看"),
    ("add", "新增"),
    ("edit", "修改"),
    ("delete", "删除"),
    ("audit", "审核"),
    ("unaudit", "反审核"),
    ("export", "导出"),
    ("ops", "操作列"),
]
ALL_ACTIONS = tuple(k for k, _ in MRS_ACTIONS)
FULL_ACTIONS = list(ALL_ACTIONS)
# 有写动作的旧矩阵未存 ops 时，迁移回填用（读时不自动补，避免无法单独关掉操作列）
_WRITE_ACTIONS_FOR_OPS = frozenset({"add", "edit", "delete", "audit", "unaudit"})


def normalize_acts(acts: Any) -> list[str]:
    out: list[str] = []
    if isinstance(acts, str):
        acts = [acts]
    for raw in acts or []:
        k = str(raw).strip().lower()
        if k in ALL_ACTIONS and k not in out:
            out.append(k)
    if out and "view" not in out:
        out.insert(0, "view")
    return out


def backfill_ops_action(acts: list[str]) -> list[str]:
    """旧矩阵有写动作但无 ops → 补操作列（仅迁移脚本用）。"""
    out = normalize_acts(acts)
    if out and "ops" not in out and any(a in _WRITE_ACTIONS_FOR_OPS for a in out):
        out.append("ops")
    return out


def filter_auth_matrix(matrix: dict[str, list[str]]) -> dict[str, list[str]]:
    """鉴权矩阵：仅显式/遗留映射页，合并同 key 动作。"""
    out: dict[str, list[str]] = {}
    for k, acts in (matrix or {}).items():
        ck = canonicalize_page_key(str(k))
        if not ck:
            continue
        na = normalize_acts(list(out.get(ck, [])) + list(acts or []))
        if na:
            out[ck] = na
    return out


def strip_sensitive_for_role(matrix: dict[str, list[str]], role: str, username: str = "") -> dict[str, list[str]]:
    """默认角色兜底时剥敏感页。OrgRole 显式勾选不走此函数（勾了必显；写接口仍有角色双闸）。"""
    name = (username or "").strip().lower()
    if is_global_admin_username(name) or (role or "") == "admin":
        return dict(matrix or {})
    out = dict(matrix or {})
    code = (role or "").strip()
    if code not in FIN_ROLE_CODES:
        for k in list(out):
            if k in SENSITIVE_FIN_PAGES or canonicalize_page_key(k) in SENSITIVE_FIN_PAGES:
                out.pop(k, None)
    if code not in ENG_CONFIRM_ROLE_CODES:
        for k in list(SENSITIVE_ENG_PAGES):
            out.pop(k, None)
    return out


def parse_perm_blob(raw: Optional[str] | Any) -> dict[str, list[str]]:
    """角色/账号权限：list=旧版仅菜单（视为全部动作）；dict=MRS 矩阵。"""
    data: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except Exception:
            return {}
    if data is None:
        return {}
    matrix: dict[str, list[str]] = {}
    if isinstance(data, list):
        for x in data:
            k = str(x).strip()
            if k:
                matrix[k] = list(FULL_ACTIONS)
    elif isinstance(data, dict):
        actions = data.get("actions") if isinstance(data.get("actions"), dict) else None
        pages = data.get("pages") if isinstance(data.get("pages"), list) else None
        if actions is not None or pages is not None:
            for k in pages or []:
                kk = str(k).strip()
                if kk:
                    matrix[kk] = list(FULL_ACTIONS)
            if isinstance(actions, dict):
                for k, acts in actions.items():
                    kk = str(k).strip()
                    if not kk:
                        continue
                    na = normalize_acts(acts)
                    if na:
                        matrix[kk] = na
                    else:
                        matrix.pop(kk, None)
        else:
            for k, acts in data.items():
                kk = str(k).strip()
                if not kk or kk in {"mode", "extra", "deny"}:
                    continue
                na = normalize_acts(acts)
                if na:
                    matrix[kk] = na
    return {k: v for k, v in matrix.items() if k}


def serialize_perm_matrix(matrix: dict[str, list[str]]) -> str:
    clean: dict[str, list[str]] = {}
    for k, acts in (matrix or {}).items():
        kk = str(k).strip()
        na = normalize_acts(acts)
        if kk and na:
            clean[kk] = na
    pages = sorted(k for k, acts in clean.items() if "view" in acts)
    return json.dumps({"pages": pages, "actions": clean}, ensure_ascii=False)


def expand_actions(matrix: dict[str, list[str]]) -> dict[str, list[str]]:
    """菜单软关联扩权；鉴权路径请用 filter_auth_matrix，勿调用本函数。"""
    out: dict[str, set[str]] = {}
    for k, acts in (matrix or {}).items():
        kk = canonicalize_page_key(str(k)) or str(k).strip()
        if not kk:
            continue
        bucket = out.setdefault(kk, set())
        bucket.update(normalize_acts(acts))
        for alias in PAGE_ALIASES.get(str(k).strip(), ()):
            out.setdefault(alias, set()).update(normalize_acts(acts))
        for alias in PAGE_ALIASES.get(kk, ()):
            out.setdefault(alias, set()).update(normalize_acts(acts))
    return {k: sorted(v) for k, v in out.items() if v}


def pages_from_matrix(matrix: dict[str, list[str]]) -> list[str]:
    return sorted(k for k, acts in (matrix or {}).items() if "view" in (acts or []))


# 全局管理员（WGQ / dx001）不可关掉账号权限与同步状态
GLOBAL_ADMIN_LOCKED_KEYS = frozenset({"settings-account-perms", "settings-sync"})
WGQ_LOCKED_KEYS = GLOBAL_ADMIN_LOCKED_KEYS  # 兼容旧名
ADMIN_LOCKED_KEYS = frozenset({"settings-sync"})

# 角色默认子页（与历史菜单大致对齐）
ROLE_DEFAULT_PAGES: dict[str, list[str]] = {
    # admin 默认不含「账号权限」（仅全局管理员可见）
    "admin": sorted(ALL_PAGE_KEYS),
    # PMC：与管理员相同，但不含数据看板、订单报价、账号权限
    "pmc": sorted(ALL_PAGE_KEYS - {"dashboard", "quotation", "settings-account-perms"}),
    "planner": [
        "orders-list",
        "laser-register",
        "production-daily",
        "warehouse-finished",
        "warehouse-pack-boxes",
        "warehouse-tooling",
        "eng-docs",
        "eng-control",
        "eng-sub",
        "eng-process",
        "eng-order-confirm",
        "plan-home",
        "plan-mc-kitting",
        "plan-mc-workbench",
        "plan-pmc-pool",
        "plan-pmc-schedule",
        "plan-outsource",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
        "qc-aoi-repair",
        "qc-process-defects",
        "qc-complaints",
        "qc-barcode-trace",
        "qc-dip-first-article",
        "qc-smt-ipqc",
        "pda",
        "prd-plan",
        "prd-pick",
        "prd-kit",
        "prd-process",
        "prd-tasks",
        "prd-line-receive",
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
        "prd-smt-board",
        "so-flow",
        "info-bom",
        "info-bom-import",
    ],
    "warehouse": [
        "orders-list",
        "production-daily",
        "warehouse-materials",
        "warehouse-finished",
        "warehouse-pack-boxes",
        "warehouse-tooling",
        "eng-control",
        "pda",
        "prd-pick",
        "so-flow",
        "scan-resolve",
        "scan-wh-inbound",
        "scan-wh-pick",
        "scan-wh-issue",
        "stock-inbound",
        "stock-material-progress",
        "stock-customer-supply",
        "info-goods",
        "stock-lineside",
        "stock-wh",
        "prd-outsource-receipt",
        "prd-outsource-return",
        "prd-in",
        "prd-in-board",
        "prd-in-finished",
        "ship-issue",
        "ship-packing-scan",
        "ship-delivery",
        "info-bom",
        "info-bom-import",
    ],
    "engineering": [
        "orders-list",
        "eng-docs",
        "eng-control",
        "eng-sub",
        "eng-order-confirm",
        "info-bom",
        "info-bom-import",
        "eng-placement-import",
        "eng-placement",
        "eng-gerber-import",
        "eng-gerber",
        "eng-material-control",
        "eng-barcode-print",
        "so-flow",
    ],
    "eng_importer": [
        "orders-list",
        "eng-docs",
        "eng-control",
        "eng-sub",
        "eng-process",
    ],
    "eng_viewer": ["orders-list", "eng-docs", "eng-control"],
    "eng_auditor": [
        "orders-list",
        "warehouse-materials",
        "warehouse-finished",
        "warehouse-pack-boxes",
        "warehouse-tooling",
        "eng-docs",
        "eng-control",
        "eng-order-confirm",
    ],
    # 包装/现场默认不要挂 orders-list：别名会扩到业务订单/全链路，造成越权入口
    "floor": ["pda", "prd-line-receive", "stock-lineside", "prd-smt-board"],
    "packing": ["pda", "warehouse-pack-boxes", "ship-packing-scan"],
    "smt_scan": ["pda"],
    "laser": ["laser-register", "pda"],
    "hr": ["hr-staff", "hr-attendance"],
    "sales": [
        "info-customer",
        "sales-order-board",
        "sales-order-finished",
        "sales-order-repair",
        "sales-order-self",
        "so-flow",
        "info-bom",
        "info-bom-import",
        "orders-list",
    ],
    "purchasing": [
        "prd-purchase-plan",
        "prd-purchase-order",
        "prd-purchase-inspect",
        "prd-purchase-receipt",
        "prd-purchase-return",
        "plan-outsource",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "prd-outsource-receipt",
        "prd-outsource-return",
        "so-flow",
        "info-bom",
        "info-bom-import",
        "orders-list",
    ],
    "production": [
        "prd-process",
        "prd-tasks",
        "prd-line-receive",
        "prd-order-track",
        "prd-floor",
        "prd-repair-smt",
        "prd-repair-dip",
        "prd-repair-test",
        "prd-repair-assy",
        "prd-shop-supp",
        "prd-binds",
        "prd-smt-board",
        "prd-outsource-order",
        "prd-outsource-inspect",
        "scan-resolve",
        "so-flow",
        "info-bom",
        "production-daily",
        "pda",
        "orders-list",
        "stock-lineside",
        "prd-pick",
    ],
    "quality": [
        "qc-dashboard",
        "qc-monthly-sync",
        "qc-lot-inspect",
        "qc-repair",
        "qc-process-qc",
        "qc-events",
        "prd-outsource-inspect",
        "scan-resolve",
        "so-flow",
        "info-bom",
        "prd-floor",
        "orders-list",
        "qc-aoi-repair",
        "qc-process-defects",
        "qc-complaints",
        "qc-barcode-trace",
        "qc-dip-first-article",
        "qc-smt-ipqc",
    ],
    "finance": ["fin-order-confirm", "ship-so-recon", "so-flow"],
}

# 用户名额外默认（历史白名单）
USERNAME_BONUS_PAGES: dict[str, list[str]] = {
    "dx001": ["dashboard", "quotation", "settings-account-perms"],
    "dx002": ["dashboard"],
    "dx003": ["dashboard"],
    "wgq": ["dashboard", "quotation", "settings-account-perms"],
    # 黄星：品质改判 + 工程全局（替代料/工序对照）+ 生产日报（含编码明细/复制）
    "dxsmt001": ["qc-aoi-repair", "eng-sub", "eng-process", "production-daily"],
    # 邱梦林 / 任玉娴：工程管理全套子页（资料/管制/替代料/工序）
    "dxgc": ["eng-docs", "eng-control", "eng-sub", "eng-process", "warehouse-pack-boxes", "warehouse-finished"],
    "dxgc002": ["eng-docs", "eng-control", "eng-sub", "eng-process", "warehouse-pack-boxes", "warehouse-finished"],
}


def _parse_stored(raw: Optional[str]) -> Optional[list[str]]:
    if raw is None or not str(raw).strip():
        return None
    matrix = filter_auth_matrix(parse_perm_blob(raw))
    if not matrix:
        return None
    keys = pages_from_matrix(matrix)
    return keys or None


def _parse_stored_actions(raw: Optional[str]) -> Optional[dict[str, list[str]]]:
    if raw is None or not str(raw).strip():
        return None
    matrix = filter_auth_matrix(parse_perm_blob(raw))
    return matrix or None


def org_role_matrix(db: Optional[Session], role_code: str) -> Optional[dict[str, list[str]]]:
    if db is None:
        return None
    code = (role_code or "").strip()
    if not code:
        return None
    from models import OrgRole

    row = (
        db.query(OrgRole)
        .filter(OrgRole.code == code, OrgRole.is_active.is_(True))
        .first()
    )
    if not row or not (row.page_keys or "").strip():
        return None
    matrix = filter_auth_matrix(parse_perm_blob(row.page_keys))
    return matrix or None


def org_role_page_keys(db: Optional[Session], role_code: str) -> Optional[list[str]]:
    matrix = org_role_matrix(db, role_code)
    if not matrix:
        return None
    keys = pages_from_matrix(matrix)
    return keys or None


def role_default_actions(role: str, username: str = "") -> dict[str, list[str]]:
    pages = role_default_pages(role, username)
    return {k: list(FULL_ACTIONS) for k in pages}


def role_default_pages(role: str, username: str = "") -> list[str]:
    role = (role or "").strip()
    pages = set(ROLE_DEFAULT_PAGES.get(role, ["so-flow", "orders-list", "pda"]))
    name = (username or "").strip().lower()
    for k in USERNAME_BONUS_PAGES.get(name, []):
        ck = canonicalize_page_key(k)
        if ck:
            pages.add(ck)
    if role == "admin":
        pages |= ADMIN_LOCKED_KEYS
        pages.update(k for k in ALL_PAGE_KEYS if k not in {"settings-account-perms"})
    if is_global_admin_username(name):
        pages |= GLOBAL_ADMIN_LOCKED_KEYS
        pages.add("settings-account-perms")
    # 鉴权默认：显式页，不走 PAGE_ALIASES 扩权
    return sorted(p for p in pages if p in ALL_PAGE_KEYS)


def _lock_actions(
    matrix: dict[str, list[str]],
    role: str,
    username: str,
    *,
    strip_sensitive: bool = True,
) -> dict[str, list[str]]:
    name = (username or "").strip().lower()
    out = filter_auth_matrix(matrix)
    if (role or "") == "admin":
        for k in ADMIN_LOCKED_KEYS:
            out[k] = list(FULL_ACTIONS)
    if is_global_admin_username(name):
        for k in GLOBAL_ADMIN_LOCKED_KEYS:
            out[k] = list(FULL_ACTIONS)
        out["settings-account-perms"] = list(FULL_ACTIONS)
    elif "settings-account-perms" in out and not is_global_admin_username(name):
        out.pop("settings-account-perms", None)
    for k in USERNAME_BONUS_PAGES.get(name, []):
        ck = canonicalize_page_key(k)
        if ck:
            out.setdefault(ck, list(FULL_ACTIONS))
    if strip_sensitive:
        return strip_sensitive_for_role(out, role, name)
    return out


def effective_actions(user: User, db: Optional[Session] = None) -> tuple[dict[str, list[str]], str]:
    """返回 (page→动作, mode)。只跟角色，账号单独矩阵不再生效。"""
    from sqlalchemy.orm import object_session

    name = (user.username or "").strip().lower()
    role = user.role or ""
    sess = db or object_session(user)
    # 全局管理员（WGQ / dx001 等）：不受 OrgRole 冻结矩阵限制，始终全量
    if is_global_admin_username(name):
        return _lock_actions(role_default_actions("admin", user.username or ""), "admin", name, strip_sensitive=False), "role"
    # 权限只跟角色；OrgRole 显式勾选：勾了必显（不再剥敏感页）
    org = org_role_matrix(sess, role)
    if org:
        return _lock_actions(org, role, name, strip_sensitive=False), "role"
    # 无 OrgRole 矩阵时走默认页，敏感页仍剥离
    return _lock_actions(role_default_actions(role, user.username or ""), role, name, strip_sensitive=True), "role"


def effective_pages(user: User, db: Optional[Session] = None) -> tuple[list[str], str]:
    """返回 (pages, mode)。mode=custom 账号单独勾选；role=跟 MRS 一样跟角色走。"""
    actions, mode = effective_actions(user, db)
    return pages_from_matrix(actions), mode


def serialize_perms(pages: list[str]) -> str:
    matrix = {p: list(FULL_ACTIONS) for p in pages if p in ALL_PAGE_KEYS}
    return serialize_perm_matrix(matrix)


def serialize_account_actions(matrix: dict[str, list[str]]) -> str:
    return serialize_perm_matrix(matrix)


def set_page_enabled(db: Session, user: User, page_key: str, enabled: bool) -> dict[str, Any]:
    key = (page_key or "").strip()
    if key not in ALL_PAGE_KEYS:
        raise ValueError("未知子页")
    role = (user.role or "").strip()
    name = (user.username or "").strip().lower()
    if is_global_admin_username(name) and key in GLOBAL_ADMIN_LOCKED_KEYS and not enabled:
        raise ValueError("全局管理员不可关闭系统设置关键权限")
    if role == "admin" and key in ADMIN_LOCKED_KEYS and not enabled:
        raise ValueError("管理员不可关闭同步状态")
    if key == "settings-account-perms" and not is_global_admin_username(name) and enabled:
        raise ValueError("账号权限仅限 WGQ / dx001")
    matrix, _ = effective_actions(user, db)
    if enabled:
        matrix[key] = list(FULL_ACTIONS)
    else:
        matrix.pop(key, None)
    if role == "admin":
        for k in ADMIN_LOCKED_KEYS:
            matrix[k] = list(FULL_ACTIONS)
    if is_global_admin_username(name):
        for k in GLOBAL_ADMIN_LOCKED_KEYS:
            matrix[k] = list(FULL_ACTIONS)
    else:
        matrix.pop("settings-account-perms", None)
    user.module_perms = serialize_perm_matrix(matrix)
    db.add(user)
    db.commit()
    db.refresh(user)
    pages2, mode = effective_pages(user, db)
    acts, _ = effective_actions(user, db)
    return {
        "user_id": user.id,
        "username": user.username,
        "mode": mode,
        "pages": pages2,
        "actions": acts,
        "page_key": key,
        "enabled": key in pages2,
    }


def set_user_actions(db: Session, user: User, matrix: dict[str, list[str]]) -> dict[str, Any]:
    name = (user.username or "").strip().lower()
    role = (user.role or "").strip()
    cleaned = parse_perm_blob(serialize_perm_matrix(matrix))
    if role == "admin":
        for k in ADMIN_LOCKED_KEYS:
            cleaned[k] = list(FULL_ACTIONS)
    if is_global_admin_username(name):
        for k in GLOBAL_ADMIN_LOCKED_KEYS:
            cleaned[k] = list(FULL_ACTIONS)
    else:
        cleaned.pop("settings-account-perms", None)
    user.module_perms = serialize_perm_matrix(cleaned)
    db.add(user)
    db.flush()
    pages, mode = effective_pages(user, db)
    acts, _ = effective_actions(user, db)
    return {
        "user_id": user.id,
        "username": user.username,
        "mode": mode,
        "pages": pages,
        "actions": acts,
    }


def reset_user_actions(db: Session, user: User) -> dict[str, Any]:
    user.module_perms = None
    db.add(user)
    db.flush()
    pages, mode = effective_pages(user, db)
    acts, _ = effective_actions(user, db)
    return {
        "user_id": user.id,
        "username": user.username,
        "mode": mode,
        "pages": pages,
        "actions": acts,
    }


def list_account_perm_matrix(db: Session) -> dict[str, Any]:
    rows = db.query(User).order_by(User.role.asc(), User.username.asc()).all()
    users_out = []
    for u in rows:
        pages, mode = effective_pages(u, db)
        acts, _ = effective_actions(u, db)
        users_out.append(
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name or "",
                "role": u.role or "",
                "department": u.department or "",
                "is_active": bool(u.is_active),
                "mode": mode,
                "pages": pages,
                "actions": acts,
            }
        )
    from page_action_registry import serialize_registry

    return {
        "catalog": PAGE_CATALOG,
        "actions": [{"key": k, "title": t} for k, t in MRS_ACTIONS],
        "button_registry": serialize_registry(),
        "users": users_out,
    }
