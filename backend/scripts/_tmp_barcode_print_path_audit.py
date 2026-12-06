"""按同步路径对账条码打印记录：共享盘 → 机台文件 → 库内登记，只汇总问题不改库。"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func

from barcode_print_service import (
    _machine_from_filename,
    extract_seq_from_barcode,
    get_barcode_print_root,
    split_barcode_range,
)
from database import SessionLocal
from models import BarcodeBindRange, BarcodePrintRecord, ProcessScanRecord

OUT = Path(__file__).resolve().parent / "_barcode_print_audit_report.json"


def main() -> None:
    report: dict = {
        "root": "",
        "folders": {},
        "problems": [],
        "summary": {},
    }
    base = get_barcode_print_root()
    report["root"] = str(base)
    print(f"同步根目录: {base}")
    print(f"可访问目录: {base.is_dir()}")

    folders = (
        ("景立创条码", "jlc_print"),
        ("客供条码", "customer_supply"),
    )

    db = SessionLocal()
    db_files = (
        db.query(
            BarcodePrintRecord.source_type,
            BarcodePrintRecord.machine_code,
            BarcodePrintRecord.source_file,
            func.count(BarcodePrintRecord.id),
        )
        .group_by(
            BarcodePrintRecord.source_type,
            BarcodePrintRecord.machine_code,
            BarcodePrintRecord.source_file,
        )
        .all()
    )

    db_index: dict[tuple[str, str, str], int] = {}
    for row in db_files:
        st, mc, sf, cnt = row[0], row[1], row[2], int(row[3])
        db_index[((st or "").strip(), (mc or "").strip().upper(), (sf or "").strip())] = cnt

    disk_files: list[dict] = []
    for folder_name, source_type in folders:
        folder = base / folder_name
        info = {"path": str(folder), "exists": folder.is_dir(), "files": []}
        if not folder.is_dir():
            report["problems"].append(
                {
                    "level": "error",
                    "kind": "folder_missing",
                    "path": str(folder),
                    "msg": f"同步子目录不存在或不可访问：{folder_name}",
                }
            )
            report["folders"][folder_name] = info
            print(f"[缺] {folder}")
            continue
        files = sorted(
            [p for p in folder.glob("*.xlsx") if not p.name.startswith("~$")],
            key=lambda p: p.name.lower(),
        )
        print(f"\n=== {folder_name} ({source_type}) 文件数={len(files)}")
        for path in files:
            machine = _machine_from_filename(path.name) or "UNKNOWN"
            key = (source_type, machine, path.name)
            db_cnt = db_index.get(key)
            # 也试 machine 空 / UNKNOWN 错配
            alt_keys = [
                (source_type, "", path.name),
                (source_type, "UNKNOWN", path.name),
                (source_type, machine, path.name),
            ]
            matched_cnt = None
            matched_key = None
            for ak in alt_keys:
                if ak in db_index:
                    matched_cnt = db_index[ak]
                    matched_key = ak
                    break
            # 文件名不完全一致时按 machine+source 汇总
            if matched_cnt is None:
                same_machine = [
                    (k, v)
                    for k, v in db_index.items()
                    if k[0] == source_type and k[1] == machine and path.name.replace(" ", "") in k[2].replace(" ", "")
                ]
                if same_machine:
                    matched_cnt = sum(v for _, v in same_machine)
                    matched_key = same_machine[0][0]

            item = {
                "file": path.name,
                "machine": machine,
                "source_type": source_type,
                "size": path.stat().st_size if path.exists() else 0,
                "mtime": path.stat().st_mtime if path.exists() else 0,
                "db_rows": matched_cnt,
                "db_key": list(matched_key) if matched_key else None,
            }
            info["files"].append(item)
            disk_files.append(item)
            if matched_cnt is None:
                report["problems"].append(
                    {
                        "level": "warn",
                        "kind": "file_not_in_db",
                        "folder": folder_name,
                        "file": path.name,
                        "machine": machine,
                        "msg": "共享盘有此 Excel，库内无对应 source_file 记录（可能从未同步成功）",
                    }
                )
                print(f"  [盘有库无] {machine} {path.name}")
            else:
                print(f"  [OK] {machine} {path.name} → 库内 {matched_cnt} 行")
        report["folders"][folder_name] = info

    # 库有盘无
    print("\n=== 库内有、当前盘路径对不上的 source_file")
    disk_names = {(f["source_type"], f["file"]) for f in disk_files}
    disk_names_loose = {f["file"].replace(" ", "").lower() for f in disk_files}
    for (st, mc, sf), cnt in sorted(db_index.items(), key=lambda x: -x[1]):
        if not sf or sf == "manual":
            continue
        if (st, sf) in disk_names:
            continue
        if sf.replace(" ", "").lower() in disk_names_loose:
            continue
        report["problems"].append(
            {
                "level": "warn",
                "kind": "db_file_not_on_disk",
                "source_type": st,
                "machine": mc,
                "file": sf,
                "db_rows": cnt,
                "msg": "库内有该文件登记，当前共享盘目录下找不到同名 xlsx",
            }
        )
        print(f"  [库有盘无] {st}/{mc}/{sf} rows={cnt}")

    # 按文件汇总库内质量问题
    print("\n=== 按机台文件汇总：解析失败 / 无订单 / 区间冲突")
    rows = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.source_file != "manual").all()
    by_file: dict[tuple[str, str, str], list] = defaultdict(list)
    for r in rows:
        by_file[
            ((r.source_type or "").strip(), (r.machine_code or "").strip().upper(), (r.source_file or "").strip())
        ].append(r)

    for key, lst in sorted(by_file.items(), key=lambda kv: -len(kv[1])):
        st, mc, sf = key
        no_range = [r for r in lst if (r.parse_status or "") == "no_range"]
        bad_range = [r for r in lst if (r.parse_status or "") == "bad_range"]
        no_po = [
            r
            for r in lst
            if not (r.purchase_no or "").strip() and not (r.order_no or "").strip()
        ]
        parent_only = []
        for r in lst:
            p = (r.purchase_no or "").strip()
            o = (r.order_no or "").strip()
            # 母单无分单：PO80-261029001 这种（无 -N 后缀）且 order 也无后缀
            if p and p.count("-") >= 2 and not p.rsplit("-", 1)[-1].isdigit() is False:
                pass
            # 更明确：以 PO80- 开头且最后一段不是纯数字分单时… 实际 PO80-261029001 最后是 001
            # 用户场景：purchase=PO80-261029001 而分单是 -2/-4
            if p and p.startswith("PO80-") and p.count("-") == 1:
                parent_only.append(r)
            elif p and p.startswith("PO80-") and "-" in p:
                # PO80-261029001 形式：三段？ PO80 / 261029001 → 一段横杠
                parts = p.split("-")
                if len(parts) == 2:
                    parent_only.append(r)

        file_problems = []
        if no_range:
            file_problems.append(f"无流水(no_range)={len(no_range)}")
        if bad_range:
            file_problems.append(f"坏区间(bad_range)={len(bad_range)}")
        if no_po:
            file_problems.append(f"无订单号={len(no_po)}")
        if parent_only:
            file_problems.append(f"仅母单号PO80={len(parent_only)}")
        if not file_problems:
            continue
        msg = f"{st}/{mc}/{sf} 共{len(lst)}行：" + "；".join(file_problems)
        report["problems"].append(
            {
                "level": "warn" if no_range or parent_only else "info",
                "kind": "file_data_quality",
                "source_type": st,
                "machine": mc,
                "file": sf,
                "rows": len(lst),
                "no_range": len(no_range),
                "bad_range": len(bad_range),
                "no_po": len(no_po),
                "parent_only_po80": len(parent_only),
                "parent_samples": [
                    {
                        "id": r.id,
                        "purchase": r.purchase_no,
                        "order": r.order_no,
                        "seq": f"{r.seq_start}-{r.seq_end}",
                    }
                    for r in parent_only[:5]
                ],
                "no_range_samples": [
                    {
                        "id": r.id,
                        "purchase": r.purchase_no,
                        "order": r.order_no,
                        "msg": r.parse_message,
                    }
                    for r in no_range[:5]
                ],
                "msg": msg,
            }
        )
        print(f"  [质量] {msg}")

    # 区间重叠：按同步文件归属汇总
    print("\n=== 挂单区间重叠（按冲突订单对汇总）")
    ranges = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "")
        .order_by(BarcodeBindRange.barcode_prefix, BarcodeBindRange.seq_from, BarcodeBindRange.id)
        .all()
    )
    # 关联 print 文件
    print_by_id = {
        r.id: r
        for r in db.query(BarcodePrintRecord).filter(BarcodePrintRecord.id.in_(
            {x.print_record_id for x in ranges if x.print_record_id}
        )).all()
    } if ranges else {}

    by_pref: dict[str, list] = defaultdict(list)
    for r in ranges:
        by_pref[(r.barcode_prefix or "").strip()].append(r)

    overlap_pairs: Counter = Counter()
    overlap_detail: dict[tuple[str, str], list] = defaultdict(list)
    for pref, lst in by_pref.items():
        for i, a in enumerate(lst):
            pa = (a.purchase_no or a.order_no or "").strip()
            for b in lst[i + 1 :]:
                if b.seq_from > a.seq_to:
                    break
                if not (a.seq_from <= b.seq_to and b.seq_from <= a.seq_to):
                    continue
                pb = (b.purchase_no or b.order_no or "").strip()
                if not pa or not pb or pa == pb:
                    continue
                pair = tuple(sorted((pa, pb)))
                overlap_pairs[pair] += 1
                if len(overlap_detail[pair]) < 5:
                    fa = print_by_id.get(a.print_record_id or 0)
                    fb = print_by_id.get(b.print_record_id or 0)
                    overlap_detail[pair].append(
                        {
                            "prefix": pref,
                            "a": f"{pa}[{a.seq_from}-{a.seq_to}] file={getattr(fa,'source_file',None)} machine={getattr(fa,'machine_code',None)}",
                            "b": f"{pb}[{b.seq_from}-{b.seq_to}] file={getattr(fb,'source_file',None)} machine={getattr(fb,'machine_code',None)}",
                        }
                    )

    for pair, n in overlap_pairs.most_common(40):
        report["problems"].append(
            {
                "level": "error",
                "kind": "range_overlap_multi_order",
                "orders": list(pair),
                "overlap_count": n,
                "samples": overlap_detail[pair],
                "msg": f"区间重叠且订单不同：{pair[0]} ↔ {pair[1]}（{n}处）",
            }
        )
        print(f"  [重叠] {pair[0]} ↔ {pair[1]} ×{n}")
        for s in overlap_detail[pair][:2]:
            print(f"         {s['a']}")
            print(f"         {s['b']}")

    # 打印 vs 过站最早（仅列出冲突对 + 涉及文件）
    print("\n=== 打印认单 ≠ 过站最早挂单（带文件）")
    # 简化：用 ranges 内存匹配
    def resolve(code: str) -> tuple[str, BarcodeBindRange | None]:
        hits = []
        for r in ranges:
            prefix = (r.barcode_prefix or "").strip()
            if not prefix or not code.startswith(prefix):
                continue
            seq = extract_seq_from_barcode(code, prefix, int(r.seq_width or 0), r.seq_suffix or "")
            if seq is None:
                continue
            if int(r.seq_from) <= seq <= int(r.seq_to):
                hits.append(r)
        if not hits:
            return "", None
        hits.sort(key=lambda x: (len(x.barcode_prefix or ""), x.id), reverse=True)
        br = hits[0]
        return (br.purchase_no or br.order_no or "").strip(), br

    from sqlalchemy import func as sqfunc

    sub = (
        db.query(ProcessScanRecord.barcode, sqfunc.min(ProcessScanRecord.id).label("mid"))
        .filter(
            ProcessScanRecord.barcode.isnot(None),
            ProcessScanRecord.barcode != "",
            ProcessScanRecord.purchase_no.isnot(None),
            ProcessScanRecord.purchase_no != "",
        )
        .group_by(ProcessScanRecord.barcode)
        .subquery()
    )
    priors = db.query(ProcessScanRecord).join(sub, ProcessScanRecord.id == sub.c.mid).all()
    conflict: Counter = Counter()
    conflict_files: dict[tuple[str, str], Counter] = defaultdict(Counter)
    conflict_samples: dict[tuple[str, str], list] = defaultdict(list)
    for r in priors:
        code = (r.barcode or "").strip()
        prior_pn = (r.purchase_no or "").strip()
        print_pn, br = resolve(code)
        if not print_pn or print_pn == prior_pn:
            continue
        pair = (print_pn, prior_pn)
        conflict[pair] += 1
        fa = print_by_id.get(br.print_record_id or 0) if br else None
        fkey = f"{getattr(fa,'machine_code',None)}/{getattr(fa,'source_file',None)}"
        conflict_files[pair][fkey] += 1
        if len(conflict_samples[pair]) < 5:
            conflict_samples[pair].append(code)

    for pair, n in conflict.most_common(30):
        files = conflict_files[pair].most_common(5)
        report["problems"].append(
            {
                "level": "error",
                "kind": "print_vs_scan_mismatch",
                "print_order": pair[0],
                "scan_order": pair[1],
                "board_count": n,
                "from_files": [{"file": f, "n": c} for f, c in files],
                "samples": conflict_samples[pair],
                "msg": f"打印={pair[0]} 过站最早={pair[1]} 板数={n}",
            }
        )
        print(f"  [串单] 打印={pair[0]} 过站={pair[1]} 板={n} 来源文件={files}")

    # manual 行
    manuals = db.query(BarcodePrintRecord).filter(BarcodePrintRecord.source_type == "manual").count()
    report["summary"] = {
        "root": str(base),
        "root_ok": base.is_dir(),
        "disk_files": len(disk_files),
        "db_file_groups": len(db_index),
        "problem_count": len(report["problems"]),
        "manual_rows": manuals,
        "by_kind": dict(Counter(p["kind"] for p in report["problems"])),
    }
    print("\n=== 汇总")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n完整报告已写: {OUT}")
    db.close()


# Counter import
from collections import Counter  # noqa: E402


if __name__ == "__main__":
    main()
