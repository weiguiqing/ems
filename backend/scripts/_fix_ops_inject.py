# -*- coding: utf-8 -*-
"""修复：import { 中间被插入 const { canOps } = usePagePerms(...) 的坏文件。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src"

BROKEN = re.compile(
    r"import\s*\{\s*\nconst \{ canOps \} = usePagePerms\('([^']+)'\)\s*\n\s*",
    re.M,
)


def fix_one(text: str) -> tuple[str, str | None]:
    m = BROKEN.search(text)
    if not m:
        return text, None
    page = m.group(1)
    # 去掉插在 import { 后的 const 行，恢复 import {
    text2 = BROKEN.sub("import {\n  ", text, count=1)
    # 若文件里已无独立 canOps 声明，则在 import 区后补一条
    if f"usePagePerms('{page}')" not in text2:
        if "from '@/composables/usePagePerms'" not in text2:
            text2 = re.sub(
                r"(<script setup[^>]*>\s*)",
                r"\1import { usePagePerms } from '@/composables/usePagePerms'\n",
                text2,
                count=1,
            )
        # 插到最后一个单行 import 之后；若没有，插到 script 后
        imports = list(re.finditer(r"^import .+$", text2, re.M))
        pos = imports[-1].end() if imports else 0
        text2 = text2[:pos] + f"\nconst {{ canOps }} = usePagePerms('{page}')\n" + text2[pos:]
    return text2, page


def main() -> int:
    n = 0
    for p in sorted(ROOT.rglob("*.vue")):
        raw = p.read_text(encoding="utf-8")
        if "const { canOps } = usePagePerms(" not in raw:
            continue
        if not BROKEN.search(raw):
            continue
        text, page = fix_one(raw)
        # 可能连续坏多次？一般一次
        while BROKEN.search(text):
            text, page2 = fix_one(text)
            page = page or page2
        if text != raw:
            p.write_text(text, encoding="utf-8", newline="\n")
            print(f"FIXED {p.relative_to(ROOT)} page={page}")
            n += 1
    print(f"done fixed={n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
