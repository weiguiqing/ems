#!/usr/bin/env python3
"""生成样例 ATE 报告并入库，验证解析+挂单。"""
from __future__ import annotations

import sys
from datetime import datetime
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook

from ate_sync import ingest_ate_upload, parse_ate_excel, rematch_ate_to_orders
from database import SessionLocal
from migrate import migrate
from models import SrmOrder


def _make_sample() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "测试报告"
    ws["A1"] = "测试报告"
    ws["A2"] = "工单号"
    ws["B2"] = "SHX104841"
    ws["C2"] = "治具号"
    ws["D2"] = "ZJ0001"
    ws["A3"] = "序列号"
    ws["B3"] = "000040003301208"
    ws["C3"] = "测试结果"
    ws["D3"] = "PASS"
    ws["A4"] = "料号"
    ws["B4"] = "B14012671"
    ws["C4"] = "测试程序"
    ws["D4"] = "MPK183224F60"
    ws["A5"] = "开始时间"
    ws["B5"] = datetime(2026, 9, 14, 15, 3, 52)
    ws["C5"] = "测试人员"
    ws["D5"] = "SuperAdmin"
    ws["A6"] = "结束时间"
    ws["B6"] = datetime(2026, 9, 14, 15, 7, 44)
    ws["C6"] = "测试耗时"
    ws["D6"] = "00:03:52"
    headers = ["序号", "内容", "下限值", "测量值", "上限值", "结果"]
    for i, h in enumerate(headers, 1):
        ws.cell(8, i, h)
    rows = [
        (1, "程序变量设置", "", "", "", "PASS"),
        (2, "SN部分对比", "Passed", "Passed", "Passed", "PASS"),
        (3, "设置通讯地址4", "4", "4", "4", "PASS"),
    ]
    for i, row in enumerate(rows):
        for c, v in enumerate(row, 1):
            ws.cell(9 + i, c, v)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def main() -> int:
    migrate()
    raw = _make_sample()
    parsed = parse_ate_excel(raw, source_name="SN_000040003301208_PN_demo.xlsx")
    assert parsed["barcode"] == "000040003301208", parsed
    assert parsed["result"] == "PASS", parsed
    assert len(parsed["items"]) >= 3, parsed
    print("parse OK", parsed["barcode"], parsed["result"], "items=", len(parsed["items"]))

    db = SessionLocal()
    try:
        # 确保进度行有 SHX104841 可挂
        so = db.query(SrmOrder).filter(SrmOrder.purchase_no == "SHX104841").first()
        if not so:
            db.add(
                SrmOrder(
                    line_key="demo|ate|SHX104841",
                    purchase_no="SHX104841",
                    product_goods_no="B14012671",
                    customer_id="ems_main",
                    data_source="EMS主链",
                    batch_pur_qty=40,
                    is_completed=False,
                )
            )
            db.commit()
        r = ingest_ate_upload(db, raw, filename="SN_000040003301208_PN_demo.xlsx", user="demo")
        rematch_ate_to_orders(db)
        db.commit()
        print("ingest OK", r)
        return 0
    except Exception as e:
        db.rollback()
        print("FAIL", e)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
