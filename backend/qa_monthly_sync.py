"""文控中心 2026 年月品质报表 — 准实时同步（扫目录 + mtime 增量解析）。"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from config import load_config
from models import (
    QaEventRecord,
    QaLotInspectRecord,
    QaMonthlySyncFile,
    QaMonthlySyncRun,
    QaRepairRecord,
)

logger = logging.getLogger(__name__)

STATUS_PATH = Path(__file__).resolve().parent / "data" / "qa_monthly_sync_last.json"

REPORT_TYPE_HINTS = {
    1: ("SMT", "AOI"),
    2: ("插件",),
    3: ("执锡", "DIP QC"),
    4: ("IPQC检验", "IPQC"),
    5: ("制程异常",),
    6: ("外协", "A096"),
    7: ("QA抽检", "DIP  QA", "DIP QA"),
    8: ("功能维修",),
    9: ("巡检",),
}

SUPPORTED_PARSE_TYPES = frozenset({4, 5, 7, 8, 9})

# 1–9 类型目录（总结页 / 同步卡片共用）
REPORT_TYPE_DEFS: list[dict[str, Any]] = [
    {"type": 1, "name": "SMT QC / AOI", "short": "SMT AOI", "ready": False},
    {"type": 2, "name": "插件 QC", "short": "插件QC", "ready": False},
    {"type": 3, "name": "执锡 DIP QC", "short": "执锡QC", "ready": False},
    {"type": 4, "name": "IPQC 检验", "short": "IPQC", "ready": True},
    {"type": 5, "name": "制程异常反馈", "short": "制程异常", "ready": True},
    {"type": 6, "name": "A096 外协", "short": "外协", "ready": False},
    {"type": 7, "name": "DIP QA 抽检", "short": "QA抽检", "ready": True},
    {"type": 8, "name": "功能维修", "short": "功能维修", "ready": True},
    {"type": 9, "name": "IPQC 巡检", "short": "巡检", "ready": True},
]

_YM_DIR_RE = re.compile(r"(20\d{2})年(\d{1,2})月")
_TYPE_RE = re.compile(r"^(\d)\.")
_FILE_YM_RE = re.compile(r"(20\d{2})年(\d{1,2})月")


def qa_monthly_cfg(cfg: Optional[dict] = None) -> dict[str, Any]:
    root_cfg = cfg if cfg is not None else load_config()
    q = dict(root_cfg.get("qa_monthly") or {})
    default_root = r"\\192.168.0.10\文控中心（品质报表）\2026年月品质报表"
    return {
        "auto_sync_enabled": bool(q.get("auto_sync_enabled", True)),
        "sync_interval_minutes": max(1, int(q.get("sync_interval_minutes") or 5)),
        "root_path": (q.get("root_path") or default_root).strip(),
        "max_files_per_sync": max(1, int(q.get("max_files_per_sync") or 80)),
        "lookback_months": max(1, int(q.get("lookback_months") or 12)),
        "parse_types": sorted(
            {
                int(x)
                for x in (q.get("parse_types") or list(SUPPORTED_PARSE_TYPES))
                if int(x) in SUPPORTED_PARSE_TYPES
            }
            or SUPPORTED_PARSE_TYPES
        ),
    }


def _excel_date(val: Any) -> Optional[datetime]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        if val.year < 2020:
            return None
        return val
    if isinstance(val, date):
        if val.year < 2020:
            return None
        return datetime(val.year, val.month, val.day)
    if isinstance(val, (int, float)):
        try:
            # Excel serial (Windows)
            if val < 30000:  # ~1982
                return None
            base = datetime(1899, 12, 30)
            dt = base + timedelta(days=float(val))
            if dt.year < 2020:
                return None
            return dt
        except Exception:
            return None
    s = str(val).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s[:19], fmt)
            return dt if dt.year >= 2020 else None
        except ValueError:
            continue
    return None


def _cell_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val == int(val):
        return str(int(val))
    return str(val).strip()


def _cell_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("%", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _norm_judge(val: Any) -> str:
    s = _cell_str(val).upper()
    if s in ("OK", "NG", "PASS", "FAIL"):
        if s == "PASS":
            return "OK"
        if s == "FAIL":
            return "NG"
        return s
    if "不合格" in s or s == "NG":
        return "NG"
    if "合格" in s or s == "OK":
        return "OK"
    return s[:16]


def _parse_ym_from_dirname(name: str) -> Optional[str]:
    m = _YM_DIR_RE.search(name or "")
    if not m:
        return None
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"


def _parse_type_from_filename(name: str) -> Optional[int]:
    m = _TYPE_RE.match(name or "")
    if not m:
        return None
    t = int(m.group(1))
    return t if 1 <= t <= 9 else None


def _file_ym_matches_dir(filename: str, dir_ym: str) -> bool:
    m = _FILE_YM_RE.search(filename or "")
    if not m:
        return True  # 无年月信息则放行
    file_ym = f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    return file_ym == dir_ym


def _is_junk_filename(name: str) -> bool:
    n = name or ""
    if "京基" in n:
        return True
    if n.startswith("~$"):
        return True
    return False


def _process_from_sheet(sheet_name: str) -> str:
    s = (sheet_name or "").strip()
    mapping = (
        ("SMT", "SMT"),
        ("涂覆", "涂覆"),
        ("测试", "测试"),
        ("手焊", "手焊"),
        ("DIP", "DIP"),
    )
    for key, label in mapping:
        if key in s:
            return label
    return s[:64]


def discover_month_dirs(root: Path, lookback_months: int) -> list[tuple[str, Path]]:
    if not root.exists():
        return []
    found: list[tuple[str, Path]] = []
    for p in root.iterdir():
        if not p.is_dir():
            continue
        ym = _parse_ym_from_dirname(p.name)
        if ym:
            found.append((ym, p))
    found.sort(key=lambda x: x[0], reverse=True)
    return found[:lookback_months]


def list_candidate_files(
    month_dir: Path,
    year_month: str,
    parse_types: set[int],
) -> list[tuple[int, Path]]:
    out: list[tuple[int, Path]] = []
    if not month_dir.exists():
        return out
    for p in month_dir.iterdir():
        if not p.is_file():
            continue
        name = p.name
        if _is_junk_filename(name):
            continue
        suffix = p.suffix.lower()
        if suffix not in (".xlsx", ".xls"):
            continue
        rtype = _parse_type_from_filename(name)
        if rtype is None or rtype not in parse_types:
            continue
        if not _file_ym_matches_dir(name, year_month):
            continue
        out.append((rtype, p))
    out.sort(key=lambda x: (x[0], x[1].name))
    return out


def _parse_type8_xlsx(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if len(rows) < 3:
        return []
    # 找表头行
    header_idx = 0
    for i, row in enumerate(rows[:8]):
        cells = [_cell_str(c) for c in (row or ())]
        joined = "|".join(cells)
        if "客户代码" in joined and ("条码" in joined or "单板" in joined):
            header_idx = i
            break
    header = [_cell_str(c) for c in (rows[header_idx] or ())]
    col = {h: i for i, h in enumerate(header) if h}

    def g(row: tuple, *names: str) -> Any:
        for n in names:
            if n in col and col[n] < len(row):
                return row[col[n]]
        return None

    out: list[dict[str, Any]] = []
    for row in rows[header_idx + 1 :]:
        if not row:
            continue
        barcode = _cell_str(g(row, "条码"))
        customer = _cell_str(g(row, "客户代码")).upper()
        model = _cell_str(g(row, "单板型号", "单板编码", "机型"))
        if not barcode and not customer and not model:
            continue
        out.append(
            {
                "repair_date": _excel_date(g(row, "日期")),
                "customer_code": customer,
                "barcode": barcode,
                "model_code": model,
                "qty": _cell_float(g(row, "数量")),
                "fault_desc": _cell_str(g(row, "故障现象"))[:512],
                "analysis": _cell_str(g(row, "原因分析"))[:512],
                "fault_category": _cell_str(g(row, "故障分类"))[:64],
                "responsibility": _cell_str(g(row, "责任归属"))[:64],
                "repairer": _cell_str(g(row, "维修员"))[:64],
                "board_category": _cell_str(g(row, "板型类别"))[:64],
                "remark": _cell_str(g(row, "备注"))[:256],
            }
        )
    return out


def _parse_type7_xlsx(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    out: list[dict[str, Any]] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            col: dict[str, int] = {}
            empty_streak = 0
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                cells = [_cell_str(c) for c in (row or ())]
                if not col:
                    if i > 10:
                        break
                    joined = "|".join(cells)
                    if "客户代码" in joined and ("送检" in joined or "良率" in joined):
                        col = {h: idx for idx, h in enumerate(cells) if h}
                    continue

                def g(*names: str) -> Any:
                    for n in names:
                        if n in col and col[n] < len(row or ()):
                            return (row or ())[col[n]]
                    for n in names:
                        for h, idx in col.items():
                            if n in h and idx < len(row or ()):
                                return (row or ())[idx]
                    return None

                customer = _cell_str(g("客户代码")).upper()
                board = _cell_str(g("机型", "单板编码"))
                submit = _cell_float(g("送检数", "送检数量"))
                if not customer and not board and submit is None:
                    empty_streak += 1
                    if empty_streak > 80:
                        break
                    continue
                empty_streak = 0
                defect = _cell_float(g("不良数", "不良数量"))
                yield_v = _cell_float(g("良率"))
                defect_rate = None
                if yield_v is not None:
                    defect_rate = (1.0 - yield_v) if yield_v <= 1.5 else (100.0 - yield_v) / 100.0
                out.append(
                    {
                        "sheet_name": (sheet_name or "")[:64],
                        "process_name": "QA",
                        "inspect_date": _excel_date(g("日期")),
                        "customer_code": customer,
                        "order_no": _cell_str(g("工单号", "客户订单号"))[:64],
                        "board_code": board[:128],
                        "model_code": board[:128],
                        "env_status": "",
                        "order_qty": None,
                        "submit_qty": submit,
                        "sample_qty": None,
                        "judge": "NG" if (defect or 0) > 0 else "OK",
                        "defect_qty": defect,
                        "defect_rate": defect_rate,
                        "defect_desc": "",
                        "station": "",
                        "inspector": _cell_str(g("检验QA", "检验员"))[:64],
                        "confirmer": "",
                        "rework_times": None,
                        "line_name": _cell_str(g("线别"))[:64],
                    }
                )
    finally:
        wb.close()
    return out


def _parse_type5_xlsx(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    out: list[dict[str, Any]] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            col: dict[str, int] = {}
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                cells = [_cell_str(c) for c in (row or ())]
                if not col:
                    if i > 8:
                        break
                    joined = "|".join(cells)
                    if "异常描述" in joined or ("客户" in joined and "责任部门" in joined):
                        col = {h: idx for idx, h in enumerate(cells) if h}
                    continue

                def g(*names: str) -> Any:
                    for n in names:
                        if n in col and col[n] < len(row or ()):
                            return (row or ())[col[n]]
                    for n in names:
                        for h, idx in col.items():
                            if n.replace(" ", "") in h.replace(" ", "") and idx < len(row or ()):
                                return (row or ())[idx]
                    return None

                desc = _cell_str(g("异常描述"))
                customer = _cell_str(g("客户 代码", "客户代码")).upper()
                if not desc and not customer:
                    continue
                out.append(
                    {
                        "event_date": _excel_date(g("日期")),
                        "customer_code": customer,
                        "model_code": _cell_str(g("机型"))[:128],
                        "order_no": _cell_str(g("工单"))[:64],
                        "qty": _cell_float(g("投入数量")),
                        "description": desc[:2000],
                        "dept": _cell_str(g("责任部门"))[:64],
                        "line_name": _cell_str(g("线体"))[:64],
                        "reporter": _cell_str(g("提报人"))[:64],
                        "owner": _cell_str(g("责任拉长/责任人", "责任主管"))[:64],
                        "analysis": _cell_str(g("原因分析"))[:2000],
                    }
                )
    finally:
        wb.close()
    return out


def _parse_type9_xlsx(path: Path) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    out: list[dict[str, Any]] = []
    try:
        ws = wb[wb.sheetnames[0]]
        col: dict[str, int] = {}
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            cells = [_cell_str(c) for c in (row or ())]
            if not col:
                if i > 8:
                    break
                joined = "|".join(cells)
                if "不合格" in joined or "问题描述" in joined:
                    col = {h: idx for idx, h in enumerate(cells) if h}
                continue

            def g(*names: str) -> Any:
                for n in names:
                    if n in col and col[n] < len(row or ()):
                        return (row or ())[col[n]]
                for n in names:
                    for h, idx in col.items():
                        if n in h and idx < len(row or ()):
                            return (row or ())[idx]
                return None

            desc = _cell_str(g("不合格问题描述", "问题描述"))
            if not desc:
                continue
            out.append(
                {
                    "event_date": _excel_date(g("日期")),
                    "customer_code": "",
                    "model_code": "",
                    "order_no": "",
                    "qty": None,
                    "description": desc[:2000],
                    "dept": _cell_str(g("责任部门/线别", "责任部门"))[:64],
                    "line_name": _cell_str(g("责任部门/线别"))[:64],
                    "reporter": _cell_str(g("IPQC"))[:64],
                    "owner": _cell_str(g("责任班长"))[:64],
                    "analysis": "",
                }
            )
    finally:
        wb.close()
    return out


def _parse_type4_xls(path: Path) -> list[dict[str, Any]]:
    import xlrd

    book = xlrd.open_workbook(str(path))
    out: list[dict[str, Any]] = []
    for sheet in book.sheets():
        if sheet.nrows < 3:
            continue
        header_idx = None
        for i in range(min(8, sheet.nrows)):
            cells = [_cell_str(sheet.cell_value(i, c)) for c in range(min(sheet.ncols, 30))]
            joined = "|".join(cells)
            if "客户代码" in joined and ("送检" in joined or "抽检" in joined or "结果判定" in joined):
                header_idx = i
                break
        if header_idx is None:
            continue
        header = [_cell_str(sheet.cell_value(header_idx, c)) for c in range(sheet.ncols)]
        col = {h: i for i, h in enumerate(header) if h}

        def g(r: int, *names: str) -> Any:
            for n in names:
                idx = col.get(n)
                if idx is not None and idx < sheet.ncols:
                    return sheet.cell_value(r, idx)
            # 模糊：订单批量 / 不良率
            for n in names:
                for h, idx in col.items():
                    if n in h:
                        return sheet.cell_value(r, idx)
            return None

        process = _process_from_sheet(sheet.name)
        for r in range(header_idx + 1, sheet.nrows):
            customer = _cell_str(g(r, "客户代码")).upper()
            order_no = _cell_str(g(r, "客户订单号", "工单号", "订单号"))
            board = _cell_str(g(r, "单板编码", "机型"))
            if not customer and not order_no and not board:
                continue
            judge_raw = g(r, "结果判定")
            out.append(
                {
                    "sheet_name": (sheet.name or "")[:64],
                    "process_name": process,
                    "inspect_date": _excel_date(g(r, "日期")),
                    "customer_code": customer,
                    "order_no": order_no[:64],
                    "board_code": board[:128],
                    "model_code": _cell_str(g(r, "产品型号"))[:128],
                    "env_status": _cell_str(g(r, "环保状态"))[:32],
                    "order_qty": _cell_float(g(r, "订单 批量", "订单批量", "批量")),
                    "submit_qty": _cell_float(g(r, "送检数量", "送检数")),
                    "sample_qty": _cell_float(g(r, "抽检数量", "抽检数")),
                    "judge": _norm_judge(judge_raw),
                    "defect_qty": _cell_float(g(r, "不良数量", "不良数")),
                    "defect_rate": _cell_float(g(r, "不良率（%）", "不良率(%)", "不良率")),
                    "defect_desc": _cell_str(g(r, "不良现象描述", "不良现象"))[:512],
                    "station": _cell_str(g(r, "工序"))[:64],
                    "inspector": _cell_str(g(r, "检验员", "检验QA"))[:64],
                    "confirmer": _cell_str(g(r, "确认人"))[:64],
                    "rework_times": _cell_float(g(r, "返工次数")),
                    "line_name": "",
                }
            )
    return out


def _replace_file_rows(
    db: Session,
    *,
    sync_file: QaMonthlySyncFile,
    report_type: int,
    year_month: str,
    rows: list[dict[str, Any]],
) -> int:
    if report_type == 8:
        db.query(QaRepairRecord).filter(QaRepairRecord.sync_file_id == sync_file.id).delete(
            synchronize_session=False
        )
        for row in rows:
            db.add(
                QaRepairRecord(
                    sync_file_id=sync_file.id,
                    year_month=year_month,
                    **row,
                )
            )
        return len(rows)
    if report_type in (4, 7):
        db.query(QaLotInspectRecord).filter(
            QaLotInspectRecord.sync_file_id == sync_file.id
        ).delete(synchronize_session=False)
        for row in rows:
            db.add(
                QaLotInspectRecord(
                    sync_file_id=sync_file.id,
                    year_month=year_month,
                    report_type=report_type,
                    **row,
                )
            )
        return len(rows)
    if report_type in (5, 9):
        db.query(QaEventRecord).filter(QaEventRecord.sync_file_id == sync_file.id).delete(
            synchronize_session=False
        )
        for row in rows:
            db.add(
                QaEventRecord(
                    sync_file_id=sync_file.id,
                    year_month=year_month,
                    report_type=report_type,
                    **row,
                )
            )
        return len(rows)
    return 0


def _parse_file(path: Path, report_type: int) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if report_type == 8:
        if suffix != ".xlsx":
            raise ValueError("类型8需要 xlsx")
        return _parse_type8_xlsx(path)
    if report_type == 4:
        if suffix != ".xls":
            raise ValueError("类型4需要 xls")
        return _parse_type4_xls(path)
    if report_type == 7:
        if suffix != ".xlsx":
            raise ValueError("类型7需要 xlsx")
        return _parse_type7_xlsx(path)
    if report_type == 5:
        if suffix != ".xlsx":
            raise ValueError("类型5需要 xlsx")
        return _parse_type5_xlsx(path)
    if report_type == 9:
        if suffix != ".xlsx":
            raise ValueError("类型9需要 xlsx")
        return _parse_type9_xlsx(path)
    raise ValueError(f"暂不支持解析类型 {report_type}")


def sync_qa_monthly_from_share(
    db: Session,
    *,
    year_month: str = "",
    force_all: bool = False,
    trigger: str = "scheduler",
) -> dict[str, Any]:
    cfg = qa_monthly_cfg()
    root = Path(cfg["root_path"])
    parse_types = set(cfg["parse_types"])
    run = QaMonthlySyncRun(
        trigger=trigger,
        year_month=(year_month or "").strip(),
        started_at=datetime.utcnow(),
    )
    db.add(run)
    db.flush()

    result: dict[str, Any] = {
        "ok": True,
        "root": str(root),
        "scanned": 0,
        "parsed": 0,
        "skipped": 0,
        "errors": 0,
        "warnings": [],
        "files": [],
        "run_id": run.id,
    }

    if not root.exists():
        msg = f"根目录不可达: {root}"
        run.message = msg
        run.finished_at = datetime.utcnow()
        run.errors = 1
        result["ok"] = False
        result["message"] = msg
        result["errors"] = 1
        db.commit()
        _write_status(result)
        return result

    if year_month:
        months = [(year_month, root / f"{year_month[:4]}年{int(year_month[5:7])}月品质报表")]
        # 也尝试发现匹配目录名
        discovered = {ym: p for ym, p in discover_month_dirs(root, 24)}
        if year_month in discovered:
            months = [(year_month, discovered[year_month])]
    else:
        months = discover_month_dirs(root, cfg["lookback_months"])

    budget = cfg["max_files_per_sync"]
    for ym, month_dir in months:
        if not month_dir.exists():
            result["warnings"].append(f"月份目录不存在: {month_dir.name}")
            continue
        candidates = list_candidate_files(month_dir, ym, parse_types)
        for rtype, fpath in candidates:
            if result["parsed"] + result["errors"] >= budget and not force_all:
                result["warnings"].append("已达本轮文件上限，其余下轮同步")
                break
            result["scanned"] += 1
            rel = f"{month_dir.name}/{fpath.name}"
            try:
                st = fpath.stat()
            except OSError as e:
                result["errors"] += 1
                result["files"].append({"rel": rel, "status": "error", "message": str(e)})
                continue

            existing = (
                db.query(QaMonthlySyncFile)
                .filter(QaMonthlySyncFile.rel_path == rel)
                .first()
            )
            unchanged = (
                existing
                and not force_all
                and existing.file_mtime == st.st_mtime
                and existing.file_size == st.st_size
                and existing.status == "ok"
            )
            if unchanged:
                result["skipped"] += 1
                result["files"].append({"rel": rel, "status": "skipped", "message": "未变化"})
                continue

            if existing is None:
                existing = QaMonthlySyncFile(
                    rel_path=rel,
                    year_month=ym,
                    report_type=rtype,
                    filename=fpath.name,
                )
                db.add(existing)
                db.flush()

            try:
                rows = _parse_file(fpath, rtype)
                n = _replace_file_rows(
                    db,
                    sync_file=existing,
                    report_type=rtype,
                    year_month=ym,
                    rows=rows,
                )
                existing.year_month = ym
                existing.report_type = rtype
                existing.filename = fpath.name
                existing.file_mtime = st.st_mtime
                existing.file_size = st.st_size
                existing.row_count = n
                existing.status = "ok"
                existing.message = ""
                existing.synced_at = datetime.utcnow()
                result["parsed"] += 1
                result["files"].append({"rel": rel, "status": "ok", "rows": n, "type": rtype})
            except Exception as e:
                logger.exception("解析品质月报失败 %s", rel)
                existing.file_mtime = st.st_mtime
                existing.file_size = st.st_size
                existing.status = "error"
                existing.message = str(e)[:512]
                existing.synced_at = datetime.utcnow()
                result["errors"] += 1
                result["files"].append({"rel": rel, "status": "error", "message": str(e)})

    run.scanned = result["scanned"]
    run.parsed = result["parsed"]
    run.skipped = result["skipped"]
    run.errors = result["errors"]
    run.message = (
        f"扫{result['scanned']} 解析{result['parsed']} 跳过{result['skipped']} 失败{result['errors']}"
    )
    run.finished_at = datetime.utcnow()
    result["message"] = run.message
    db.commit()
    _write_status(result)
    return result


def _write_status(result: dict[str, Any]) -> None:
    try:
        import json

        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "ok": result.get("ok", True),
            "message": result.get("message") or "",
            "scanned": result.get("scanned") or 0,
            "parsed": result.get("parsed") or 0,
            "skipped": result.get("skipped") or 0,
            "errors": result.get("errors") or 0,
            "root": result.get("root") or "",
        }
        STATUS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.exception("写入 qa_monthly_sync_last.json 失败")


def _type_row_count(db: Session, report_type: int) -> int:
    if report_type == 4:
        return db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 4).count()
    if report_type == 7:
        return db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 7).count()
    if report_type == 8:
        return db.query(QaRepairRecord).count()
    if report_type == 5:
        return db.query(QaEventRecord).filter(QaEventRecord.report_type == 5).count()
    if report_type == 9:
        return db.query(QaEventRecord).filter(QaEventRecord.report_type == 9).count()
    return 0


def sync_status(db: Session) -> dict[str, Any]:
    cfg = qa_monthly_cfg()
    last = (
        db.query(QaMonthlySyncRun)
        .order_by(QaMonthlySyncRun.id.desc())
        .first()
    )
    files = (
        db.query(QaMonthlySyncFile)
        .order_by(QaMonthlySyncFile.synced_at.desc())
        .limit(50)
        .all()
    )
    repair_n = db.query(QaRepairRecord).count()
    lot_n = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 4).count()
    qa_n = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 7).count()
    event_n = db.query(QaEventRecord).count()

    # 按类型汇总文件/行数/最近同步
    type_file_map: dict[int, list[QaMonthlySyncFile]] = {}
    all_files = db.query(QaMonthlySyncFile).all()
    for f in all_files:
        type_file_map.setdefault(int(f.report_type or 0), []).append(f)

    # 已发现月份（根目录存在时）
    months_found: list[str] = []
    root = Path(cfg["root_path"])
    if root.exists():
        months_found = [ym for ym, _ in discover_month_dirs(root, 24)]

    type_cards = []
    for meta in REPORT_TYPE_DEFS:
        t = int(meta["type"])
        flist = type_file_map.get(t, [])
        last_f = max(flist, key=lambda x: x.synced_at or datetime.min) if flist else None
        rows = _type_row_count(db, t)
        type_cards.append(
            {
                "type": t,
                "name": meta["name"],
                "short": meta["short"],
                "ready": bool(meta["ready"]) and t in set(cfg["parse_types"]),
                "file_count": len(flist),
                "row_count": rows,
                "months": sorted({f.year_month for f in flist if f.year_month}),
                "last_synced_at": last_f.synced_at.isoformat() if last_f and last_f.synced_at else None,
                "last_status": last_f.status if last_f else "",
            }
        )

    file_status = [
        {
            "id": f.id,
            "rel_path": f.rel_path,
            "year_month": f.year_month,
            "report_type": f.report_type,
            "row_count": f.row_count,
            "status": f.status,
            "message": f.message,
            "synced_at": f.synced_at.isoformat() if f.synced_at else None,
        }
        for f in files
    ]
    return {
        "config": {
            "auto_sync_enabled": cfg["auto_sync_enabled"],
            "sync_interval_minutes": cfg["sync_interval_minutes"],
            "root_path": cfg["root_path"],
            "lookback_months": cfg["lookback_months"],
            "parse_types": cfg["parse_types"],
            "root_exists": Path(cfg["root_path"]).exists(),
        },
        "counts": {
            "repair": repair_n,
            "lot_inspect": lot_n,
            "qa_lots": qa_n,
            "events": event_n,
            "sync_files": db.query(QaMonthlySyncFile).count(),
        },
        "months_found": months_found,
        "type_cards": type_cards,
        "last_run": None
        if not last
        else {
            "id": last.id,
            "started_at": last.started_at.isoformat() if last.started_at else None,
            "finished_at": last.finished_at.isoformat() if last.finished_at else None,
            "trigger": last.trigger,
            "year_month": last.year_month,
            "scanned": last.scanned,
            "parsed": last.parsed,
            "skipped": last.skipped,
            "errors": last.errors,
            "message": last.message,
        },
        "recent_files": file_status,
    }


def type_report_summary(
    db: Session,
    *,
    report_type: int,
    year_month: str = "",
    customer_code: str = "",
) -> dict[str, Any]:
    """单类型总结（看板同款：KPI + 图 + 样例行）。"""
    t = int(report_type)
    meta = next((m for m in REPORT_TYPE_DEFS if int(m["type"]) == t), None)
    if not meta:
        raise ValueError(f"未知报表类型 {t}")
    ym = (year_month or "").strip()
    cust = (customer_code or "").strip().upper()

    if t == 4:
        base = dashboard_summary(db, year_month=ym, customer_code=cust)
        # 收窄为 IPQC 视角
        return {
            "report_type": t,
            "name": meta["name"],
            "ready": True,
            "year_month": ym,
            "customer_code": cust,
            "kpi": [
                {"label": "批次数", "value": base["kpi"]["ipqc_lots"]},
                {"label": "OK 率", "value": base["kpi"]["ipqc_ok_rate"], "format": "rate"},
                {"label": "OK", "value": base["kpi"]["ipqc_ok"]},
                {"label": "NG", "value": base["kpi"]["ipqc_ng"]},
            ],
            "charts": {
                "trend": {
                    "grain": base["charts"]["trend"]["grain"],
                    "labels": base["charts"]["trend"]["labels"],
                    "series": [
                        {
                            "name": "IPQC OK率%",
                            "type": "line",
                            "data": base["charts"]["trend"]["ipqc_ok_rate"],
                            "as_percent": True,
                        }
                    ],
                },
                "bars": [
                    {"name": x["name"], "value": x["lots"], "rate": x["ok_rate"]}
                    for x in base["charts"]["process_compare"]
                ],
                "pie": [],
                "pareto": base["charts"]["defect_top"],
            },
            "sample_rows": base["risk_ng_lots"][:30],
            "sample_columns": [
                {"key": "inspect_date", "label": "日期"},
                {"key": "customer_code", "label": "客户"},
                {"key": "board_code", "label": "单板"},
                {"key": "process_name", "label": "工序"},
                {"key": "judge", "label": "判定"},
                {"key": "defect_desc", "label": "不良"},
            ],
            "detail_path": "/quality/lot-inspect?report_type=4",
        }

    if t == 7:
        qa_q = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 7)
        if ym:
            qa_q = qa_q.filter(QaLotInspectRecord.year_month == ym)
        if cust:
            qa_q = qa_q.filter(QaLotInspectRecord.customer_code == cust)
        rows = qa_q.all()
        submit = sum((x.submit_qty or 0) for x in rows)
        defect = sum((x.defect_qty or 0) for x in rows)
        yld = ((submit - defect) / submit) if submit else None
        charts = _build_dashboard_charts(
            year_month=ym, lots=[], qa_lots=rows, repairs=[], by_resp={}
        )
        by_line: dict[str, list[float]] = {}
        for x in rows:
            ln = (x.line_name or "未填线别").strip() or "未填线别"
            g, s = by_line.get(ln, [0.0, 0.0])
            s += float(x.submit_qty or 0)
            g += max(0.0, float(x.submit_qty or 0) - float(x.defect_qty or 0))
            by_line[ln] = [g, s]
        sample = [
            {
                "inspect_date": x.inspect_date.isoformat() if x.inspect_date else None,
                "customer_code": x.customer_code,
                "line_name": x.line_name,
                "order_no": x.order_no,
                "board_code": x.board_code,
                "submit_qty": x.submit_qty,
                "defect_qty": x.defect_qty,
                "judge": x.judge,
            }
            for x in sorted(
                rows,
                key=lambda r: (r.inspect_date or datetime.min, r.id),
                reverse=True,
            )[:40]
        ]
        return {
            "report_type": t,
            "name": meta["name"],
            "ready": True,
            "year_month": ym,
            "customer_code": cust,
            "kpi": [
                {"label": "QA 批次", "value": len(rows)},
                {"label": "良率", "value": yld, "format": "rate"},
                {"label": "送检数", "value": submit},
                {"label": "不良数", "value": defect},
            ],
            "charts": {
                "trend": {
                    "grain": charts["trend"]["grain"],
                    "labels": charts["trend"]["labels"],
                    "series": [
                        {
                            "name": "QA良率%",
                            "type": "line",
                            "data": charts["trend"]["qa_yield"],
                            "as_percent": True,
                        }
                    ],
                },
                "bars": [
                    {
                        "name": k,
                        "value": v[1],
                        "rate": (v[0] / v[1]) if v[1] else None,
                    }
                    for k, v in sorted(by_line.items(), key=lambda x: -x[1][1])[:12]
                ],
                "pie": [],
                "pareto": [],
            },
            "sample_rows": sample,
            "sample_columns": [
                {"key": "inspect_date", "label": "日期"},
                {"key": "customer_code", "label": "客户"},
                {"key": "line_name", "label": "线别"},
                {"key": "board_code", "label": "机型"},
                {"key": "submit_qty", "label": "送检"},
                {"key": "defect_qty", "label": "不良"},
                {"key": "judge", "label": "判定"},
            ],
            "detail_path": "/quality/lot-inspect?report_type=7",
        }

    if t == 8:
        base = dashboard_summary(db, year_month=ym, customer_code=cust)
        repair_q = db.query(QaRepairRecord)
        if ym:
            repair_q = repair_q.filter(QaRepairRecord.year_month == ym)
        if cust:
            repair_q = repair_q.filter(QaRepairRecord.customer_code == cust)
        rows = (
            repair_q.order_by(QaRepairRecord.repair_date.desc(), QaRepairRecord.id.desc())
            .limit(40)
            .all()
        )
        sample = [
            {
                "repair_date": r.repair_date.isoformat() if r.repair_date else None,
                "customer_code": r.customer_code,
                "barcode": r.barcode,
                "model_code": r.model_code,
                "fault_desc": r.fault_desc,
                "responsibility": r.responsibility,
                "repairer": r.repairer,
            }
            for r in rows
        ]
        return {
            "report_type": t,
            "name": meta["name"],
            "ready": True,
            "year_month": ym,
            "customer_code": cust,
            "kpi": [
                {"label": "维修条数", "value": base["kpi"]["repair_count"]},
                {
                    "label": "责任类数",
                    "value": len(base["charts"]["responsibility"]),
                },
            ],
            "charts": {
                "trend": {
                    "grain": base["charts"]["trend"]["grain"],
                    "labels": base["charts"]["trend"]["labels"],
                    "series": [
                        {
                            "name": "维修量",
                            "type": "bar",
                            "data": [
                                float(x) for x in base["charts"]["trend"]["repair_count"]
                            ],
                            "as_percent": False,
                        }
                    ],
                },
                "bars": [],
                "pie": base["charts"]["responsibility"],
                "pareto": base["charts"]["defect_top"],
            },
            "sample_rows": sample,
            "sample_columns": [
                {"key": "repair_date", "label": "日期"},
                {"key": "customer_code", "label": "客户"},
                {"key": "barcode", "label": "条码"},
                {"key": "model_code", "label": "型号"},
                {"key": "fault_desc", "label": "故障"},
                {"key": "responsibility", "label": "责任"},
            ],
            "detail_path": "/quality/repairs",
        }

    if t in (5, 9):
        q = db.query(QaEventRecord).filter(QaEventRecord.report_type == t)
        if ym:
            q = q.filter(QaEventRecord.year_month == ym)
        if cust and t == 5:
            q = q.filter(QaEventRecord.customer_code == cust)
        rows = q.all()
        by_dept: dict[str, int] = {}
        for r in rows:
            d = (r.dept or r.line_name or "未分类").strip() or "未分类"
            by_dept[d] = by_dept.get(d, 0) + 1
        # 按日/月趋势
        use_daily = bool(ym)
        bucket: dict[str, int] = {}
        for r in rows:
            if use_daily:
                k = _day_key(r.event_date) or "未知"
            else:
                k = (r.year_month or "未知")[:7]
            bucket[k] = bucket.get(k, 0) + 1
        labels = sorted(bucket.keys(), key=lambda x: (x == "未知", x))
        sample = [
            {
                "event_date": r.event_date.isoformat() if r.event_date else None,
                "customer_code": r.customer_code,
                "model_code": r.model_code,
                "order_no": r.order_no,
                "description": (r.description or "")[:200],
                "dept": r.dept,
                "reporter": r.reporter,
                "owner": r.owner,
            }
            for r in sorted(
                rows,
                key=lambda x: (x.event_date or datetime.min, x.id),
                reverse=True,
            )[:40]
        ]
        return {
            "report_type": t,
            "name": meta["name"],
            "ready": True,
            "year_month": ym,
            "customer_code": cust,
            "kpi": [
                {"label": "事件数", "value": len(rows)},
                {"label": "责任部门数", "value": len(by_dept)},
            ],
            "charts": {
                "trend": {
                    "grain": "day" if use_daily else "month",
                    "labels": labels,
                    "series": [
                        {
                            "name": "事件数",
                            "type": "bar",
                            "data": [float(bucket[k]) for k in labels],
                            "as_percent": False,
                        }
                    ],
                },
                "bars": [],
                "pie": [
                    {"name": k, "value": v}
                    for k, v in sorted(by_dept.items(), key=lambda x: -x[1])
                ],
                "pareto": [],
            },
            "sample_rows": sample,
            "sample_columns": [
                {"key": "event_date", "label": "日期"},
                {"key": "customer_code", "label": "客户"},
                {"key": "model_code", "label": "机型"},
                {"key": "description", "label": "描述"},
                {"key": "dept", "label": "责任"},
                {"key": "reporter", "label": "提报/IPQC"},
            ],
            # 尚无独立事件明细页；样例已在本页，避免跳到 /quality/events→sync 丢类型
            "detail_path": "",
        }

    # 未解析类型：仅文件状态
    flist = (
        db.query(QaMonthlySyncFile)
        .filter(QaMonthlySyncFile.report_type == t)
        .order_by(QaMonthlySyncFile.synced_at.desc())
        .limit(20)
        .all()
    )
    return {
        "report_type": t,
        "name": meta["name"],
        "ready": False,
        "year_month": ym,
        "customer_code": cust,
        "kpi": [
            {"label": "已扫文件", "value": len(flist)},
            {"label": "解析状态", "value": "待接入"},
        ],
        "charts": {"trend": {"grain": "month", "labels": [], "series": []}, "bars": [], "pie": [], "pareto": []},
        "sample_rows": [
            {
                "year_month": f.year_month,
                "filename": f.filename,
                "row_count": f.row_count,
                "status": f.status,
                "synced_at": f.synced_at.isoformat() if f.synced_at else None,
            }
            for f in flist
        ],
        "sample_columns": [
            {"key": "year_month", "label": "月份"},
            {"key": "filename", "label": "文件"},
            {"key": "row_count", "label": "行数"},
            {"key": "status", "label": "状态"},
            {"key": "synced_at", "label": "同步时间"},
        ],
        "detail_path": "/quality/sync",
        "message": "该类型解析将随后续版本接入；目录有新月文件会自动扫描。",
    }


def dashboard_summary(
    db: Session,
    *,
    year_month: str = "",
    customer_code: str = "",
) -> dict[str, Any]:
    ym = (year_month or "").strip()
    cust = (customer_code or "").strip().upper()

    repair_q = db.query(QaRepairRecord)
    lot_q = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 4)
    qa_q = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == 7)
    ev_q = db.query(QaEventRecord)
    if ym:
        repair_q = repair_q.filter(QaRepairRecord.year_month == ym)
        lot_q = lot_q.filter(QaLotInspectRecord.year_month == ym)
        qa_q = qa_q.filter(QaLotInspectRecord.year_month == ym)
        ev_q = ev_q.filter(QaEventRecord.year_month == ym)
    if cust:
        repair_q = repair_q.filter(QaRepairRecord.customer_code == cust)
        lot_q = lot_q.filter(QaLotInspectRecord.customer_code == cust)
        qa_q = qa_q.filter(QaLotInspectRecord.customer_code == cust)
        ev_q = ev_q.filter(QaEventRecord.customer_code == cust)

    repairs = repair_q.all()
    lots = lot_q.all()
    qa_lots = qa_q.all()
    events = ev_q.all()
    ok_n = sum(1 for x in lots if (x.judge or "").upper() == "OK")
    ng_n = sum(1 for x in lots if (x.judge or "").upper() == "NG")
    total_lots = len(lots)
    ok_rate = (ok_n / total_lots) if total_lots else None

    qa_submit = sum((x.submit_qty or 0) for x in qa_lots)
    qa_defect = sum((x.defect_qty or 0) for x in qa_lots)
    qa_yield = ((qa_submit - qa_defect) / qa_submit) if qa_submit > 0 else None
    event_count = sum(1 for x in events if x.report_type == 5)
    patrol_count = sum(1 for x in events if x.report_type == 9)

    by_resp: dict[str, int] = {}
    for r in repairs:
        key = (r.responsibility or "未分类").strip() or "未分类"
        by_resp[key] = by_resp.get(key, 0) + 1

    ng_rows = [
        {
            "id": x.id,
            "inspect_date": x.inspect_date.isoformat() if x.inspect_date else None,
            "customer_code": x.customer_code,
            "order_no": x.order_no,
            "board_code": x.board_code,
            "process_name": x.process_name,
            "judge": x.judge,
            "defect_qty": x.defect_qty,
            "defect_desc": x.defect_desc,
            "inspector": x.inspector,
        }
        for x in lots
        if (x.judge or "").upper() == "NG"
    ][:30]

    charts = _build_dashboard_charts(
        year_month=ym,
        lots=lots,
        qa_lots=qa_lots,
        repairs=repairs,
        by_resp=by_resp,
    )

    return {
        "year_month": ym,
        "customer_code": cust,
        "kpi": {
            "ipqc_lots": total_lots,
            "ipqc_ok": ok_n,
            "ipqc_ng": ng_n,
            "ipqc_ok_rate": ok_rate,
            "repair_count": len(repairs),
            "qa_lots": len(qa_lots),
            "qa_yield": qa_yield,
            "event_count": event_count,
            "patrol_count": patrol_count,
        },
        "repair_by_responsibility": [
            {"name": k, "value": v} for k, v in sorted(by_resp.items(), key=lambda x: -x[1])
        ],
        "risk_ng_lots": ng_rows,
        "charts": charts,
    }


def _day_key(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d")


def _build_dashboard_charts(
    *,
    year_month: str,
    lots: list,
    qa_lots: list,
    repairs: list,
    by_resp: dict[str, int],
) -> dict[str, Any]:
    """趋势 / 不良TOP帕累托 / 工序对比 / 责任分布。"""
    # —— 趋势：有年月按日，否则按月 ——
    use_daily = bool(year_month)
    ipqc_bucket: dict[str, list[int]] = {}  # key -> [ok, total]
    qa_bucket: dict[str, list[float]] = {}  # key -> [goodish submit-defect, submit]
    repair_bucket: dict[str, int] = {}

    def bucket_key_lot(row) -> str:
        if use_daily:
            return _day_key(row.inspect_date) or "未知"
        return (row.year_month or "未知")[:7]

    def bucket_key_repair(row) -> str:
        if use_daily:
            return _day_key(row.repair_date) or "未知"
        return (row.year_month or "未知")[:7]

    for x in lots:
        k = bucket_key_lot(x)
        ok, total = ipqc_bucket.get(k, [0, 0])
        total += 1
        if (x.judge or "").upper() == "OK":
            ok += 1
        ipqc_bucket[k] = [ok, total]

    for x in qa_lots:
        k = bucket_key_lot(x)
        good, submit = qa_bucket.get(k, [0.0, 0.0])
        s = float(x.submit_qty or 0)
        d = float(x.defect_qty or 0)
        submit += s
        good += max(0.0, s - d)
        qa_bucket[k] = [good, submit]

    for r in repairs:
        k = bucket_key_repair(r)
        repair_bucket[k] = repair_bucket.get(k, 0) + 1

    keys = sorted(
        set(ipqc_bucket) | set(qa_bucket) | set(repair_bucket),
        key=lambda x: (x == "未知", x),
    )
    trend = {
        "grain": "day" if use_daily else "month",
        "labels": keys,
        "ipqc_ok_rate": [
            (ipqc_bucket[k][0] / ipqc_bucket[k][1] if ipqc_bucket.get(k) and ipqc_bucket[k][1] else None)
            for k in keys
        ],
        "qa_yield": [
            (qa_bucket[k][0] / qa_bucket[k][1] if qa_bucket.get(k) and qa_bucket[k][1] else None)
            for k in keys
        ],
        "repair_count": [repair_bucket.get(k, 0) for k in keys],
    }

    # —— 不良 TOP（IPQC 现象 + 维修故障）帕累托 ——
    defect_cnt: dict[str, float] = {}
    for x in lots:
        if (x.judge or "").upper() != "NG":
            continue
        name = (x.defect_desc or "").strip() or "未填写现象"
        if len(name) > 40:
            name = name[:40] + "…"
        defect_cnt[name] = defect_cnt.get(name, 0) + float(x.defect_qty or 1)
    for r in repairs:
        name = (r.fault_desc or r.analysis or "").strip() or "未填写故障"
        if len(name) > 40:
            name = name[:40] + "…"
        defect_cnt[name] = defect_cnt.get(name, 0) + float(r.qty or 1)
    top_items = sorted(defect_cnt.items(), key=lambda x: -x[1])[:10]
    top_total = sum(v for _, v in top_items) or 1.0
    cum = 0.0
    defect_top = []
    for name, val in top_items:
        cum += val
        defect_top.append(
            {
                "name": name,
                "value": val,
                "cum_rate": cum / top_total,
            }
        )

    # —— 工序对比（IPQC）——
    proc: dict[str, list[int]] = {}
    for x in lots:
        p = (x.process_name or "未分工序").strip() or "未分工序"
        ok, total = proc.get(p, [0, 0])
        total += 1
        if (x.judge or "").upper() == "OK":
            ok += 1
        proc[p] = [ok, total]
    process_compare = [
        {
            "name": name,
            "lots": total,
            "ok_rate": (ok / total) if total else None,
            "ng": total - ok,
        }
        for name, (ok, total) in sorted(proc.items(), key=lambda x: -x[1][1])
    ]

    responsibility = [
        {"name": k, "value": v} for k, v in sorted(by_resp.items(), key=lambda x: -x[1])
    ]

    return {
        "trend": trend,
        "defect_top": defect_top,
        "process_compare": process_compare,
        "responsibility": responsibility,
    }


def list_repairs(
    db: Session,
    *,
    year_month: str = "",
    customer_code: str = "",
    barcode: str = "",
    keyword: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    q = db.query(QaRepairRecord)
    if year_month:
        q = q.filter(QaRepairRecord.year_month == year_month)
    if customer_code:
        q = q.filter(QaRepairRecord.customer_code == customer_code.strip().upper())
    if barcode:
        q = q.filter(QaRepairRecord.barcode.contains(barcode.strip()))
    if keyword:
        kw = f"%{keyword.strip()}%"
        from sqlalchemy import or_

        q = q.filter(
            or_(
                QaRepairRecord.barcode.ilike(kw),
                QaRepairRecord.model_code.ilike(kw),
                QaRepairRecord.fault_desc.ilike(kw),
                QaRepairRecord.customer_code.ilike(kw),
            )
        )
    total = q.count()
    rows = (
        q.order_by(QaRepairRecord.repair_date.desc(), QaRepairRecord.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "year_month": r.year_month,
                "repair_date": r.repair_date.isoformat() if r.repair_date else None,
                "customer_code": r.customer_code,
                "barcode": r.barcode,
                "model_code": r.model_code,
                "qty": r.qty,
                "fault_desc": r.fault_desc,
                "analysis": r.analysis,
                "fault_category": r.fault_category,
                "responsibility": r.responsibility,
                "repairer": r.repairer,
                "board_category": r.board_category,
                "remark": r.remark,
            }
            for r in rows
        ],
    }


def list_lot_inspects(
    db: Session,
    *,
    report_type: int = 4,
    year_month: str = "",
    customer_code: str = "",
    judge: str = "",
    process_name: str = "",
    keyword: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    rtype = int(report_type or 4)
    if rtype not in (4, 7):
        rtype = 4
    q = db.query(QaLotInspectRecord).filter(QaLotInspectRecord.report_type == rtype)
    if year_month:
        q = q.filter(QaLotInspectRecord.year_month == year_month)
    if customer_code:
        q = q.filter(QaLotInspectRecord.customer_code == customer_code.strip().upper())
    if judge:
        q = q.filter(QaLotInspectRecord.judge == judge.strip().upper())
    if process_name:
        q = q.filter(QaLotInspectRecord.process_name.contains(process_name.strip()))
    if keyword:
        kw = f"%{keyword.strip()}%"
        from sqlalchemy import or_

        q = q.filter(
            or_(
                QaLotInspectRecord.order_no.ilike(kw),
                QaLotInspectRecord.board_code.ilike(kw),
                QaLotInspectRecord.customer_code.ilike(kw),
                QaLotInspectRecord.defect_desc.ilike(kw),
            )
        )
    total = q.count()
    rows = (
        q.order_by(QaLotInspectRecord.inspect_date.desc(), QaLotInspectRecord.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "year_month": r.year_month,
                "process_name": r.process_name,
                "sheet_name": r.sheet_name,
                "inspect_date": r.inspect_date.isoformat() if r.inspect_date else None,
                "customer_code": r.customer_code,
                "order_no": r.order_no,
                "board_code": r.board_code,
                "model_code": r.model_code,
                "submit_qty": r.submit_qty,
                "sample_qty": r.sample_qty,
                "judge": r.judge,
                "defect_qty": r.defect_qty,
                "defect_rate": r.defect_rate,
                "defect_desc": r.defect_desc,
                "station": r.station,
                "inspector": r.inspector,
                "confirmer": r.confirmer,
            }
            for r in rows
        ],
    }
