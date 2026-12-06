"""AOI 挂单完整性：检测 → 纠偏（打印权威 / 机台工单 / 程序名面别）。"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from aoi_match_service import (
    extract_model_code,
    extract_model_from_program,
    is_auto_device_sn,
    is_placeholder_prod_no,
    is_plausible_model_code,
    models_compatible,
    prefer_line_purchase,
    resolve_purchase_no,
    same_po_family,
)
from aoi_sync import side_from_program_name
from models import AoiBoardResult

logger = logging.getLogger(__name__)


class _PrintRangeIndex:
    """一次加载绑定区间，供巡检批量匹配（避免每条码扫 2 万行）。"""

    def __init__(self, db: Session) -> None:
        from models import BarcodeBindRange

        self.rows = (
            db.query(BarcodeBindRange)
            .filter(BarcodeBindRange.barcode_prefix != "")
            .order_by(BarcodeBindRange.id.desc())
            .limit(20000)
            .all()
        )
        self._cache: dict[str, dict[str, Any]] = {}

    def lookup(self, barcode: str) -> dict[str, Any]:
        from barcode_print_service import extract_seq_from_barcode, normalize_barcode

        key = normalize_barcode(barcode)
        if not key:
            return {"ok": False}
        if key in self._cache:
            return self._cache[key]
        hits = []
        for r in self.rows:
            seq = extract_seq_from_barcode(
                key, r.barcode_prefix, int(r.seq_width or 0), r.seq_suffix or ""
            )
            if seq is None:
                continue
            if int(r.seq_from) <= seq <= int(r.seq_to):
                hits.append(r)
        if not hits:
            self._cache[key] = {"ok": False}
            return self._cache[key]
        hits.sort(key=lambda x: (len(x.barcode_prefix or ""), x.id), reverse=True)
        br = hits[0]
        self._cache[key] = {
            "ok": True,
            "purchase_no": (br.purchase_no or "").strip(),
            "order_no": (br.order_no or "").strip(),
            "model_code": (br.model_code or "").strip(),
            "pcba_code": (br.pcba_code or "").strip(),
        }
        return self._cache[key]


def _print_purchase(hit: dict[str, Any]) -> str:
    if not hit.get("ok"):
        return ""
    return (hit.get("purchase_no") or hit.get("order_no") or "").strip()


def _issue(
    *,
    kind: str,
    barcode: str,
    row_id: int,
    current_pn: str = "",
    expected_pn: str = "",
    current_side: str = "",
    expected_side: str = "",
    program_name: str = "",
    detail: str = "",
) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": row_id,
        "barcode": barcode,
        "current_purchase_no": current_pn,
        "expected_purchase_no": expected_pn,
        "current_side": current_side,
        "expected_side": expected_side,
        "program_name": program_name,
        "detail": detail,
    }


def audit_aoi_order_integrity(
    db: Session,
    *,
    days: Optional[int] = 30,
    limit: int = 50000,
) -> dict[str, Any]:
    """检测：打印冲突 / 有工单未挂 / 面别与程序名不符。"""
    q = db.query(AoiBoardResult)
    if days and days > 0:
        since = datetime.utcnow() - timedelta(days=int(days))
        q = q.filter(
            (AoiBoardResult.tested_at >= since) | (AoiBoardResult.synced_at >= since)
        )
    rows = q.order_by(AoiBoardResult.id.desc()).limit(max(1, int(limit))).all()

    print_index = _PrintRangeIndex(db)
    issues: list[dict[str, Any]] = []
    scanned = 0
    auto_n = 0
    print_hit_n = 0

    for row in rows:
        scanned += 1
        bc = (row.barcode or "").strip()
        if not bc:
            continue
        cur_pn = (row.purchase_no or "").strip()
        cur_side = (row.side or "").strip()
        prog = (row.program_name or "").strip()
        auto = is_auto_device_sn(bc)
        if auto:
            auto_n += 1

        print_pn = ""
        if not auto:
            hit = print_index.lookup(bc)
            print_pn = _print_purchase(hit)
            if print_pn:
                print_hit_n += 1
                if cur_pn and not same_po_family(cur_pn, print_pn):
                    issues.append(
                        _issue(
                            kind="print_conflict",
                            barcode=bc,
                            row_id=int(row.id),
                            current_pn=cur_pn,
                            expected_pn=print_pn,
                            current_side=cur_side,
                            program_name=prog,
                            detail=f"库内挂单与条码打印冲突（打印={print_pn}）",
                        )
                    )
                elif not cur_pn:
                    issues.append(
                        _issue(
                            kind="print_unbound",
                            barcode=bc,
                            row_id=int(row.id),
                            current_pn="",
                            expected_pn=print_pn,
                            current_side=cur_side,
                            program_name=prog,
                            detail="有打印登记但未挂采购单",
                        )
                    )
                else:
                    exp = prefer_line_purchase(print_pn, cur_pn)
                    if exp != cur_pn:
                        issues.append(
                            _issue(
                                kind="print_line_adjust",
                                barcode=bc,
                                row_id=int(row.id),
                                current_pn=cur_pn,
                                expected_pn=exp,
                                current_side=cur_side,
                                program_name=prog,
                                detail="同族行级采购单可对齐",
                            )
                        )

        prog_model = extract_model_from_program(prog)

        # 无打印且空 PO：有机台工单+可解析机型才提示应挂
        if not print_pn and not cur_pn:
            raw_prod = (getattr(row, "prod_no", None) or "").strip()
            if (raw_prod and not is_placeholder_prod_no(raw_prod)) or prog_model:
                issues.append(
                    _issue(
                        kind="prod_unbound",
                        barcode=bc,
                        row_id=int(row.id),
                        current_pn="",
                        expected_pn=raw_prod or prog_model,
                        current_side=cur_side,
                        program_name=prog,
                        detail="无打印有机台工单/程序机型但未挂采购单",
                    )
                )

        # 已挂单但程序机型与订单料号冲突（多行 PO：任一料号兼容即算对）
        if cur_pn and prog_model and not print_pn:
            goods_list = _order_goods_list(db, cur_pn)
            if goods_list and not any(
                models_compatible(prog_model, g) for g in goods_list
            ):
                goods_show = "/".join(goods_list[:3])
                issues.append(
                    _issue(
                        kind="model_mismatch",
                        barcode=bc,
                        row_id=int(row.id),
                        current_pn=cur_pn,
                        expected_pn=prog_model,
                        current_side=cur_side,
                        program_name=prog,
                        detail=f"程序机型{prog_model}与订单料号{goods_show}不符",
                    )
                )

        forced = side_from_program_name(prog)
        if forced and cur_side and cur_side != forced:
            issues.append(
                _issue(
                    kind="side_mismatch",
                    barcode=bc,
                    row_id=int(row.id),
                    current_pn=cur_pn,
                    current_side=cur_side,
                    expected_side=forced,
                    program_name=prog,
                    detail="程序名面别与库内不一致",
                )
            )
        elif forced and not cur_side:
            issues.append(
                _issue(
                    kind="side_missing",
                    barcode=bc,
                    row_id=int(row.id),
                    current_pn=cur_pn,
                    current_side="",
                    expected_side=forced,
                    program_name=prog,
                    detail="程序名有面别但库内为空",
                )
            )

    by_kind: dict[str, int] = {}
    for it in issues:
        by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1

    return {
        "ok": True,
        "scanned": scanned,
        "auto_count": auto_n,
        "print_hit_count": print_hit_n,
        "issue_count": len(issues),
        "by_kind": by_kind,
        "days": days,
        "limit": limit,
        "issues": issues,
    }


def _window_base(db: Session, *, days: Optional[int]):
    q = db.query(AoiBoardResult)
    if days and days > 0:
        since = datetime.utcnow() - timedelta(days=int(days))
        q = q.filter(
            (AoiBoardResult.tested_at >= since) | (AoiBoardResult.synced_at >= since)
        )
    return q


def _bulk_fix_sides(
    db: Session, *, days: Optional[int], limit: int, dry_run: bool
) -> tuple[int, list[dict[str, Any]]]:
    rows = (
        _window_base(db, days=days)
        .with_entities(
            AoiBoardResult.id,
            AoiBoardResult.barcode,
            AoiBoardResult.side,
            AoiBoardResult.program_name,
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(max(1, int(limit)))
        .all()
    )
    plans: list[tuple[int, str]] = []
    sample: list[dict[str, Any]] = []
    for r in rows:
        forced = side_from_program_name(r.program_name or "")
        if not forced:
            continue
        cur = (r.side or "").strip()
        if cur == forced:
            continue
        plans.append((int(r.id), forced))
        if len(sample) < 50:
            sample.append(
                {
                    "id": int(r.id),
                    "barcode": r.barcode,
                    "kind": "side_mismatch",
                    "before_side": cur,
                    "after_side": forced,
                }
            )
    if dry_run or not plans:
        return len(plans), sample
    fixed = 0
    by_side: dict[str, list[int]] = {}
    for rid, side in plans:
        by_side.setdefault(side, []).append(rid)
    for side, ids in by_side.items():
        for i in range(0, len(ids), 800):
            chunk = ids[i : i + 800]
            n = (
                db.query(AoiBoardResult)
                .filter(AoiBoardResult.id.in_(chunk))
                .update({AoiBoardResult.side: side}, synchronize_session=False)
            )
            db.commit()
            fixed += int(n or 0)
    return fixed, sample


def _bulk_fix_print(
    db: Session,
    *,
    days: Optional[int],
    limit: int,
    dry_run: bool,
    print_index: Optional[_PrintRangeIndex] = None,
) -> tuple[int, list[dict[str, Any]]]:
    print_index = print_index or _PrintRangeIndex(db)
    rows = (
        _window_base(db, days=days)
        .with_entities(
            AoiBoardResult.id,
            AoiBoardResult.barcode,
            AoiBoardResult.purchase_no,
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(max(1, int(limit)))
        .all()
    )
    plans: list[tuple[int, str]] = []
    sample: list[dict[str, Any]] = []
    for r in rows:
        bc = (r.barcode or "").strip()
        if not bc or is_auto_device_sn(bc):
            continue
        print_pn = _print_purchase(print_index.lookup(bc))
        if not print_pn:
            continue
        cur = (r.purchase_no or "").strip()
        if not cur:
            exp = print_pn
        elif not same_po_family(cur, print_pn):
            exp = print_pn
        else:
            exp = prefer_line_purchase(print_pn, cur)
        if exp == cur:
            continue
        plans.append((int(r.id), exp))
        if len(sample) < 50:
            sample.append(
                {
                    "id": int(r.id),
                    "barcode": bc,
                    "kind": "print_fix",
                    "before_pn": cur,
                    "after_pn": exp,
                }
            )
    if dry_run or not plans:
        return len(plans), sample
    fixed = 0
    by_pn: dict[str, list[int]] = {}
    for rid, pn in plans:
        by_pn.setdefault(pn, []).append(rid)
    for pn, ids in by_pn.items():
        for i in range(0, len(ids), 800):
            chunk = ids[i : i + 800]
            n = (
                db.query(AoiBoardResult)
                .filter(AoiBoardResult.id.in_(chunk))
                .update({AoiBoardResult.purchase_no: pn}, synchronize_session=False)
            )
            db.commit()
            fixed += int(n or 0)
    return fixed, sample


def _bulk_fill_prod_unbound(
    db: Session,
    *,
    days: Optional[int],
    limit: int,
    dry_run: bool,
    print_index: Optional[_PrintRangeIndex] = None,
) -> tuple[int, list[dict[str, Any]]]:
    """无打印空 PO：按机台 prod_no 挂单（含自动码）；顺带修程序名机型。

    正式板码若已能命中打印，留给 print_fix；此处不再二次全量加载打印区间。
    """
    rows = (
        _window_base(db, days=days)
        .with_entities(
            AoiBoardResult.id,
            AoiBoardResult.barcode,
            AoiBoardResult.prod_no,
            AoiBoardResult.model_code,
            AoiBoardResult.program_name,
        )
        .filter(
            (AoiBoardResult.purchase_no.is_(None)) | (AoiBoardResult.purchase_no == ""),
            AoiBoardResult.prod_no.isnot(None),
            AoiBoardResult.prod_no != "",
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(max(1, int(limit)))
        .all()
    )
    resolve_cache: dict[str, tuple[str, Optional[str]]] = {}
    plans: list[tuple[int, str, Optional[str]]] = []
    sample: list[dict[str, Any]] = []
    for r in rows:
        bc = (r.barcode or "").strip()
        if not bc:
            continue
        auto = is_auto_device_sn(bc)
        if not auto and print_index is not None:
            if _print_purchase(print_index.lookup(bc)):
                continue
        raw_prod = (r.prod_no or "").strip()
        if raw_prod and is_placeholder_prod_no(raw_prod):
            raw_prod = ""
        prog_mc = extract_model_from_program(r.program_name or "") or extract_model_code(
            {"programName": r.program_name or "", "program": r.program_name or ""},
            barcode=bc,
        )
        cache_key = f"{raw_prod}|{prog_mc}"
        if cache_key in resolve_cache:
            exp, mc = resolve_cache[cache_key]
        else:
            try:
                pn, _cid, mc = resolve_purchase_no(
                    db,
                    prod_no=raw_prod,
                    model_code=prog_mc or (r.model_code or "") or "",
                )
                exp = (pn or "").strip()
            except Exception:
                exp = ""
                mc = None
            resolve_cache[cache_key] = (exp, mc)
        if not exp:
            continue
        new_model = prog_mc or mc
        cur_mc = (r.model_code or "").strip()
        if new_model and (
            not cur_mc
            or is_auto_device_sn(cur_mc)
            or (prog_mc and not models_compatible(cur_mc, prog_mc))
        ):
            pass  # keep new_model
        else:
            new_model = None if cur_mc else new_model
        plans.append((int(r.id), exp, new_model if new_model != cur_mc else None))
        if len(sample) < 50:
            sample.append(
                {
                    "id": int(r.id),
                    "barcode": bc,
                    "kind": "prod_unbound",
                    "before_pn": "",
                    "after_pn": exp,
                    "after_model": new_model,
                }
            )
    if dry_run or not plans:
        return len(plans), sample

    fixed = 0
    # 同采购单批量写；有机型变更的单独写
    by_pn: dict[str, list[int]] = {}
    model_plans: list[tuple[int, str, str]] = []
    for rid, pn, new_model in plans:
        if new_model:
            model_plans.append((rid, pn, new_model))
        else:
            by_pn.setdefault(pn, []).append(rid)
    for pn, ids in by_pn.items():
        for i in range(0, len(ids), 800):
            chunk = ids[i : i + 800]
            n = (
                db.query(AoiBoardResult)
                .filter(AoiBoardResult.id.in_(chunk))
                .update({AoiBoardResult.purchase_no: pn}, synchronize_session=False)
            )
            db.commit()
            fixed += int(n or 0)
    for rid, pn, new_model in model_plans:
        n = (
            db.query(AoiBoardResult)
            .filter(AoiBoardResult.id == rid)
            .update(
                {
                    AoiBoardResult.purchase_no: pn,
                    AoiBoardResult.model_code: new_model,
                },
                synchronize_session=False,
            )
        )
        fixed += int(n or 0)
        if fixed % 200 == 0:
            db.commit()
    db.commit()
    return fixed, sample


def _bulk_fix_model_mismatch(
    db: Session, *, days: Optional[int], limit: int, dry_run: bool
) -> tuple[int, list[dict[str, Any]]]:
    """已挂单但程序机型≠订单料号：按程序机型重挂或摘挂。"""
    rows = (
        _window_base(db, days=days)
        .with_entities(
            AoiBoardResult.id,
            AoiBoardResult.barcode,
            AoiBoardResult.purchase_no,
            AoiBoardResult.prod_no,
            AoiBoardResult.model_code,
            AoiBoardResult.program_name,
        )
        .filter(
            AoiBoardResult.purchase_no.isnot(None),
            AoiBoardResult.purchase_no != "",
            AoiBoardResult.program_name.isnot(None),
            AoiBoardResult.program_name != "",
        )
        .order_by(AoiBoardResult.id.desc())
        .limit(max(1, int(limit)))
        .all()
    )
    goods_cache: dict[str, list[str]] = {}
    resolve_cache: dict[str, tuple[Optional[str], Optional[str]]] = {}
    plans: list[tuple[int, Optional[str], Optional[str]]] = []
    sample: list[dict[str, Any]] = []
    for r in rows:
        bc = (r.barcode or "").strip()
        cur_pn = (r.purchase_no or "").strip()
        if not bc or not cur_pn:
            continue
        if not is_auto_device_sn(bc):
            # 正式板码以打印/批次为准，此处只纠自动码错挂
            continue
        prog_mc = extract_model_from_program(r.program_name or "")
        if not prog_mc:
            # 日期冒充机型等：清空错误机型，保留挂单则改用订单料号
            cur_mc = (r.model_code or "").strip()
            if cur_mc and not is_plausible_model_code(cur_mc):
                if cur_pn not in goods_cache:
                    goods_cache[cur_pn] = _order_goods_list(db, cur_pn)
                goods_list = goods_cache[cur_pn]
                goods = goods_list[0] if goods_list else ""
                # 第三元允许空串：表示清空伪机型
                plans.append((int(r.id), cur_pn, goods))
                if len(sample) < 50:
                    sample.append(
                        {
                            "id": int(r.id),
                            "barcode": bc,
                            "kind": "model_mismatch",
                            "before_pn": cur_pn,
                            "after_pn": cur_pn,
                            "before_model": cur_mc,
                            "after_model": goods or None,
                            "detail": "清除日期伪机型",
                        }
                    )
            continue
        if cur_pn not in goods_cache:
            goods_cache[cur_pn] = _order_goods_list(db, cur_pn)
        goods_list = goods_cache[cur_pn]
        goods_show = "/".join(goods_list[:3]) if goods_list else ""
        if goods_list and any(models_compatible(prog_mc, g) for g in goods_list):
            # 机型展示纠正为程序料号
            if (r.model_code or "").strip() != prog_mc:
                plans.append((int(r.id), cur_pn, prog_mc))
            continue
        # 冲突：按程序机型重挂
        cache_key = f"{(r.prod_no or '').strip()}|{prog_mc}"
        if cache_key in resolve_cache:
            new_pn, _mc = resolve_cache[cache_key]
        else:
            try:
                pn, _cid, mc = resolve_purchase_no(
                    db,
                    prod_no=(r.prod_no or "").strip(),
                    model_code=prog_mc,
                )
                new_pn = (pn or "").strip() or None
            except Exception:
                new_pn = None
                mc = None
            resolve_cache[cache_key] = (new_pn, mc)
        # 新单仍冲突或找不到 → 摘挂
        if new_pn:
            if new_pn not in goods_cache:
                goods_cache[new_pn] = _order_goods_list(db, new_pn)
            ng_list = goods_cache[new_pn]
            if ng_list and not any(models_compatible(prog_mc, g) for g in ng_list):
                new_pn = None
        if new_pn == cur_pn and (r.model_code or "").strip() == prog_mc:
            continue
        plans.append((int(r.id), new_pn, prog_mc))
        if len(sample) < 50:
            sample.append(
                {
                    "id": int(r.id),
                    "barcode": bc,
                    "kind": "model_mismatch",
                    "before_pn": cur_pn,
                    "after_pn": new_pn,
                    "after_model": prog_mc,
                    "detail": f"订单料号{goods_show}≠程序{prog_mc}",
                }
            )
    if dry_run or not plans:
        return len(plans), sample

    fixed = 0
    for rid, new_pn, new_model in plans:
        vals: dict[Any, Any] = {AoiBoardResult.purchase_no: new_pn}
        # new_model 为 None 表示不改机型；空串表示清空伪机型
        if new_model is not None:
            vals[AoiBoardResult.model_code] = (new_model or "").strip() or None
        n = (
            db.query(AoiBoardResult)
            .filter(AoiBoardResult.id == rid)
            .update(vals, synchronize_session=False)
        )
        fixed += int(n or 0)
        if fixed % 200 == 0:
            db.commit()
    db.commit()
    return fixed, sample


def fix_aoi_order_integrity(
    db: Session,
    *,
    days: Optional[int] = 30,
    limit: int = 50000,
    dry_run: bool = True,
    kinds: Optional[set[str]] = None,
) -> dict[str, Any]:
    """纠偏：打印重绑 / 机型冲突重挂 / 机台工单回填 / 程序名面别。dry_run 只计数。"""
    allow = kinds or {
        "print_conflict",
        "print_unbound",
        "print_line_adjust",
        "prod_unbound",
        "model_mismatch",
        "side_mismatch",
        "side_missing",
    }
    changes: list[dict[str, Any]] = []
    side_n = print_n = prod_n = model_n = 0
    print_index: Optional[_PrintRangeIndex] = None

    def _safe_rollback() -> None:
        try:
            db.rollback()
        except Exception:
            pass

    if "side_mismatch" in allow or "side_missing" in allow:
        side_n, sample = _bulk_fix_sides(db, days=days, limit=limit, dry_run=dry_run)
        changes.extend(sample)
        _safe_rollback()
    need_print = any(
        k in allow for k in ("print_conflict", "print_unbound", "print_line_adjust")
    )
    if need_print or "prod_unbound" in allow:
        # 打印区间只加载一次，避免长任务二次拉全表把连接打挂
        try:
            print_index = _PrintRangeIndex(db)
        except Exception as e:
            logger.warning("print index load failed: %s", e)
            _safe_rollback()
            print_index = None
    if need_print:
        if print_index is None:
            print_n, sample = 0, []
        else:
            print_n, sample = _bulk_fix_print(
                db,
                days=days,
                limit=limit,
                dry_run=dry_run,
                print_index=print_index,
            )
        changes.extend(sample)
        _safe_rollback()
    if "model_mismatch" in allow:
        model_n, sample = _bulk_fix_model_mismatch(
            db, days=days, limit=limit, dry_run=dry_run
        )
        changes.extend(sample)
        _safe_rollback()
    if "prod_unbound" in allow:
        prod_n, sample = _bulk_fill_prod_unbound(
            db,
            days=days,
            limit=limit,
            dry_run=dry_run,
            print_index=print_index,
        )
        changes.extend(sample)

    planned = side_n + print_n + prod_n + model_n
    return {
        "ok": True,
        "dry_run": dry_run,
        "auto_cleared": 0,
        "side_fixed": side_n if not dry_run else 0,
        "print_fixed": print_n if not dry_run else 0,
        "prod_fixed": prod_n if not dry_run else 0,
        "model_fixed": model_n if not dry_run else 0,
        "planned_auto": 0,
        "planned_side": side_n,
        "planned_print": print_n,
        "planned_prod": prod_n,
        "planned_model": model_n,
        "planned_rows": planned,
        "fixed_rows": 0 if dry_run else planned,
        "by_kind": {
            "side_mismatch": side_n,
            "print_fix": print_n,
            "prod_unbound": prod_n,
            "model_mismatch": model_n,
        },
        "changes": changes[:500],
        "changes_truncated": max(0, len(changes) - 500),
        "days": days,
        "limit": limit,
    }


def _order_goods_list(db: Session, purchase_no: str) -> list[str]:
    """同一采购单可能多行料号，全部取出做兼容判断。"""
    pn = (purchase_no or "").strip()
    if not pn:
        return []
    try:
        from models import SrmOrder

        rows = (
            db.query(SrmOrder.product_goods_no)
            .filter(SrmOrder.purchase_no == pn)
            .order_by(SrmOrder.id.desc())
            .all()
        )
        out: list[str] = []
        seen: set[str] = set()
        for r in rows:
            g = ((r[0] if r else "") or "").strip()
            if g and g not in seen:
                seen.add(g)
                out.append(g)
        return out
    except Exception:
        return []


def _order_goods_no(db: Session, purchase_no: str) -> str:
    goods = _order_goods_list(db, purchase_no)
    return goods[0] if goods else ""


def resolve_collect_purchase_no(
    db: Session,
    *,
    barcode: str,
    batch_pn: str = "",
    device_pn: str = "",
    raw_pn: str = "",
    model_code: str = "",
    program_name: str = "",
) -> Optional[str]:
    """采集入库挂单：统一走 resolve_smt_purchase。"""
    from aoi_match_service import resolve_smt_purchase

    bc = (barcode or "").strip()
    if not bc and not (device_pn or raw_pn or model_code or batch_pn):
        return None
    hit = resolve_smt_purchase(
        db,
        barcode=bc,
        model_code=model_code or "",
        program_name=program_name or "",
        device_pn=device_pn or "",
        raw_pn=raw_pn or "",
        batch_pn=batch_pn or "",
    )
    return (hit.purchase_no or "").strip() or None
