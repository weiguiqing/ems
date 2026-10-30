# -*- coding: utf-8 -*-
import json
from pathlib import Path

d = json.loads(Path("_tmp_qa_report_scan/summary.json").read_text(encoding="utf-8"))
root = Path(d["root"])
targets = []
for f in d["files"]:
    if f["suffix"] != ".xls":
        continue
    if "2026年1月品质报表" not in f["rel"]:
        continue
    if f["name"].startswith(("2.", "4.")):
        targets.append(root / f["rel"])

print("targets", [str(t) for t in targets])

try:
    import win32com.client  # type: ignore
except Exception as e:
    print("no win32com", e)
    raise SystemExit(1)

excel = win32com.client.Dispatch("Excel.Application")
excel.Visible = False
excel.DisplayAlerts = False
out_lines = []
try:
    for path in targets:
        print("OPEN", path.name)
        wb = excel.Workbooks.Open(str(path))
        out_lines.append(f"# {path.name}\n")
        for i in range(1, wb.Sheets.Count + 1):
            sh = wb.Sheets(i)
            rows = sh.UsedRange.Rows.Count
            cols = sh.UsedRange.Columns.Count
            out_lines.append(f"## Sheet: {sh.Name}\n- size: {rows} x {cols}\n\n```\n")
            print("SHEET", sh.Name, rows, cols)
            for r in range(1, min(12, rows) + 1):
                row = []
                for c in range(1, min(25, cols) + 1):
                    v = sh.Cells(r, c).Value
                    if v is None:
                        row.append("")
                    else:
                        row.append(str(v).replace("\n", " ")[:80])
                while row and row[-1] == "":
                    row.pop()
                if any(row):
                    line = f"R{r}: " + " | ".join(row)
                    out_lines.append(line + "\n")
                    print(line[:200])
            out_lines.append("```\n\n")
        wb.Close(False)
finally:
    excel.Quit()

Path("_tmp_qa_report_scan/xls_jan_preview.md").write_text("".join(out_lines), encoding="utf-8")
print("WROTE xls_jan_preview.md")
