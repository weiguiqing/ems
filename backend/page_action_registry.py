# -*- coding: utf-8 -*-
"""页面按钮 → MRS 七动作映射（角色矩阵唯一业务说明源）。

鉴权动作用 view/add/edit/delete/audit/unaudit/export/ops；
ops=列表「操作」列显隐。本表供角色管理「本页按钮归属」提示、审计脚本、前端接线对照。
"""
from __future__ import annotations

from typing import Any

# action 必须是 MRS 七动作之一
PAGE_ACTION_REGISTRY: dict[str, list[dict[str, str]]] = {
    "plan-pmc-pool": [
        {"code": "kit_detail", "title": "明细", "action": "view"},
        {"code": "kit_run", "title": "运算", "action": "edit"},
        {"code": "kit_batch_run", "title": "批量运算", "action": "edit"},
        {"code": "kit_export", "title": "导出明细", "action": "export"},
        {"code": "assign_line", "title": "排线", "action": "edit"},
        {"code": "unlock", "title": "解锁", "action": "unaudit"},
        {"code": "pool_delete", "title": "删除", "action": "delete"},
    ],
    "plan-pmc-schedule": [
        {"code": "release", "title": "下达", "action": "audit"},
        {"code": "edit_task", "title": "编辑任务", "action": "edit"},
        {"code": "assign_line", "title": "排线/改线", "action": "edit"},
        {"code": "lock", "title": "锁料", "action": "edit"},
        {"code": "unlock", "title": "解锁", "action": "unaudit"},
        {"code": "unassign", "title": "撤回挂线", "action": "edit"},
        {"code": "reorder", "title": "排序", "action": "edit"},
    ],
    "plan-mc-kitting": [
        {"code": "kit_run", "title": "开始运算", "action": "edit"},
        {"code": "kit_lock", "title": "锁料", "action": "audit"},
        {"code": "kit_unlock", "title": "解锁", "action": "unaudit"},
        {"code": "kit_export", "title": "导出", "action": "export"},
    ],
    "plan-mc-workbench": [
        {"code": "view_lines", "title": "查看物料", "action": "view"},
        {"code": "export_lines", "title": "导出明细", "action": "export"},
        {"code": "urge", "title": "催料", "action": "edit"},
    ],
    "sales-order-board": [
        {"code": "add", "title": "新增", "action": "add"},
        {"code": "edit", "title": "修改/保存", "action": "edit"},
        {"code": "delete", "title": "删除", "action": "delete"},
        {"code": "export", "title": "导出", "action": "export"},
        {"code": "unaudit", "title": "反审/撤回", "action": "unaudit"},
    ],
    "prd-process": [
        {"code": "add", "title": "新增/从计划下推", "action": "add"},
        {"code": "edit", "title": "修改", "action": "edit"},
        {"code": "delete", "title": "删除/作废", "action": "delete"},
        {"code": "export", "title": "导出", "action": "export"},
        {"code": "audit", "title": "下达相关", "action": "audit"},
    ],
    "prd-purchase-order": [
        {"code": "add", "title": "新建", "action": "add"},
        {"code": "edit", "title": "修改/登记到货", "action": "edit"},
        {"code": "audit", "title": "审核", "action": "audit"},
        {"code": "unaudit", "title": "反审", "action": "unaudit"},
    ],
    "info-customer": [
        {"code": "add", "title": "新增", "action": "add"},
        {"code": "edit", "title": "修改", "action": "edit"},
        {"code": "delete", "title": "删除", "action": "delete"},
    ],
    "info-goods": [
        {"code": "add", "title": "新增", "action": "add"},
        {"code": "edit", "title": "修改", "action": "edit"},
        {"code": "delete", "title": "删除", "action": "delete"},
        {"code": "export", "title": "导出", "action": "export"},
    ],
    "org-roles": [
        {"code": "add", "title": "新增角色", "action": "add"},
        {"code": "edit", "title": "编辑角色", "action": "edit"},
        {"code": "delete", "title": "删除角色", "action": "delete"},
    ],
    "prd-purchase-receipt": [
        {"code": "post", "title": "过账入库", "action": "audit"},
        {"code": "reverse", "title": "反审", "action": "unaudit"},
    ],
    "prd-outsource-return": [
        {"code": "confirm", "title": "确认退货", "action": "audit"},
        {"code": "reverse", "title": "反审", "action": "unaudit"},
    ],
}

# 齐套运算/解锁：待排池、指挥台、MC齐套、MC工作台共用接口
KIT_WRITE_PAGES = (
    "plan-mc-kitting",
    "plan-pmc-pool",
    "plan-pmc-schedule",
    "plan-mc-workbench",
)
PMC_ASSIGN_PAGES = ("plan-pmc-pool", "plan-pmc-schedule")
PMC_SCHEDULE_PAGES = ("plan-pmc-schedule", "plan-pmc-pool")


def registry_for_page(page_key: str) -> list[dict[str, str]]:
    return list(PAGE_ACTION_REGISTRY.get((page_key or "").strip()) or [])


def registry_hints(page_key: str) -> list[str]:
    """角色 UI 文案：运算、排线→修改；解锁→反审核"""
    from module_perm_service import MRS_ACTIONS

    title_of = {k: t for k, t in MRS_ACTIONS}
    buckets: dict[str, list[str]] = {}
    for row in registry_for_page(page_key):
        act = row.get("action") or ""
        title = row.get("title") or row.get("code") or ""
        if not act or not title:
            continue
        buckets.setdefault(act, []).append(title)
    hints: list[str] = []
    for act, titles in buckets.items():
        mrs = title_of.get(act, act)
        hints.append(f"{'、'.join(titles)}→{mrs}")
    return hints


def serialize_registry() -> dict[str, Any]:
    pages: dict[str, Any] = {}
    for key, rows in PAGE_ACTION_REGISTRY.items():
        pages[key] = {
            "buttons": rows,
            "hints": registry_hints(key),
        }
    return {"pages": pages}
