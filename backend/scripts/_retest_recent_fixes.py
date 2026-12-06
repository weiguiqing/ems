"""复测：订单行备注 / 财务权限按页面放行 / 条码区间重复拦截。"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from models import (  # noqa: E402
    BarcodeBindRange,
    BarcodePrintRecord,
    ErpSalesOrderLine,
    OrgRole,
    User,
)
from module_perm_service import effective_actions, effective_pages, org_role_matrix  # noqa: E402
from routers.finance import FIN_PAGES, _fin_has  # noqa: E402
from system_auth import AuthPrincipal  # noqa: E402
from barcode_print_service import (  # noqa: E402
    delete_print_record,
    find_overlapping_bind_ranges,
    format_overlap_conflict,
    split_barcode_range,
    upsert_manual_record,
)
from sales_service import get_sales_order, sales_line_to_dict, sales_order_to_dict  # noqa: E402


def ok(name: str, detail: str = "") -> None:
    print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))


def fail(name: str, detail: str = "") -> None:
    print(f"[FAIL] {name}" + (f" — {detail}" if detail else ""))


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def test_line_remark(db) -> bool:
    section("1) 订单行备注字段读写")
    passed = True
    # 模型 / to_dict
    ln = (
        db.query(ErpSalesOrderLine)
        .order_by(ErpSalesOrderLine.id.desc())
        .first()
    )
    if not ln:
        fail("找得到订单行", "库中无 ErpSalesOrderLine")
        return False
    ok("存在订单行样本", f"line_id={ln.id} so_id={ln.so_id}")

    d = sales_line_to_dict(ln)
    if "remark" not in d:
        fail("sales_line_to_dict 含 remark")
        passed = False
    else:
        ok("sales_line_to_dict 含 remark", repr(d.get("remark") or ""))

    # 临时写入再读回（再还原）
    old = ln.remark or ""
    marker = "__retest_line_remark__"
    try:
        ln.remark = marker
        db.flush()
        db.refresh(ln)
        if (ln.remark or "") != marker:
            fail("行备注可写入 DB", f"got={ln.remark!r}")
            passed = False
        else:
            ok("行备注可写入 DB")
        so, lines = get_sales_order(db, ln.so_id)
        payload = sales_order_to_dict(so, lines, db=db)
        hit = next((x for x in (payload.get("lines") or []) if x.get("id") == ln.id), None)
        if not hit or hit.get("remark") != marker:
            fail("订单详情 API 结构带回行备注", f"hit={hit}")
            passed = False
        else:
            ok("订单详情带回行备注", f"so={so.so_no}")
    except Exception as e:
        fail("行备注读写异常", str(e))
        traceback.print_exc()
        passed = False
        db.rollback()
    finally:
        try:
            ln.remark = old
            db.commit()
        except Exception:
            db.rollback()

    # 前端构建产物
    vue_assets = ROOT / "static" / "vue" / "assets"
    js_files = list(vue_assets.glob("SalesOrderView-*.js"))
    if not js_files:
        fail("前端 SalesOrderView 构建产物存在")
        passed = False
    else:
        latest = max(js_files, key=lambda p: p.stat().st_mtime)
        text = latest.read_text(encoding="utf-8", errors="ignore")
        if "行备注" in text:
            ok("构建产物含订单行备注列", latest.name)
        else:
            fail("构建产物含订单行备注列", latest.name)
            passed = False
    return passed


def _principal_for_user(db, user: User) -> AuthPrincipal:
    role = (user.role or "").strip() or "user"
    actions, mode = effective_actions(user, db)
    pages, _ = effective_pages(user, db)
    return AuthPrincipal(
        user_id=int(user.id),
        username=user.username or "",
        role=role,
        display_name=getattr(user, "display_name", "") or "",
        pages=list(pages or []),
        pages_mode=str(mode or "role"),
        actions=dict(actions or {}),
    )


def test_finance_perm(db) -> bool:
    section("2) 财务权限：双闸——非财务角色即使勾财务页也拒绝；包装≠财务")
    passed = True

    # 正例：finance 角色 + 财务页
    p_ok = AuthPrincipal(
        user_id=999997,
        username="retest_finance",
        role="finance",
        pages=["fin-order-confirm", "ship-so-recon"],
        actions={"fin-order-confirm": ["view", "edit"]},
    )
    if _fin_has(p_ok) or _fin_has(p_ok, "view"):
        ok("财务角色+财务页放行", "role=finance")
    else:
        fail("财务角色+财务页放行")
        passed = False

    # 负例：销售勾了财务页仍拒绝（治本：不能只靠页面权）
    p_sales = AuthPrincipal(
        user_id=999999,
        username="retest_sales",
        role="sales",
        pages=["fin-order-confirm", "sales-order-board"],
        actions={"fin-order-confirm": ["view", "edit"]},
    )
    if not (_fin_has(p_sales) or _fin_has(p_sales, "view")):
        ok("销售勾财务页仍拒绝", "dual-gate role")
    else:
        fail("销售勾财务页仍拒绝")
        passed = False

    # 负例：包装
    p_pack = AuthPrincipal(
        user_id=999996,
        username="retest_packing",
        role="packing",
        pages=["fin-order-confirm", "ship-packing-scan", "warehouse-pack-boxes"],
        actions={"fin-order-confirm": ["view"]},
    )
    if not (_fin_has(p_pack) or _fin_has(p_pack, "view")):
        ok("包装角色无法进财务", "role=packing")
    else:
        fail("包装角色无法进财务")
        passed = False

    # 负例：无财务页的销售
    p2 = AuthPrincipal(
        user_id=999998,
        username="retest_sales_nofin",
        role="sales",
        pages=["sales-order-board", "dashboard"],
        actions={},
    )
    if not (_fin_has(p2) or _fin_has(p2, "view")):
        ok("无财务页时仍拒绝", "role=sales pages=业务订单 only")
    else:
        fail("无财务页时仍拒绝")
        passed = False

    return passed


def test_barcode_dup(db) -> bool:
    section("3) 条码打印登记：重复区间禁止保存")
    passed = True
    # 找一条已有 ok 区间
    br = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "", BarcodeBindRange.seq_to >= BarcodeBindRange.seq_from)
        .order_by(BarcodeBindRange.id.desc())
        .first()
    )
    if not br:
        fail("库中存在条码挂单区间")
        return False
    ok("样本区间", f"order={br.order_no} {br.seq_start_raw}~{br.seq_end_raw} [{br.seq_from}-{br.seq_to}]")

    # SHX117193 专项（图中案例）
    split = split_barcode_range("B14140184 2611070001-J", "B14140184 2611070510-J")
    if not split:
        fail("解析图中重叠条码")
        passed = False
    else:
        hits = find_overlapping_bind_ranges(
            db,
            barcode_prefix=split["barcode_prefix"],
            seq_from=split["seq_from"],
            seq_to=split["seq_to"],
            seq_suffix=split.get("seq_suffix") or "",
        )
        if hits:
            ok("图中区间能检出重叠", format_overlap_conflict(hits))
        else:
            # 可能该单已删；退回用通用样本
            print("[INFO] SHX117193 区间当前无命中，改用通用样本复测")

    # 手工补录应被 ValueError 拦截，且不落库
    before = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.source_type == "manual").count()
    payload = {
        "machine_code": "MANUAL",
        "order_no": br.order_no or "RETEST-DUP",
        "pcba_code": br.pcba_code or "",
        "seq_start": br.seq_start_raw or f"{br.barcode_prefix}{int(br.seq_from):0{max(br.seq_width,1)}d}{br.seq_suffix or ''}",
        "seq_end": br.seq_end_raw
        or f"{br.barcode_prefix}{int(br.seq_to):0{max(br.seq_width,1)}d}{br.seq_suffix or ''}",
        "qty": 1,
        "remark": "__retest_should_block__",
    }
    blocked = False
    try:
        upsert_manual_record(db, payload)
        fail("重复区间手工保存被拦截", "意外保存成功")
        passed = False
        db.rollback()
    except ValueError as e:
        blocked = True
        ok("重复区间手工保存被拦截", str(e))
        db.rollback()
    except Exception as e:
        fail("重复区间手工保存被拦截", f"非预期异常: {e}")
        traceback.print_exc()
        passed = False
        db.rollback()

    after = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.source_type == "manual").count()
    if blocked and after == before:
        ok("拦截后未新增手工记录", f"manual_count={after}")
    elif blocked and after != before:
        fail("拦截后未新增手工记录", f"before={before} after={after}")
        passed = False

    # 不重叠应可保存（用极不可能冲突的前缀），再删除
    uniq = f"RETESTNODUP{int(__import__('time').time())}"
    start = f"{uniq}0001"
    end = f"{uniq}0010"
    rec = None
    try:
        rec = upsert_manual_record(
            db,
            {
                "machine_code": "MANUAL",
                "order_no": "RETEST-OK",
                "pcba_code": "RETEST",
                "seq_start": start,
                "seq_end": end,
                "qty": 10,
                "remark": "__retest_ok_range__",
            },
        )
        if rec and rec.id and rec.parse_status == "ok":
            ok("不重叠区间可保存", f"id={rec.id} {start}~{end}")
        else:
            fail("不重叠区间可保存", f"status={getattr(rec,'parse_status',None)} msg={getattr(rec,'parse_message',None)}")
            passed = False
    except Exception as e:
        fail("不重叠区间可保存", str(e))
        passed = False
        db.rollback()
    finally:
        if rec and getattr(rec, "id", None):
            try:
                delete_print_record(db, rec.id)
                ok("清理复测临时记录", f"id={rec.id}")
            except Exception as e:
                print(f"[INFO] 清理临时记录失败: {e}")
                db.rollback()

    return passed


def main() -> int:
    print("EMS 近期三项修复复测")
    db = SessionLocal()
    results = {}
    try:
        results["line_remark"] = test_line_remark(db)
        results["finance_perm"] = test_finance_perm(db)
        results["barcode_dup"] = test_barcode_dup(db)
    finally:
        db.close()

    section("汇总")
    all_ok = all(results.values())
    print(json.dumps(results, ensure_ascii=False, indent=2))
    print("ALL PASS" if all_ok else "HAS FAILURES")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
