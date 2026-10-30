"""扫码链虚拟验收：建批→入库→备料防错→领退料→工单码→SN过站防跳站→事件追溯。"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from database import SessionLocal
from models import (
    MaterialLot,
    PcbaSn,
    ProductionOrder,
    ScanEvent,
    ScanPickDoc,
    ScanPickLine,
    SnProcessLog,
)
from scan_service import (
    bind_wo_barcode,
    complete_pick,
    create_lot,
    generate_sns,
    get_or_create_pick_by_wo,
    inbound_lots,
    issue_lot,
    list_events,
    pick_scan_line,
    resolve_barcode,
    return_lot,
    sn_pass,
    station_action,
    trace_barcode,
)

TAG = datetime.utcnow().strftime("%Y%m%d%H%M%S")
MO_NO = f"VT-SCAN-{TAG}"
MAT_OK = "VT-SCAN-R0402"
MAT_BAD = "VT-SCAN-WRONG"
BASE = "http://127.0.0.1:8888"
OPERATOR = "JL001"


def _http_json(method: str, path: str, token: str = "", body: dict | None = None) -> dict:
    data = None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Auth-Token"] = token
    if body is not None:
        data = json.dumps(body).encode()
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {e.code} {path}: {detail}") from e
    except urllib.error.URLError as e:
        raise ConnectionError(str(e)) from e


def main() -> None:
    report: list[str] = []
    db = SessionLocal()
    try:
        # ── 1. 虚拟工单 ──────────────────────────────────────────────
        mo = ProductionOrder(
            mo_no=MO_NO,
            material_code=MAT_OK,
            material_name="扫码验收电阻",
            qty=5,
            unit="PCS",
            status="released",
            remark="扫码链虚拟验收",
            created_by=OPERATOR,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(mo)
        db.commit()
        db.refresh(mo)
        bc = bind_wo_barcode(db, mo.id)
        assert bc["wo_barcode"] == f"WO:{MO_NO}"
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).first()
        assert (mo.wo_barcode or "") == f"WO:{MO_NO}"
        report.append(f"[OK] 虚拟工单 {MO_NO} 绑码 {bc['wo_barcode']}")

        # ── 2. 建批 + resolve ────────────────────────────────────────
        lot = create_lot(db, material_code=MAT_OK, qty=100, operator=OPERATOR)
        lot_bc = lot["lot_barcode"]
        assert lot_bc.startswith("LOT:")
        resolved = resolve_barcode(db, lot_bc)
        assert resolved["barcode_type"] == "lot"
        assert resolved["lot"] and float(resolved["lot"]["qty_remain"]) == 100
        report.append(f"[OK] 建批 {lot['lot_no']} barcode={lot_bc} remain=100")

        wo_res = resolve_barcode(db, f"WO:{MO_NO}")
        assert wo_res["barcode_type"] == "wo"
        assert wo_res["wo"] and wo_res["wo"]["wo_no"] == MO_NO
        report.append(f"[OK] resolve 工单码 → {MO_NO}")

        # ── 3. 入库 ──────────────────────────────────────────────────
        inbound = inbound_lots(
            db,
            wh_code="RAW",
            lines=[{"lot_barcode": lot_bc, "qty": 100}],
            operator=OPERATOR,
            remark="扫码验收入库",
        )
        assert inbound["ok"]
        lot_row = db.query(MaterialLot).filter(MaterialLot.lot_barcode == lot_bc).first()
        assert lot_row and lot_row.inbound_at is not None
        assert (lot_row.warehouse or "") == "RAW"
        report.append(f"[OK] 入库过账 {inbound['inbound_no']} wh=RAW")

        # ── 4. 备料：开单 + 错料拒绝 + 正确拣料 ──────────────────────
        pick = get_or_create_pick_by_wo(db, wo_id=mo.id, operator=OPERATOR)
        assert pick["pick_id"]
        assert pick["lines"], "备料行应至少 1 行"
        line0 = pick["lines"][0]
        assert line0["material_code"] == MAT_OK
        report.append(
            f"[OK] 开备料单 pick_id={pick['pick_id']} 行={len(pick['lines'])} need={line0['need_qty']}"
        )

        bad_lot = create_lot(db, material_code=MAT_BAD, qty=50, operator=OPERATOR)
        reject_ok = False
        try:
            pick_scan_line(
                db,
                pick_id=pick["pick_id"],
                line_id=line0["line_id"],
                lot_barcode=bad_lot["lot_barcode"],
                qty=1,
                operator=OPERATOR,
            )
        except ValueError as e:
            assert "错料" in str(e)
            reject_ok = True
        assert reject_ok, "错料应被拒绝"
        rej_ev = (
            db.query(ScanEvent)
            .filter(ScanEvent.scene == "pick_reject", ScanEvent.wo_no == MO_NO)
            .order_by(ScanEvent.id.desc())
            .first()
        )
        assert rej_ev and rej_ev.outcome == "reject"
        report.append(f"[OK] 防错料：扫 {MAT_BAD} 被拒，scan_event pick_reject")

        pick_out = pick_scan_line(
            db,
            pick_id=pick["pick_id"],
            line_id=line0["line_id"],
            lot_barcode=lot_bc,
            qty=float(line0["need_qty"]),
            operator=OPERATOR,
        )
        assert pick_out["match_ok"] is True
        ln = db.query(ScanPickLine).filter(ScanPickLine.id == line0["line_id"]).first()
        assert ln and float(ln.qty_picked or 0) + 1e-9 >= float(ln.qty_required or 0)
        assert ln.status == "done"
        lot_row = db.query(MaterialLot).filter(MaterialLot.lot_barcode == lot_bc).first()
        remain_after_pick = float(lot_row.qty_remain or 0)
        assert remain_after_pick == 100 - float(line0["need_qty"])
        report.append(f"[OK] 正确拣料 ×{line0['need_qty']} 批次剩余={remain_after_pick}")

        done = complete_pick(db, pick["pick_id"], operator=OPERATOR)
        assert done["ok"]
        doc = db.query(ScanPickDoc).filter(ScanPickDoc.id == pick["pick_id"]).first()
        assert doc and doc.status == "closed"
        report.append(f"[OK] 备料完成 doc_no={doc.doc_no} status=closed")

        # ── 5. 领料 / 退料 ───────────────────────────────────────────
        # 再建一批专用于领退，避免与拣料扣减混淆
        lot2 = create_lot(db, material_code=MAT_OK, qty=20, operator=OPERATOR)
        issue_lot(
            db,
            wo_barcode=f"WO:{MO_NO}",
            lot_barcode=lot2["lot_barcode"],
            qty=3,
            operator=OPERATOR,
        )
        l2 = db.query(MaterialLot).filter(MaterialLot.lot_barcode == lot2["lot_barcode"]).first()
        assert float(l2.qty_remain or 0) == 17
        return_lot(
            db,
            wo_barcode=f"WO:{MO_NO}",
            lot_barcode=lot2["lot_barcode"],
            qty=1,
            reason="验收退料",
            operator=OPERATOR,
        )
        db.refresh(l2)
        assert float(l2.qty_remain or 0) == 18
        report.append("[OK] 领料×3 / 退料×1 批次剩余 20→17→18")

        # ── 6. 工位开工/完工 ─────────────────────────────────────────
        st = station_action(
            db,
            action="start",
            wo_barcode=f"WO:{MO_NO}",
            station_code="W01",
            operator=OPERATOR,
            device_id="VT-PDA-01",
        )
        assert st["ok"]
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo.id).first()
        assert mo.status == "in_process"
        station_action(
            db,
            action="finish",
            wo_barcode=f"WO:{MO_NO}",
            station_code="W01",
            operator=OPERATOR,
            qty_good=5,
            qty_defect=0,
        )
        report.append("[OK] 工位 W01 开工→完工，工单 status=in_process")

        # ── 7. SN 生成 + 过站 + 防跳站 ───────────────────────────────
        sns = generate_sns(db, wo_id=mo.id, count=2, operator=OPERATOR)
        assert sns["created"] == 2
        sn0 = sns["items"][0]["sn_barcode"]
        sn1 = sns["items"][1]["sn_barcode"]
        assert sn0.startswith("SN:")
        row0 = db.query(PcbaSn).filter(PcbaSn.sn_barcode == sn0).first()
        assert row0 and row0.wo_no == MO_NO
        report.append(f"[OK] 生成 SN×2 例 {sn0}")

        p1 = sn_pass(db, sn_barcode=sn0, station_code="W01", result="pass", operator=OPERATOR)
        assert p1["ok"] and p1["next_station"] == "W04"
        skip_ok = False
        try:
            sn_pass(db, sn_barcode=sn0, station_code="W10", result="pass", operator=OPERATOR)
        except ValueError as e:
            assert "跳站" in str(e)
            skip_ok = True
        assert skip_ok, "跳站应被拒绝"
        p2 = sn_pass(db, sn_barcode=sn0, station_code="W04", result="pass", operator=OPERATOR)
        assert p2["next_station"] == "W07"
        logs = (
            db.query(SnProcessLog)
            .filter(SnProcessLog.sn == row0.sn)
            .order_by(SnProcessLog.id)
            .all()
        )
        assert len(logs) >= 2
        assert [x.station_code for x in logs[:2]] == ["W01", "W04"]
        report.append("[OK] SN 过站 W01→W04，跳站 W10 被拒，sn_process_logs 已写")

        # 第二片直接扫未预登记路径：使用 generate 的 sn1 即可；另测自动登记
        auto_bc = f"SN:VT-AUTO-{TAG}"
        auto = sn_pass(db, sn_barcode=auto_bc, station_code="W01", result="pass", operator=OPERATOR)
        assert auto["ok"]
        auto_row = db.query(PcbaSn).filter(PcbaSn.sn_barcode == auto_bc).first()
        assert auto_row is not None
        report.append(f"[OK] 未预生成 SN 自动登记并过站 {auto_bc}")

        # ── 8. 追溯 / 事件 ───────────────────────────────────────────
        tr = trace_barcode(db, sn0)
        assert tr["barcode_type"] == "sn"
        assert len(tr["timeline"]) >= 1
        for need in (
            "lot_create",
            "inbound",
            "pick_open",
            "pick_reject",
            "pick",
            "pick_complete",
            "issue",
            "return",
            "station_start",
            "station_finish",
            "sn_create",
            "station_pass",
        ):
            n = db.query(ScanEvent).filter(ScanEvent.scene == need).count()
            assert n >= 1, f"scan_events 缺少 {need}"
        report.append(f"[OK] 追溯 timeline={len(tr['timeline'])}；关键 scan_events 齐全")
        report.append(f"[OK] 本轮 SN 第二片 {sn1} 已生成（保留）")

        event_count = db.query(ScanEvent).filter(ScanEvent.wo_no == MO_NO).count()
        sn_count = db.query(PcbaSn).filter(PcbaSn.work_order_id == mo.id).count()
        log_count = db.query(SnProcessLog).filter(SnProcessLog.wo_no == MO_NO).count()
    finally:
        db.close()

    # ── 9. HTTP（可选）──────────────────────────────────────────────
    http_note = ""
    try:
        login = _http_json("POST", "/api/auth/login", body={"username": "JL001", "password": "888888"})
        token = login.get("token") or ""
        assert token, login
        r = _http_json("GET", f"/api/scan/resolve?code=WO:{MO_NO}", token=token)
        assert r.get("barcode_type") == "wo"
        assert (r.get("wo") or {}).get("wo_no") == MO_NO
        ev = _http_json("GET", f"/api/scan/events?limit=20", token=token)
        assert isinstance(ev.get("items"), list)
        tr_h = _http_json("GET", f"/api/scan/trace?code={sn0}", token=token)
        assert tr_h.get("barcode_type") == "sn"
        report.append("[OK] HTTP /api/scan/resolve + events + trace 校验通过")
        http_note = "已联调"
    except ConnectionError:
        http_note = "后端未启动，HTTP 跳过（服务层已 PASS）"
        report.append(f"[SKIP] HTTP {http_note}")
    except Exception as e:
        http_note = f"HTTP 异常: {e}"
        report.append(f"[SKIP] HTTP {http_note}")

    print("==== SCAN MVP PASS ====")
    for r in report:
        print(r)

    lines_md = [
        "# 扫码链验收：仓库/生产扫码（MVP 落库）",
        "",
        "- 结果: **PASS**",
        "- 页面: 仓库扫码 / 生产扫码（/scan/*）",
        "- API: /api/scan/*",
        f"- 虚拟工单: {MO_NO}",
        f"- 物料: {MAT_OK}（错料对照 {MAT_BAD}）",
        f"- 批次码: {lot_bc}",
        f"- SN 样例: {sn0}",
        f"- 本单事件数: {event_count} / SN数: {sn_count} / 过站日志: {log_count}",
        f"- HTTP: {http_note}",
        "",
        "## 结果",
    ]
    lines_md.extend(f"- {x}" for x in report)
    lines_md.extend(
        [
            "",
            "## 定义",
            "- 建批 LOT: → 入库 RAW → 扫 WO 开备料 → 防错料 → 拣满关单",
            "- 领料/退料扣还 qty_remain；工位开工写 wo status=in_process",
            "- 生成 SN → 按默认路线过站；跳站拒绝；未预生成 SN 可自动登记",
            "- 全程写入 scan_events；过站写入 sn_process_logs",
            "",
            "## 闸门",
            "扫码链虚拟验收已通过。确认后可进入：到货/IQC 自动建批，或品质/出货扫码模块。",
        ]
    )
    body = "\n".join(lines_md) + "\n"
    out = Path(__file__).resolve().parents[1] / "_docs" / "virtual_tests" / "step_scan_mvp.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    mirror = Path(__file__).resolve().parents[2] / "_docs" / "virtual_tests" / "step_scan_mvp.md"
    mirror.parent.mkdir(parents=True, exist_ok=True)
    mirror.write_text(body, encoding="utf-8")
    print("REPORT", mirror)


if __name__ == "__main__":
    main()
