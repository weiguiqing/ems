# -*- coding: utf-8 -*-
"""批量：列表「操作」列加 v-if=\"canOps\"，并补齐 usePagePerms 解构。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "frontend" / "src"

# 无 usePagePerms 时按文件名映射 pageKey（维修管理等）
PAGE_KEY_BY_FILE = {
    "QualityRepairsView.vue": "qc-repair",
    "QualitySyncView.vue": "qc-monthly-sync",
    "QualityDashboardView.vue": "qc-dashboard",
    "QualityLotInspectView.vue": "qc-lot-inspect",
    "QualityTypeReportView.vue": "qc-type5",
    "PmcPoolPanel.vue": "plan-pmc-pool",
    "PmcClearanceView.vue": "plan-pmc-clearance",
    "McWorkbenchView.vue": "plan-mc-workbench",
    "OrdersListView.vue": "prd-order-track",
    "ProductionMaterialView.vue": "prd-pick",
    "FgReceiptView.vue": "prd-in",
    "FinishedGoodsView.vue": "warehouse-finished",
    "ShipmentRecordsView.vue": "ship-delivery",
    "MaterialInboundHubView.vue": "stock-inbound",
    "WarehouseView.vue": "info-goods",
    "LineSideStockView.vue": "stock-lineside",
    "ShopSupplementView.vue": "prd-shop-supp",
    "ProcessStationView.vue": "prd-floor",
    "OrderConfirmView.vue": "eng-order-confirm",
    "OrderFinanceApproveView.vue": "fin-order-confirm",
    "SoFinanceReconView.vue": "ship-so-recon",
    "HrStaffView.vue": "hr-staff",
    "ProductionPlanView.vue": "prd-plan",
    "PreProductionPlanView.vue": "plan-mc-workbench",
    "OutsourcePlanView.vue": "plan-outsource",
    "PlacementCatalogView.vue": "eng-placement",
    "GerberCatalogView.vue": "eng-gerber",
    "SalesOrderView.vue": "sales-order-board",
    "PmcAgentView.vue": "plan-pmc-schedule",
    "OrchestratorCenterView.vue": "plan-pmc-schedule",
    "PurchaseAgentView.vue": "prd-purchase-order",
    "QualityAgentView.vue": "qc-dashboard",
    "ProductionAgentView.vue": "prd-process",
    "WarehouseAgentView.vue": "stock-inbound",
    "ScanWarehousePickPanel.vue": "scan-wh-pick",
    "PreOvenAoiRepairView.vue": "qc-aoi-repair",
    "OrgRolesView.vue": "org-roles",
}


def ensure_can_ops_destructure(text: str) -> tuple[str, bool]:
    changed = False
    # const { canAdd, canEdit, ... } = usePagePerms(...)
    pat = re.compile(
        r"(const\s*\{)([^}]*?)(\}\s*=\s*usePagePerms\s*\()",
        re.S,
    )

    def repl(m: re.Match[str]) -> str:
        nonlocal changed
        body = m.group(2)
        if re.search(r"\bcanOps\b", body):
            return m.group(0)
        # insert canOps before closing
        body2 = body.rstrip()
        if body2 and not body2.endswith(","):
            body2 += ","
        body2 += " canOps "
        changed = True
        return f"{m.group(1)}{body2}{m.group(3)}"

    text2 = pat.sub(repl, text)
    return text2, changed


def ensure_ops_vif(text: str) -> tuple[str, int]:
    """给 label=\"操作\" 的 el-table-column 加 v-if=\"canOps\"（已有则跳过）。"""
    n = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal n
        tag = m.group(0)
        if "v-if=" in tag and "canOps" in tag:
            return tag
        # 已有其它 v-if：合成
        if re.search(r"\bv-if=\"", tag):
            tag2 = re.sub(
                r'\bv-if="([^"]*)"',
                lambda mm: f'v-if="({mm.group(1)}) && canOps"',
                tag,
                count=1,
            )
            n += 1
            return tag2
        tag2 = tag.replace("<el-table-column", '<el-table-column v-if="canOps"', 1)
        n += 1
        return tag2

    # 匹配到 label="操作" 的开标签（可能多属性跨行）
    text2 = re.sub(
        r"<el-table-column\b[^>]*\blabel=\"操作\"[^>]*>",
        repl,
        text,
        flags=re.S,
    )
    return text2, n


def inject_usepageperms(text: str, page_key: str) -> tuple[str, bool]:
    if "usePagePerms(" in text:
        return text, False
    # insert import + const
    if "from '@/composables/usePagePerms'" not in text and 'from "@/composables/usePagePerms"' not in text:
        # after first import block line
        m = re.search(r"(<script setup[^>]*>\s*)", text)
        if not m:
            return text, False
        insert_at = m.end()
        imp = "import { usePagePerms } from '@/composables/usePagePerms'\n"
        text = text[:insert_at] + imp + text[insert_at:]
    # add const near other consts after imports
    if "canOps" not in text or "usePagePerms(" not in text:
        m2 = re.search(r"(import .+?\n)(?!import )", text, re.S)
        # find last import
        imports = list(re.finditer(r"^import .+$", text, re.M))
        if not imports:
            return text, False
        pos = imports[-1].end()
        block = f"\nconst {{ canOps }} = usePagePerms('{page_key}')\n"
        text = text[:pos] + block + text[pos:]
    return text, True


def process_file(path: Path) -> list[str]:
    notes: list[str] = []
    raw = path.read_text(encoding="utf-8")
    if 'label="操作"' not in raw:
        return notes
    text = raw
    if "usePagePerms(" not in text:
        key = PAGE_KEY_BY_FILE.get(path.name)
        if not key:
            notes.append(f"SKIP_NO_KEY {path.relative_to(SRC)}")
            return notes
        text, _ = inject_usepageperms(text, key)
        notes.append(f"INJECT {path.relative_to(SRC)} key={key}")
    text, dchg = ensure_can_ops_destructure(text)
    text, n = ensure_ops_vif(text)
    if text != raw:
        path.write_text(text, encoding="utf-8", newline="\n")
        notes.append(f"PATCH {path.relative_to(SRC)} ops_cols={n} destructure={dchg}")
    elif n == 0 and 'v-if="canOps"' in text:
        notes.append(f"OK {path.relative_to(SRC)}")
    return notes


def main() -> int:
    files = sorted(SRC.rglob("*.vue"))
    all_notes: list[str] = []
    for p in files:
        all_notes.extend(process_file(p))
    for n in all_notes:
        print(n)
    patched = sum(1 for n in all_notes if n.startswith("PATCH") or n.startswith("INJECT"))
    skipped = [n for n in all_notes if n.startswith("SKIP")]
    print(f"--- patched_or_inject={patched} skip={len(skipped)}")
    return 0 if not skipped else 1


if __name__ == "__main__":
    raise SystemExit(main())
