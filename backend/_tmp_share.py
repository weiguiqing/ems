# -*- coding: utf-8 -*-
from pathlib import Path
from openpyxl import load_workbook

out = Path(__file__).with_name("_tmp_share_out.txt")
path = Path(r"\\192.168.0.10\惠州景立创资材部文件\条码打印记录\景立创条码\A061 条码打印记录.xlsx")
wb = load_workbook(path, read_only=True, data_only=True)
lines = []
for name in wb.sheetnames:
    ws = wb[name]
    lines.append(f"==== {name} ====")
    n = 0
    for row in ws.iter_rows(max_row=12, values_only=True):
        vals = [("" if c is None else str(c).replace("\n", " ")) for c in row]
        while vals and vals[-1] == "":
            vals.pop()
        lines.append(" | ".join(vals))
        n += 1
wb.close()
out.write_text("\n".join(lines), encoding="utf-8")
