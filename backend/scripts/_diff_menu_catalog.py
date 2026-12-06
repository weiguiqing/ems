# -*- coding: utf-8 -*-
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from module_perm_service import ALL_PAGE_KEYS, PAGE_CATALOG

menu = (ROOT.parent / "frontend" / "src" / "menu" / "index.ts").read_text(encoding="utf-8")
blocks = re.findall(r"\{([^{}]*key:\s*'([^']+)'[^{}]*)\}", menu, re.S)
leaf = []
for body, key in blocks:
    if "path:" in body and not key.startswith("flow-"):
        title_m = re.search(r"title:\s*'([^']+)'", body)
        group_m = re.search(r"group:\s*'([^']+)'", body)
        leaf.append((key, title_m.group(1) if title_m else key, group_m.group(1) if group_m else ""))
missing = [(k, t, g) for k, t, g in leaf if k not in ALL_PAGE_KEYS]
print("menu_leaves", len(leaf))
print("catalog", len(PAGE_CATALOG))
print("missing", len(missing))
for x in missing:
    print(x)
