# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from pathlib import Path

FILES = [
    Path(r"e:\惠州市景立创电子科技有限公司\EMS\frontend\src\views\planning\PreProductionPlanView.vue"),
    Path(r"e:\惠州市景立创电子科技有限公司\EMS\frontend\src\views\planning\PmcClearanceView.vue"),
    Path(r"e:\惠州市景立创电子科技有限公司\EMS\frontend\src\views\engineering\OrderConfirmView.vue"),
    Path(r"e:\惠州市景立创电子科技有限公司\EMS\frontend\src\views\engineering\PlacementCatalogView.vue"),
    Path(r"e:\惠州市景立创电子科技有限公司\EMS\frontend\src\views\engineering\GerberCatalogView.vue"),
]

PAT = re.compile(
    r"import\s*\{\s*\nconst \{ canOps \} = usePagePerms\('([^']+)'\)\s*\n\s*",
    re.M,
)


def fix(text: str) -> str:
    m = PAT.search(text)
    if not m:
        return text
    page = m.group(1)
    text = PAT.sub("import {\n  ", text, count=1)
    decl = f"const {{ canOps }} = usePagePerms('{page}')\n"
    if f"usePagePerms('{page}')" in text:
        return text
    # insert right after usePagePerms import line
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    inserted = False
    for line in lines:
        out.append(line)
        if (not inserted) and "composables/usePagePerms" in line:
            out.append(decl)
            inserted = True
    if not inserted:
        # after <script setup>
        out2: list[str] = []
        for line in out:
            out2.append(line)
            if (not inserted) and line.startswith("<script"):
                continue
            if (not inserted) and "composables/usePagePerms" not in "".join(out2):
                pass
        # fallback: before first type/const/function after imports
        out = []
        inserted = False
        past_imports = False
        for line in lines:
            if line.startswith("import ") or line.strip().startswith("import{"):
                past_imports = False
            if past_imports is False and (
                line.startswith("import ")
                or line.strip() == ""
                or line.strip().startswith("//")
                or line.strip().startswith("}")
                or "from '" in line
                or 'from "' in line
                or line.strip().endswith(",")
                or line.strip().startswith("type ")
                or line.strip().startswith("'")
                or line.strip().startswith('"')
                or line.strip().startswith("*")
                or re.match(r"^\s+\w+", line)
            ):
                out.append(line)
                continue
            if not inserted:
                out.append(decl)
                inserted = True
            out.append(line)
        if not inserted:
            out.append(decl)
        return "".join(out)
    return "".join(out)


def main() -> None:
    for p in FILES:
        raw = p.read_text(encoding="utf-8")
        new = fix(raw)
        if new == raw:
            print("NOCHANGE", p.name)
        else:
            p.write_text(new, encoding="utf-8", newline="\n")
            print("FIXED", p.name)


if __name__ == "__main__":
    main()
