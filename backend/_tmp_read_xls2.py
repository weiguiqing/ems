# -*- coding: utf-8 -*-
import json
from pathlib import Path
import xlrd

d = json.loads(Path("_tmp_qa_report_scan/summary.json").read_text(encoding="utf-8"))
root = Path(d["root"])
out = []
for f in d["files"]:
    if f["suffix"] != ".xls" or "2026年1月品质报表" not in f["rel"]:
        continue
    if not f["name"].startswith(("2.", "4.")):
        continue
    p = root / f["rel"]
    book = xlrd.open_workbook(str(p))
    out.append(f"# {p.name}\n")
    for sn in book.sheet_names():
        sh = book.sheet_by_name(sn)
        out.append(f"## Sheet: {sn}\n- size: {sh.nrows} x {sh.ncols}\n\n```\n")
        for r in range(min(8, sh.nrows)):
            vals = []
            for c in range(min(22, sh.ncols)):
                v = sh.cell_value(r, c)
                if v == "":
                    vals.append("")
                else:
                    vals.append(str(v).replace("\n", " ")[:80])
            while vals and vals[-1] == "":
                vals.pop()
            if any(vals):
                out.append(f"R{r+1}: " + " | ".join(vals) + "\n")
        out.append("```\n\n")
Path("_tmp_qa_report_scan/xls_jan_preview.md").write_text("".join(out), encoding="utf-8")
print("ok")
