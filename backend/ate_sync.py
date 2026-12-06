"""ATE 测试报告同步：双模式入库 → 生产进度 ATE 工序。

模式（配置 machines[].mode / local_paths[].mode）：
- push：A061/A139/A131 机台直推（/api/ate-machine/push）；定时任务不扫其共享盘
- pull：其它客户抓取共享目录（Excel/CSV/txt）；定时只处理 pull 源
  · A131：CSV 表头汇总（机台 D:\\测试数据 直推）；A103：文件名=条码_时间 + 交织摘要 CSV

Excel 表头：工单号/治具号/序列号/测试结果/料号/测试程序/开始时间/结束时间/测试人员/测试耗时
A131 CSV：条码/测试结果/测试员/… + 行标/描述/最小值/实测值/最大值/结果
欧力克斯 txt：序号/条码/测试内容说明/测量值/下限值/上限值/结果 + 页脚测试结果/测试人员/测试时间/型号
挂单：优先条码打印登记区间 → 全链路 ATE 列按采购单+机型汇总
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO, Optional

from openpyxl import load_workbook
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import load_config
from models import (
    AteBoardResult,
    AteSyncFile,
    ProductionBarcode,
    ProductionOrder,
    SrmOrder,
)

logger = logging.getLogger(__name__)

LABEL_MAP = {
    "工单号": "work_order_no",
    "治具号": "fixture_no",
    "序列号": "barcode",
    "条码": "barcode",
    "板号": "barcode",
    "设备条码": "barcode",
    "测试结果": "result",
    "测试结论": "result",
    "总结果": "result",
    "结果": "result",
    "是否测试通过": "result",
    "料号": "part_no",
    "物料编码": "part_no",
    "产品型号": "part_no",
    "型号": "part_no",
    "机型信息": "program_name",
    "测试程序": "program_name",
    "测试工序": "program_name",
    "测试名称": "program_name",
    "开始时间": "started_at",
    "结束时间": "ended_at",
    "测试时间": "ended_at",
    "测试开始时间": "started_at",
    "测试结束时间": "ended_at",
    "日期": "ended_at",
    "测试人员": "operator",
    "测试员": "operator",
    "测试用户": "operator",
    "测试耗时": "duration",
    "测试用时": "duration",
}

# A061 完整条码：B14140405 2610290216-J
_A061_BARCODE_RE = re.compile(
    r"\b([A-Za-z]?\d{5,}[A-Za-z0-9]*)\s+(\d{6,}-[A-Za-z0-9]+)\b"
)
_A061_SN_RE = re.compile(r"\b(\d{6,}-[A-Za-z0-9]+)\b")
# 硕日成品整机码：LM-2611281451-90002321020-B01
_LM_BARCODE_RE = re.compile(r"^LM-\d{6,}-\d+-B\d*$", re.I)
_AGING_PHASE_LABELS = ("老化前", "老化后")


def _looks_like_a061_full_barcode(s: str) -> bool:
    t = (s or "").strip()
    return bool(_A061_BARCODE_RE.search(t))


def _looks_like_lm_barcode(s: str) -> bool:
    t = _strip_excel_text_marker(s or "").strip()
    return bool(_LM_BARCODE_RE.match(t))


def _norm_aging_phase(text: Any) -> str:
    """文件名/测试工序 → 老化前|老化后|空。"""
    t = _cell_str(text) if not isinstance(text, str) else (text or "").strip()
    if not t:
        return ""
    if "老化前" in t:
        return "老化前"
    if "老化后" in t:
        return "老化后"
    return ""


def _normalize_a061_barcode(raw: str, part_hint: str = "") -> str:
    """优先完整「料号 序号-J」；短序号则拼料号；保留 LM- 整机码。"""
    t = _strip_excel_text_marker(raw or "")
    if not t:
        return ""
    if _looks_like_lm_barcode(t):
        return t.strip()
    m = _A061_BARCODE_RE.search(t)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    part = (part_hint or "").strip()
    m2 = _A061_SN_RE.fullmatch(t) or _A061_SN_RE.search(t)
    sn = m2.group(1) if m2 else ""
    if part and sn and not sn.upper().startswith(part.upper()):
        return f"{part} {sn}"
    return t


def _meta_from_lm_aging_filename(name: str) -> dict[str, Any]:
    """硕日整机老化报告：LM-2611281451-90002321020-B01老化前(20261202202016).xlsx"""
    out: dict[str, Any] = {}
    stem = Path((name or "").replace("\\", "/").split("/")[-1]).stem.strip()
    if not stem or "老化" not in stem:
        return out
    m = re.match(
        r"^(LM-[A-Za-z0-9-]+?)(老化前|老化后)(?:测试)?(?:\((20\d{12})\))?$",
        stem,
        re.I,
    )
    if not m:
        return out
    bc = m.group(1).strip()
    if not _looks_like_lm_barcode(bc):
        return out
    out["barcode"] = bc
    out["aging_phase"] = m.group(2)
    out["program_name"] = m.group(2)
    ts = m.group(3) or ""
    if ts:
        try:
            out["tested_at"] = datetime.strptime(ts, "%Y%m%d%H%M%S")
        except ValueError:
            pass
    # 文件名中段客户料号提示（90002321020），正式料号仍以打印登记为准
    parts = bc.split("-")
    if len(parts) >= 3 and parts[-2].isdigit():
        out["customer_pn_hint"] = parts[-2]
    return out


def _meta_from_a131_filename(name: str) -> dict[str, Any]:
    """A131 汇总文件名：GL-2611071773-00024-A10-PASS-20261119-164216.csv

    条码段与条码打印登记一致（含 -料号-面别），后接结果与时间。
    """
    out: dict[str, Any] = {}
    stem = Path((name or "").replace("\\", "/").split("/")[-1]).stem.strip()
    if not stem:
        return out
    m = re.match(
        r"^(.+?)-(PASS|FAIL|FALL|NG|OK|STOP)-(20\d{6})-(\d{6})$",
        stem,
        re.I,
    )
    if not m:
        return out
    out["barcode"] = m.group(1).strip()
    out["result"] = _norm_result(m.group(2))
    try:
        out["tested_at"] = datetime.strptime(m.group(3) + m.group(4), "%Y%m%d%H%M%S")
    except ValueError:
        pass
    return out


def _extract_a103_dot_barcodes(text: str) -> list[str]:
    """从文本中抠 A103 点分条码（料号.S机台.流水）；粘两遍时拆成两段同码。"""
    out: list[str] = []
    raw = text or ""
    for m in re.finditer(r"(\d{5,12})\.(S\d{3,8})\.(\d{8,})", raw, re.I):
        part, smid, rest = m.group(1), m.group(2), m.group(3)
        serial = rest
        # 粘连：2611060960 + 315404102.S… → 流水只取 10 位
        if len(rest) > 10 and re.match(rf"{re.escape(part)}\.S", rest[10:], re.I):
            serial = rest[:10]
        elif len(rest) > 12 and re.match(r"\d{5,12}\.S", rest[10:], re.I):
            serial = rest[:10]
        elif len(rest) > 12:
            serial = rest[:10]
        bc = f"{part}.{smid}.{serial}"
        if bc not in out:
            out.append(bc)
    return out


def _meta_from_a103_filename(name: str) -> dict[str, Any]:
    """A103：315401764.S002489.2611160157_20261119182829.csv

    条码 = 下划线前整段（与条码打印区间一致）；时间 = 下划线后 14 位。
    亦兼容 Error_程序_条码[_条码]_2026_12_1_1_4_56_902.csv（机台异常落盘）。
    """
    out: dict[str, Any] = {}
    stem = Path((name or "").replace("\\", "/").split("/")[-1]).stem.strip()
    if not stem:
        return out
    is_error = stem.lower().startswith("error_")

    # 标准：条码_YYYYMMDDHHMMSS
    m = re.match(r"^(.+?)_(20\d{12})$", stem)
    if m:
        bc = m.group(1).strip()
        # 典型：数字.S数字.流水；至少两段点号，避免误吃其它命名
        if bc.count(".") >= 2 and re.search(r"\d", bc):
            # 若条码段本身已粘两遍，压成一段
            dots = _extract_a103_dot_barcodes(bc)
            out["barcode"] = dots[0] if dots else bc
            if dots:
                out["part_no"] = dots[0].split(".", 1)[0]
            try:
                out["tested_at"] = datetime.strptime(m.group(2), "%Y%m%d%H%M%S")
            except ValueError:
                pass
            if is_error:
                out["result"] = "FAIL"
            return out

    # Error_ / 散开时间：…_2026_12_1_1_4_56_902
    m_ts = re.search(
        r"_(20\d{2})_(\d{1,2})_(\d{1,2})_(\d{1,2})_(\d{1,2})_(\d{1,2})(?:_\d+)?$",
        stem,
    )
    body = stem[: m_ts.start()] if m_ts else stem
    if m_ts:
        try:
            out["tested_at"] = datetime(
                int(m_ts.group(1)),
                int(m_ts.group(2)),
                int(m_ts.group(3)),
                int(m_ts.group(4)),
                int(m_ts.group(5)),
                int(m_ts.group(6)),
            )
        except ValueError:
            pass
    dots = _extract_a103_dot_barcodes(body)
    if dots:
        out["barcode"] = dots[0]
        out["part_no"] = dots[0].split(".", 1)[0]
        if is_error:
            out["result"] = "FAIL"
        return out
    if is_error:
        out["result"] = "FAIL"
    return out


_GL_BARCODE_RE = re.compile(r"^GL-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+$", re.I)


def _looks_like_gl_barcode(s: str) -> bool:
    t = _strip_excel_text_marker(s or "").strip()
    return bool(_GL_BARCODE_RE.match(t))


def _meta_from_gl_paren_filename(name: str) -> dict[str, Any]:
    """A061/A131 机台常见：GL-2611150360-00149-A10(20261201-050351).xlsx"""
    out: dict[str, Any] = {}
    stem = Path((name or "").replace("\\", "/").split("/")[-1]).stem.strip()
    if not stem:
        return out
    m = re.match(r"^(.+?)\((20\d{6})-(\d{6})\)$", stem)
    if not m:
        return out
    bc = m.group(1).strip()
    if not (_looks_like_gl_barcode(bc) or (len(bc) >= 8 and "-" in bc)):
        return out
    out["barcode"] = bc
    try:
        out["tested_at"] = datetime.strptime(m.group(2) + m.group(3), "%Y%m%d%H%M%S")
    except ValueError:
        pass
    return out


def _meta_from_a061_filename(name: str) -> dict[str, Any]:
    """A061 文件名：20261110-095927 B14140405 2610290130-J_PASS.xls

    完整条码 =「料号 + 空格 + 序号-J」，如 B14140405 2610290130-J。
    亦兼容 A131：GL-…-PASS-YYYYMMDD-HHMMSS；A103：料号.S码.流水_时间；
    GL-…(YYYYMMDD-HHMMSS).xlsx；硕日 LM-…老化前/后(时间).xlsx。
    """
    lm_aging = _meta_from_lm_aging_filename(name)
    if lm_aging.get("barcode"):
        return lm_aging
    a131 = _meta_from_a131_filename(name)
    if a131.get("barcode"):
        return a131
    a103 = _meta_from_a103_filename(name)
    if a103.get("barcode"):
        return a103
    gl_paren = _meta_from_gl_paren_filename(name)
    if gl_paren.get("barcode"):
        return gl_paren
    out: dict[str, Any] = {}
    stem = Path((name or "").replace("\\", "/").split("/")[-1]).stem.strip()
    if not stem:
        return out
    m = re.match(
        r"^(20\d{6})-(\d{6})\s+(\S+)\s+(.+?)_(PASS|FAIL|FALL|NG|OK|STOP)$",
        stem,
        re.I,
    )
    if m:
        try:
            out["tested_at"] = datetime.strptime(
                m.group(1) + m.group(2), "%Y%m%d%H%M%S"
            )
        except ValueError:
            pass
        part = m.group(3).strip()
        sn = m.group(4).strip()
        out["part_no"] = part
        # 完整条码：料号 + 空格 + 序号（若文件名已带料号前缀则不重复拼）
        if part and sn and not sn.upper().startswith(part.upper()):
            out["barcode"] = f"{part} {sn}"
        else:
            out["barcode"] = sn or part
        out["result"] = _norm_result(m.group(5))
        return out
    # 宽松：… B14140405 2610290001-J_PASS
    m_full = re.search(
        r"(\S+)\s+(\S+?)_(PASS|FAIL|FALL|NG|OK|STOP)$",
        stem,
        re.I,
    )
    if m_full:
        part = m_full.group(1).strip()
        sn = m_full.group(2).strip()
        # 避开把日期段当料号（日期形如 20261110-095927）
        if not re.match(r"^20\d{6}-\d{6}$", part):
            out["part_no"] = part
            out["barcode"] = f"{part} {sn}" if part and sn else sn
            out["result"] = _norm_result(m_full.group(3))
            return out
    # 再兜底：仅序号_PASS
    m2 = re.search(
        r"([A-Za-z0-9][A-Za-z0-9._-]{4,62}?)_(PASS|FAIL|FALL|NG|OK|STOP)$",
        stem,
        re.I,
    )
    if m2:
        out["barcode"] = m2.group(1).strip()
        out["result"] = _norm_result(m2.group(2))
    return out

HEADER_KEYS = ("序号", "内容", "下限", "测量", "上限", "结果")

# 共享盘根下一级产品目录名（完整长名，如 FR01-2S-2.2BDRV1 V100）
_ATE_ROOT_MARKERS = ("ATE测试报告", "ate测试报告", "ATETEST")
_ATE_RESULT_DIRS = {"pass", "fail", "ng", "ok"}


def ate_source_folder(source_file: str | None) -> str | None:
    """从源文件完整路径取出产品文件夹完整名称（ATE测试报告下一级）。"""
    raw = (source_file or "").strip()
    if not raw:
        return None
    parts = [p for p in raw.replace("/", "\\").split("\\") if p]
    if not parts:
        return None
    for i, part in enumerate(parts):
        low = part.lower().replace(" ", "")
        if part in _ATE_ROOT_MARKERS or low in ("ate测试报告", "atetestreports", "atetestreport"):
            if i + 1 < len(parts):
                nxt = parts[i + 1]
                # 跳过误落在根下的日期/结果目录
                if nxt and nxt.lower() not in _ATE_RESULT_DIRS and "年" not in nxt:
                    return nxt
                if i + 2 < len(parts):
                    return parts[i + 2]
        if "ate" in low and ("报告" in part or "report" in low):
            if i + 1 < len(parts):
                return parts[i + 1]
    # 回退：…/<产品文件夹>/<年月>/<Pass|Fail>/<文件>
    body = parts[:-1]
    if body and body[-1].lower() in _ATE_RESULT_DIRS:
        body = body[:-1]
    if body and ("年" in body[-1] or re.match(r"^20\d{2}", body[-1])):
        body = body[:-1]
    return body[-1] if body else None


def _norm_result(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    # 欧力克斯 txt：通过/不通过；页脚 OK/NG
    if s in ("PASS", "OK", "合格", "通过", "PASSSED", "PASSED"):
        return "PASS"
    if s in ("FAIL", "FALL", "NG", "不合格", "失败", "不通过", "FAILLED", "FAILED", "STOP"):
        return "FAIL"
    if not s:
        return "UNKNOWN"
    return s


def _result_from_ate_path(*parts: str) -> Optional[str]:
    """A139 等机台：日期目录下 PASS/FAIL 分文件夹；只要在 FAIL 目录即不良。"""
    joined = "/".join((p or "").replace("\\", "/") for p in parts).lower()
    if not joined:
        return None
    # 路径段精确匹配，避免误伤文件名
    segs = [s for s in joined.split("/") if s]
    if "fail" in segs or "fall" in segs or "ng" in segs:
        return "FAIL"
    if "pass" in segs or "ok" in segs:
        return "PASS"
    return None


def _decode_ate_text(raw: bytes) -> str:
    b = bytes(raw or b"")
    # A103 INP 报告常见 UTF-16 LE（BOM FF FE）
    if b.startswith(b"\xff\xfe"):
        text = b.decode("utf-16-le", errors="replace")
    elif b.startswith(b"\xfe\xff"):
        text = b.decode("utf-16-be", errors="replace")
    else:
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030", "utf-16"):
            try:
                text = b.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not text:
            text = b.decode("gbk", errors="replace")
    # 去 UTF-16/UTF-8 BOM 字符，避免首行变成「\ufeff」单独一列
    return text.lstrip("\ufeff")


def _read_ate_table_rows(text: str) -> list[list[str]]:
    """按行切分；自动识别逗号 / 制表符分隔（A103 INP 为 TSV）。"""
    lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not lines:
        return []
    # 取前几行里制表符最多的做样本（跳过 BOM/空壳行）
    sample = max(lines[:8], key=lambda ln: ln.count("\t"))
    tab_n = sample.count("\t")
    comma_n = sample.count(",")
    delim = "\t" if tab_n >= 2 and tab_n >= comma_n else ","
    rows: list[list[str]] = []
    for line in lines:
        row = next(csv.reader([line], delimiter=delim))
        cells = [(c or "").strip().strip('"') for c in row]
        # 整行仍粘在一格时再按 tab 硬拆（极端兼容）
        if len(cells) == 1 and "\t" in cells[0] and delim == "\t":
            cells = [c.strip().strip('"') for c in cells[0].split("\t")]
        if cells and any(cells):
            rows.append(cells)
    return rows


def _ate_sync_key(rel_or_name: str) -> str:
    """ate_sync_files.filename 最长 256；过长则截断并附哈希。"""
    import hashlib

    s = (rel_or_name or "").replace("\\", "/").strip()
    if len(s) <= 240:
        return s
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]
    return s[:200] + "~" + h


def parse_ate_txt(
    stream: BinaryIO | bytes,
    *,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    """解析欧力克斯 ATE 文本报告（Pass/Fail 目录下 .txt）。

    行格式示例：
      序号:14;条码:99.05.0060.260700010;测试内容说明:...;测量值:...;下限值:...;上限值:...;结果:通过;
    页脚：
      测试结果:OK;测试人员:...;测试时间:20261010153044#1;型号:ATE100;
    """
    data = stream if isinstance(stream, (bytes, bytearray)) else stream.read()
    text = _decode_ate_text(bytes(data))
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 内容说明偶发换行，拼回完整「序号:/步骤:…」/「测试结果:…」记录
    _rec_prefixes = ("序号:", "步骤:", "测试结果:")
    lines: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith(_rec_prefixes) or not lines:
            lines.append(s)
        else:
            lines[-1] = lines[-1] + s

    items: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    for line in lines:
        parts = [p.strip() for p in line.split(";") if p.strip()]
        kv: dict[str, str] = {}
        for p in parts:
            if ":" not in p:
                continue
            k, v = p.split(":", 1)
            kv[k.strip()] = v.strip()
        if not kv:
            continue
        if "测试结果" in kv:
            meta["result"] = _norm_result(kv.get("测试结果"))
            if kv.get("测试人员"):
                meta["operator"] = kv["测试人员"]
            if kv.get("型号"):
                meta["program_name"] = kv["型号"]
            ts_raw = (kv.get("测试时间") or "").split("#", 1)[0].strip()
            if len(ts_raw) >= 14 and ts_raw[:14].isdigit():
                try:
                    meta["tested_at"] = datetime.strptime(ts_raw[:14], "%Y%m%d%H%M%S")
                    meta["ended_at"] = meta["tested_at"]
                except ValueError:
                    pass
            continue
        if "条码" in kv or "序号" in kv or "步骤" in kv:
            bc = (kv.get("条码") or "").strip()
            if bc:
                meta["barcode"] = bc
            items.append(
                {
                    "seq": kv.get("序号") or kv.get("步骤") or "",
                    "content": kv.get("测试内容说明")
                    or kv.get("测试项目说明")
                    or "",
                    "lo": kv.get("下限值", ""),
                    "meas": kv.get("测量值", ""),
                    "hi": kv.get("上限值", ""),
                    "result": _norm_result(kv.get("结果", "")),
                    "unit": kv.get("单位", ""),
                }
            )

    barcode = (meta.get("barcode") or "").strip()
    path_hint = (source_path or source_name or "").replace("/", "\\")
    if not barcode and source_name:
        m = re.match(
            r"^(.+?)-(\d{14})(?:#\d+)?\.txt$",
            Path(source_name).name,
            re.I,
        )
        if m:
            barcode = m.group(1).strip()
            meta["barcode"] = barcode
            if not meta.get("tested_at"):
                try:
                    meta["tested_at"] = datetime.strptime(m.group(2), "%Y%m%d%H%M%S")
                    meta["ended_at"] = meta["tested_at"]
                except ValueError:
                    pass

    if not barcode:
        raise ValueError(f"未解析到条码: {source_name or source_path or 'txt'}")

    result = meta.get("result") or "UNKNOWN"
    # 目录名 Pass/Fail 兜底
    path_parts = {p.lower() for p in Path(path_hint).parts} if path_hint else set()
    if result == "UNKNOWN":
        if "fail" in path_parts:
            result = "FAIL"
        elif "pass" in path_parts:
            result = "PASS"
    if result == "UNKNOWN" and items:
        if any(it.get("result") == "FAIL" for it in items):
            result = "FAIL"
        elif all(it.get("result") in ("PASS", "") for it in items):
            result = "PASS"

    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": meta.get("work_order_no") or "",
        "fixture_no": meta.get("fixture_no") or "",
        "part_no": meta.get("part_no") or "",
        "program_name": meta.get("program_name") or "",
        "operator": meta.get("operator") or "",
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "duration": meta.get("duration") or "",
        "tested_at": meta.get("tested_at") or meta.get("ended_at"),
        "items": items,
    }


def _parse_a103_csv_body(rows: list[list[str]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A103 CSV：首行交织摘要 + 后续步骤行。

    示例首行：0,单板,测试时间(单位:秒),203.00,总结果,PASS
    步骤行：31,Y,24V测试电阻,2249.0000,x<0||x>50,PASS
    """
    meta: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    if not rows:
        return meta, items

    r0 = [_cell_str(c).strip() for c in rows[0]]
    # 交织键值：标签在偶/奇位置旁
    for i, cell in enumerate(r0):
        if not cell:
            continue
        nxt = r0[i + 1] if i + 1 < len(r0) else ""
        if cell in ("总结果", "测试结论") and nxt:
            meta["result"] = _norm_result(nxt)
        elif cell in ("测试结果", "结果") and nxt and i == 0:
            # 交织首行偶发「结果,PASS」；避免和 INP 表头「测试结果」列名冲突
            meta["result"] = _norm_result(nxt)
        elif cell.startswith("测试时间(") or cell.startswith("测试时间（") or cell == "测试时间":
            # 「测试时间(单位:秒)」实为耗时；勿把「测试开始时间」误当耗时
            if nxt:
                meta["duration"] = nxt
        elif cell in ("单板", "板号", "条码", "序列号") and nxt and re.search(r"\d", nxt):
            if not meta.get("barcode"):
                meta["barcode"] = nxt

    # 交织格式强特征：总结果/单板/耗时括号；INP 表头含「设备条码」则不是交织
    if any(x == "设备条码" or x == "测试步骤名称" for x in r0):
        looks_a103 = False
    else:
        looks_a103 = bool(meta.get("result") or meta.get("duration")) or (
            len(r0) >= 5 and any(x in ("总结果", "单板") for x in r0)
        )
    if not looks_a103:
        return meta, items

    for row in rows[1:]:
        cells = [_cell_str(c).strip() for c in row]
        if len(cells) < 3:
            continue
        seq = cells[0]
        if not seq.isdigit():
            continue
        # seq, Y/N, content, meas, limit, result
        content = cells[2] if len(cells) > 2 else ""
        meas = cells[3] if len(cells) > 3 else ""
        limit = cells[4] if len(cells) > 4 else ""
        result_raw = cells[5] if len(cells) > 5 else (cells[-1] if cells else "")
        if not content and not meas and not result_raw:
            continue
        items.append(
            {
                "seq": seq,
                "content": content,
                "lo": "",
                "meas": meas,
                "hi": limit,
                "result": _norm_result(result_raw),
                "unit": "",
            }
        )
    return meta, items


def parse_ate_csv(
    stream: BinaryIO | bytes,
    *,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    """解析 A131 / A103 等 CSV 汇总报告。

    A131 表头示例：
      条码,测试结果,测试员,...
      行标,描述,最小值,实测值,最大值,...
    A103：
      0,单板,测试时间(单位:秒),203.00,总结果,PASS
      31,Y,24V测试电阻,2249,...PASS
    """
    data = stream if isinstance(stream, (bytes, bytearray)) else stream.read()
    text = _decode_ate_text(bytes(data))
    rows = _read_ate_table_rows(text)
    if not rows:
        raise ValueError(f"空 CSV: {source_name or source_path or 'csv'}")

    fname_meta = _meta_from_a061_filename(source_name or source_path or "")
    meta: dict[str, Any] = {}
    items: list[dict[str, Any]] = []

    # 优先识别 A103 交织摘要格式（逗号 CSV）
    a103_meta, a103_items = _parse_a103_csv_body(rows)
    if a103_items or (a103_meta and fname_meta.get("barcode")):
        meta.update({k: v for k, v in a103_meta.items() if v})
        items = a103_items

    # A131 / A103-INP：首行摘要表头 + 次行摘要值（含制表符「设备条码/测试结果」）
    if not items or not meta.get("barcode"):
        header0 = [(_cell_str(c) or "").strip() for c in rows[0]]
        summary_map: dict[str, int] = {}
        for i, h in enumerate(header0):
            key = LABEL_MAP.get(h)
            if key:
                summary_map[key] = i
        if summary_map and len(rows) >= 2:
            vals = rows[1]
            for key, idx in summary_map.items():
                raw = vals[idx] if idx < len(vals) else ""
                if key in ("started_at", "ended_at"):
                    meta[key] = _parse_dt(raw)
                elif key == "result":
                    meta[key] = _norm_result(raw)
                else:
                    meta[key] = _cell_str(raw)

        # 明细表头：行标/描述…（常在第 3 行，也可能在首行）
        detail_header_i: Optional[int] = None
        col_map: dict[str, int] = {}
        for i, row in enumerate(rows):
            row_maps: dict[str, int] = {}
            for cc, cell in enumerate(row):
                mk = _map_ate_detail_header(_cell_str(cell))
                if mk:
                    row_maps[mk] = cc
            # A103 INP 明细：以「测试步骤名称」行为准，结果列优先「是否测试通过」
            headers = [(_cell_str(c) or "").strip() for c in row]
            if "测试步骤名称" in headers:
                for cc, h in enumerate(headers):
                    if h == "测试步骤名称":
                        row_maps["content"] = cc
                    elif h == "测试步骤序号":
                        row_maps["seq"] = cc
                    elif h == "是否测试通过":
                        row_maps["result"] = cc
                    elif h == "测试结果":
                        row_maps["meas"] = cc
                    elif h == "最小值":
                        row_maps["lo"] = cc
                    elif h == "最大值":
                        row_maps["hi"] = cc
                detail_header_i = i
                col_map = row_maps
                break
            if row_maps.get("content") and (row_maps.get("seq") is not None or len(row_maps) >= 2):
                detail_header_i = i
                col_map = row_maps
                break

        if detail_header_i is not None and col_map.get("content") is not None and not items:
            for row in rows[detail_header_i + 1 :]:
                content = _cell_str(row[col_map["content"]]) if col_map["content"] < len(row) else ""
                seq = (
                    _cell_str(row[col_map["seq"]])
                    if col_map.get("seq") is not None and col_map["seq"] < len(row)
                    else ""
                )
                if not content and not seq:
                    continue
                if _map_ate_detail_header(content) == "content":
                    continue
                step_res = (
                    row[col_map["result"]]
                    if col_map.get("result") is not None and col_map["result"] < len(row)
                    else ""
                )
                # UnRun 未测步骤不计入明细噪音
                if str(step_res or "").strip().upper() in ("UNRUN", "未测", "SKIP"):
                    continue
                items.append(
                    {
                        "seq": seq,
                        "content": content,
                        "lo": _cell_str(row[col_map["lo"]])
                        if col_map.get("lo") is not None and col_map["lo"] < len(row)
                        else "",
                        "meas": _cell_str(row[col_map["meas"]])
                        if col_map.get("meas") is not None and col_map["meas"] < len(row)
                        else "",
                        "hi": _cell_str(row[col_map["hi"]])
                        if col_map.get("hi") is not None and col_map["hi"] < len(row)
                        else "",
                        "result": _norm_result(step_res),
                        "unit": "",
                    }
                )

    barcode = (meta.get("barcode") or fname_meta.get("barcode") or "").strip()
    if barcode:
        # 内容/文件名若已粘两遍，压成标准一段
        dots = _extract_a103_dot_barcodes(barcode)
        if dots:
            barcode = dots[0]
    if not barcode:
        # 正文单元格兜底
        for row in rows[:8]:
            for cell in row:
                dots = _extract_a103_dot_barcodes(_cell_str(cell))
                if dots:
                    barcode = dots[0]
                    break
            if barcode:
                break
    if not barcode:
        dots = _extract_a103_dot_barcodes(source_name or source_path or "")
        if dots:
            barcode = dots[0]
    if not barcode:
        raise ValueError(f"未解析到条码: {source_name or source_path or 'csv'}")

    if not meta.get("result") and fname_meta.get("result"):
        meta["result"] = fname_meta["result"]
    folder_result = _result_from_ate_path(source_path, source_name)
    if folder_result:
        meta["result"] = folder_result
    # Error_ 落盘默认不良（机台异常报告）
    if "error_" in Path((source_name or source_path or "").replace("\\", "/")).name.lower():
        if not meta.get("result") or str(meta.get("result") or "").upper() == "UNKNOWN":
            meta["result"] = "FAIL"

    tested_at = meta.get("ended_at") or fname_meta.get("tested_at")
    if isinstance(tested_at, str):
        tested_at = _parse_dt(tested_at)
    if not meta.get("ended_at") and tested_at:
        meta["ended_at"] = tested_at

    result = meta.get("result") or "UNKNOWN"
    part_no = (meta.get("part_no") or fname_meta.get("part_no") or "").strip()
    if not part_no and "." in barcode:
        part_no = barcode.split(".", 1)[0].strip()
    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": meta.get("work_order_no") or "",
        "fixture_no": meta.get("fixture_no") or "",
        "part_no": part_no,
        "program_name": meta.get("program_name") or "",
        "operator": meta.get("operator") or "",
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "duration": meta.get("duration") or "",
        "tested_at": tested_at or meta.get("ended_at") or meta.get("started_at"),
        "items": items,
    }


def parse_ate_file(
    stream: BinaryIO | bytes,
    *,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    name = (source_name or source_path or "").lower()
    if name.endswith(".txt"):
        parsed = parse_ate_txt(
            stream, source_name=source_name, source_path=source_path or source_name
        )
    elif name.endswith(".csv"):
        parsed = parse_ate_csv(
            stream, source_name=source_name, source_path=source_path or source_name
        )
    else:
        parsed = parse_ate_excel(
            stream, source_name=source_name, source_path=source_path or source_name
        )
    folder_result = _result_from_ate_path(source_path, source_name)
    if folder_result:
        parsed["result"] = folder_result
    return parsed


def _strip_excel_text_marker(s: str) -> str:
    """去掉机台 xlsx 常见的文本前缀撇号/弯引号（如 'JAZ…、'序列号）。"""
    t = (s or "").strip()
    while t and t[0] in "'\"`\u2018\u2019\u201c\u201d":
        t = t[1:].lstrip()
    return t


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return _strip_excel_text_marker(str(v))


def _parse_dt(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw
    s = _cell_str(raw)
    if not s:
        return None
    # A061：2026.11.10 14:55:40
    s2 = re.sub(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})", r"\1-\2-\3", s)
    for cand in (s2, s):
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M",
            "%Y-%m-%d",
        ):
            try:
                return datetime.strptime(cand[:19], fmt)
            except ValueError:
                continue
    return None


def _map_ate_detail_header(h: str) -> Optional[str]:
    """明细表头 → 字段名（兼容 A139 中文 / A061 中英混排）。

    机台真实表头常为「测试内容 Test content」这类中英双语，
    不能只做整串精确匹配。
    """
    raw = (h or "").strip()
    if not raw:
        return None
    # Excel 导出残留：_x000D_ / _x0009_ / 换行
    raw = (
        raw.replace("_x000D_", " ")
        .replace("_x0009_", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    s = raw.lower().replace(" ", "").replace("\t", "")
    # 中英混排时分别取两侧关键词
    has_cn = any("\u4e00" <= ch <= "\u9fff" for ch in raw)

    def _has(*keys: str) -> bool:
        for k in keys:
            kl = k.lower().replace(" ", "")
            if kl and kl in s:
                return True
            if k and k in raw:
                return True
        return False

    # 顺序很重要：先匹配更具体的，避免「序号」误伤「序列号」类标签
    # A139-NO 表头「测试项目|内容」：项目=大组，内容=步骤文案
    if _has("测试项目") or s in ("项目名", "测试项"):
        return "group"
    if _has("测试内容", "test content", "testcontent", "test item", "testitem") or s in (
        "内容",
        "content",
        "item",
    ):
        return "content"
    if _has("测试值", "test value", "testvalue", "测量值", "meas"):
        return "meas"
    if _has("下限", "lower limit", "lowerlimit") or s in ("min", "下限值"):
        return "lo"
    if _has("上限", "upper limit", "upperlimit") or s in ("max", "上限值"):
        return "hi"
    if _has("是否测试通过", "pass flag", "passflag") or s in ("是否通过", "通过与否"):
        return "result"
    if _has("测试结果", "test results", "testresults", "test result", "testresult") or s in (
        "结果",
        "result",
    ):
        return "result"
    if _has("测试条件", "test conditions", "testconditions") or s in ("条件", "condition"):
        return "cond"
    if _has("单位") or s == "unit":
        return "unit"
    # A103 INP：测试步骤名称=内容；测试步骤序号=seq（须先于笼统「测试步骤」）
    if _has("测试步骤名称", "step name", "stepname") or s in ("步骤名称",):
        return "content"
    if _has("测试步骤序号", "step no", "stepno", "step number") or s in ("步骤序号",):
        return "seq"
    # 步骤列优先于「序号 Serial number」整行误判；「Testing steps」= seq
    if _has("测试步骤", "testing steps", "testingsteps", "test step", "teststep") or s in (
        "步骤",
        "step",
    ):
        return "seq"
    # A131 CSV：行标 / 描述 / 最小值 / 实测值 / 最大值
    if s in ("行标", "行号", "行数") or _has("行标"):
        return "seq"
    if s in ("描述", "项目", "测试项") or _has("描述"):
        return "content"
    if s in ("最小值", "下限值") or _has("最小值"):
        return "lo"
    if s in ("实测值", "测量值") or _has("实测值"):
        return "meas"
    if s in ("最大值", "上限值") or _has("最大值"):
        return "hi"
    # 「序号 Serial numbe」：A061 第一列行号
    if s.startswith("序号") or s in ("序号",) or (has_cn and raw.strip().startswith("序号")):
        return "seq"
    if _has("测试时间", "test time", "testtime") or ("时间" in raw and "日期" not in raw):
        return "time"
    return None


def _apply_meta_field(
    meta: dict[str, Any],
    key: str,
    val: Any,
    *,
    part_hint: str = "",
    content_barcode_ref: Optional[list[str]] = None,
) -> None:
    """写入汇总字段；条码命中时回填 content_barcode_ref[0]。"""
    if key in ("started_at", "ended_at"):
        meta[key] = _parse_dt(val)
        return
    if key == "result":
        meta[key] = _norm_result(val)
        return
    if key == "barcode":
        bc = _normalize_a061_barcode(_cell_str(val), part_hint=part_hint)
        if bc:
            meta[key] = bc
            if content_barcode_ref is not None and (
                _looks_like_a061_full_barcode(bc) or _looks_like_lm_barcode(bc)
            ):
                content_barcode_ref[0] = bc
        return
    if key == "program_name":
        phase = _norm_aging_phase(val)
        meta[key] = phase or _cell_str(val)
        if phase:
            meta["aging_phase"] = phase
        return
    if key == "duration":
        raw = _cell_str(val)
        meta[key] = raw.split("\n", 1)[0].strip() if raw else ""
        # 硕日：用时格里常夹「2026/12/2 20:20:16」
        if not meta.get("ended_at"):
            dt = _parse_dt(raw)
            if dt:
                meta["ended_at"] = dt
        return
    meta[key] = _cell_str(val)


def _try_parse_columnar_summary(
    cell_value,
    *,
    max_row: int,
    max_col: int,
    part_hint: str = "",
) -> tuple[dict[str, Any], Optional[int], str]:
    """硕日整机表：第1行横排表头（条码|测试结果|…），第2行取值。

    旧逻辑把「条码」右侧「测试结果」当条码，会把表头字写进 barcode。
    命中返回 (meta, 表头行号, content_barcode)；未命中 meta 为空。
    """
    scan = min(int(max_row or 0), 20)
    for r in range(1, scan + 1):
        col_keys: dict[int, str] = {}
        for c in range(1, max_col + 1):
            lab = _cell_str(cell_value(r, c)).rstrip("：:").strip()
            if lab in LABEL_MAP:
                col_keys[c] = LABEL_MAP[lab]
        keys = set(col_keys.values())
        if "barcode" not in keys or "result" not in keys or len(col_keys) < 3:
            continue
        if r + 1 > int(max_row or 0):
            continue
        meta: dict[str, Any] = {}
        content_ref = [""]
        for c, key in col_keys.items():
            _apply_meta_field(
                meta,
                key,
                cell_value(r + 1, c),
                part_hint=part_hint,
                content_barcode_ref=content_ref,
            )
        # 横排表头行下一行必须有真实条码，否则不算命中
        bc = (meta.get("barcode") or content_ref[0] or "").strip()
        if not bc or bc in LABEL_MAP or bc in ("测试结果", "条码", "序列号"):
            continue
        return meta, r, content_ref[0] or bc
    return {}, None, ""


def _parse_ate_excel_matrix(
    cell_value,
    *,
    max_row: int,
    max_col: int,
    source_name: str = "",
    source_path: str = "",
) -> dict[str, Any]:
    """通用 Excel 矩阵解析（xlsx/xls 共用）。cell_value(r,c) 1-based。"""
    meta: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    header_row: Optional[int] = None
    col_map: dict[str, int] = {}
    max_col = min(max(int(max_col or 12), 9), 24)
    fname_meta = _meta_from_a061_filename(source_name or source_path or "")
    content_barcode = ""
    part_hint0 = (fname_meta.get("part_no") or "").strip()
    columnar_meta, columnar_hdr, columnar_bc = _try_parse_columnar_summary(
        cell_value, max_row=max_row, max_col=max_col, part_hint=part_hint0
    )
    if columnar_meta:
        meta.update(columnar_meta)
        if columnar_bc:
            content_barcode = columnar_bc
        # 明细表头通常紧挨汇总行之后（表头行+1=汇总，+2=明细表头）
    scan_rows = min(int(max_row or 0), 60)
    for r in range(1, scan_rows + 1):
        # 横排汇总表头行勿再按「标签|右侧值」误读
        if columnar_hdr and r == columnar_hdr:
            continue
        if columnar_hdr and r == columnar_hdr + 1:
            # 汇总数据行：可扫条码兜底，不再 LABEL_MAP
            for c in range(1, max_col + 1):
                label = _cell_str(cell_value(r, c))
                if not label:
                    continue
                if not content_barcode and (
                    _looks_like_a061_full_barcode(label) or _looks_like_lm_barcode(label)
                ):
                    content_barcode = _normalize_a061_barcode(label)
            continue
        for c in range(1, max_col + 1):
            label = _cell_str(cell_value(r, c))
            if not label:
                continue
            # A061：正文里整格就是「B14140405 2610290216-J」；硕日 LM-
            if not content_barcode and (
                _looks_like_a061_full_barcode(label) or _looks_like_lm_barcode(label)
            ):
                content_barcode = _normalize_a061_barcode(label)
            # 「工单号：」等带冒号标签仍要命中 LABEL_MAP
            label_key = label.rstrip("：:").strip()
            if label_key in LABEL_MAP or label in LABEL_MAP:
                val = cell_value(r, c + 1)
                # 合并单元格时值常在 label 右侧第 2 格（如 D=测试人员, F=JINGLI）
                if not _cell_str(val) and c + 2 <= max_col:
                    val2 = cell_value(r, c + 2)
                    if _cell_str(val2):
                        val = val2
                key = LABEL_MAP.get(label_key) or LABEL_MAP[label]
                content_ref = [content_barcode]
                _apply_meta_field(
                    meta,
                    key,
                    val,
                    part_hint=fname_meta.get("part_no") or "",
                    content_barcode_ref=content_ref,
                )
                content_barcode = content_ref[0] or content_barcode

            # 明细表头：A139「序号+内容」或 A061 Testing steps / Test content
            mapped = _map_ate_detail_header(label)
            if mapped and header_row is None:
                row_maps = {}
                for cc in range(1, max_col + 1):
                    hh = _cell_str(cell_value(r, cc))
                    mk = _map_ate_detail_header(hh)
                    if mk:
                        row_maps[mk] = cc
                # 有「内容/测试内容」或「测试项目」即可；步骤/测量/结果作辅助
                if (row_maps.get("content") or row_maps.get("group")) and len(row_maps) >= 2:
                    header_row = r
                    col_map = row_maps
                    break
        if header_row:
            break

    # 再扫一遍更深行（有的报告表头在 40 行后）
    if header_row is None:
        for r in range(1, min(int(max_row or 0), 120) + 1):
            row_maps = {}
            for cc in range(1, max_col + 1):
                hh = _cell_str(cell_value(r, cc))
                mk = _map_ate_detail_header(hh)
                if mk:
                    row_maps[mk] = cc
            if (row_maps.get("content") or row_maps.get("group")) and len(row_maps) >= 2:
                header_row = r
                col_map = row_maps
                break

    if header_row and (col_map.get("content") or col_map.get("group")):
        for r in range(header_row + 1, (int(max_row or header_row)) + 1):
            content = (
                _cell_str(cell_value(r, col_map["content"])) if col_map.get("content") else ""
            )
            group = (
                _cell_str(cell_value(r, col_map["group"])) if col_map.get("group") else ""
            )
            seq = _cell_str(cell_value(r, col_map["seq"])) if col_map.get("seq") else ""
            if not content and not group and not seq:
                continue
            # 跳过重复表头
            if _map_ate_detail_header(content) in ("content", "group"):
                continue
            if group and content and group != content:
                content_out = f"{group} · {content}"
            else:
                content_out = content or group
            meas = _cell_str(cell_value(r, col_map["meas"])) if col_map.get("meas") else ""
            # A131/A061 明细表：条码常在「内存数据截取」实测值
            if not content_barcode and _looks_like_gl_barcode(meas):
                content_barcode = meas.strip()
            elif (
                not content_barcode
                and ("内存数据截取" in content_out or "条码" in content_out or "序列号" in content_out)
                and meas
                and len(meas) >= 8
                and not meas.replace(".", "", 1).isdigit()
            ):
                content_barcode = meas.strip()
            items.append(
                {
                    "seq": seq,
                    "content": content_out,
                    "lo": _cell_str(cell_value(r, col_map["lo"])) if col_map.get("lo") else "",
                    "meas": meas,
                    "hi": _cell_str(cell_value(r, col_map["hi"])) if col_map.get("hi") else "",
                    "result": _norm_result(cell_value(r, col_map["result"]))
                    if col_map.get("result")
                    else "",
                    "unit": _cell_str(cell_value(r, col_map["unit"])) if col_map.get("unit") else "",
                }
            )

    # 条码优先级：正文完整码 > 文件名完整码 > 标签字段（拼料号）> 其它兜底
    barcode = ""
    part_hint = (meta.get("part_no") or fname_meta.get("part_no") or "").strip()
    fname_bc = (fname_meta.get("barcode") or "").strip()
    if content_barcode:
        barcode = content_barcode
    elif (
        _looks_like_a061_full_barcode(fname_bc)
        or _looks_like_gl_barcode(fname_bc)
        or _looks_like_lm_barcode(fname_bc)
    ):
        barcode = fname_bc
    elif meta.get("barcode"):
        barcode = _normalize_a061_barcode(str(meta.get("barcode")), part_hint=part_hint)
    elif fname_bc:
        barcode = fname_bc
    if not barcode and source_name:
        m = re.search(r"SN[_-]?([A-Za-z0-9]+)", source_name, re.I)
        if m:
            barcode = m.group(1)
    if not barcode and source_name:
        stem = Path(source_name).stem
        m2 = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9._-]{3,62}?)(?:_(?:PASS|FAIL|FALL|NG|OK|STOP))?$",
            stem,
            re.I,
        )
        if m2 and not re.search(r"^(test|report|sheet|book)", m2.group(1), re.I):
            barcode = m2.group(1).strip()
    barcode = _normalize_a061_barcode(barcode, part_hint=part_hint)
    # 仍是短序号时，强制用文件名完整码
    if (
        (not _looks_like_a061_full_barcode(barcode))
        and (not _looks_like_gl_barcode(barcode))
        and (not _looks_like_lm_barcode(barcode))
    ):
        if (
            _looks_like_a061_full_barcode(fname_bc)
            or _looks_like_gl_barcode(fname_bc)
            or _looks_like_lm_barcode(fname_bc)
        ):
            barcode = fname_bc
    if not barcode or barcode in LABEL_MAP:
        raise ValueError(f"未解析到序列号: {source_name or 'upload'}")
    meta["barcode"] = barcode
    if not part_hint:
        mpart = _A061_BARCODE_RE.search(barcode)
        if mpart:
            part_hint = mpart.group(1)
    if part_hint:
        meta["part_no"] = part_hint

    # 目录优先：.../FAIL/... 一律不良；其次文件名 PASS/FAIL/STOP
    folder_result = _result_from_ate_path(source_path, source_name)
    if folder_result:
        meta["result"] = folder_result
    elif not meta.get("result") and fname_meta.get("result"):
        meta["result"] = fname_meta["result"]
    elif not meta.get("result") and source_name:
        low = source_name.lower()
        if "_pass_" in low or low.endswith("_pass"):
            meta["result"] = "PASS"
        elif (
            "_fail_" in low
            or low.endswith("_fail")
            or "_fall_" in low
            or "_stop_" in low
            or low.endswith("_stop")
        ):
            meta["result"] = "FAIL"

    # 文件名日期：A061 20261110-095927 / A139 2026_11_09_15_55_20 / LM 老化(YYYYMMDDHHMMSS)
    if not meta.get("ended_at") and fname_meta.get("tested_at"):
        meta["ended_at"] = fname_meta["tested_at"]
    if isinstance(meta.get("ended_at"), str):
        meta["ended_at"] = _parse_dt(meta["ended_at"])
    if not meta.get("ended_at") and source_name:
        mdt = re.search(
            r"(20\d{2})[_-](\d{2})[_-](\d{2})[_-](\d{2})[_-](\d{2})[_-](\d{2})",
            source_name,
        )
        if mdt:
            try:
                meta["ended_at"] = datetime(
                    int(mdt.group(1)),
                    int(mdt.group(2)),
                    int(mdt.group(3)),
                    int(mdt.group(4)),
                    int(mdt.group(5)),
                    int(mdt.group(6)),
                )
            except ValueError:
                pass
        else:
            mdt2 = re.search(r"\((20\d{12})\)", source_name)
            if mdt2:
                try:
                    meta["ended_at"] = datetime.strptime(mdt2.group(1), "%Y%m%d%H%M%S")
                except ValueError:
                    pass

    if not meta.get("part_no") and fname_meta.get("part_no"):
        meta["part_no"] = fname_meta["part_no"]
    if not meta.get("part_no") and source_name:
        mpn = re.search(r"PN[_-]?([A-Za-z0-9]+)", source_name, re.I)
        if mpn:
            meta["part_no"] = mpn.group(1)

    # 老化前后：文件名优先，其次表内「测试工序」
    phase = _norm_aging_phase(
        meta.get("aging_phase")
        or meta.get("program_name")
        or fname_meta.get("aging_phase")
        or fname_meta.get("program_name")
        or ""
    )
    if phase:
        meta["aging_phase"] = phase
        meta["program_name"] = phase

    result = meta.get("result") or "UNKNOWN"
    tested_at = meta.get("ended_at") or meta.get("started_at")
    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": meta.get("work_order_no") or "",
        "fixture_no": meta.get("fixture_no") or "",
        "part_no": meta.get("part_no") or "",
        "program_name": meta.get("program_name") or "",
        "operator": meta.get("operator") or "",
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "duration": meta.get("duration") or "",
        "tested_at": tested_at,
        "aging_phase": phase,
        "items": items,
    }


def _parse_ate_excel_xls(
    data: bytes, *, source_name: str = "", source_path: str = ""
) -> dict[str, Any]:
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    sheet = book.sheet_by_index(0)

    def cell_value(r: int, c: int):
        if r < 1 or c < 1 or r > sheet.nrows or c > sheet.ncols:
            return None
        return sheet.cell_value(r - 1, c - 1)

    return _parse_ate_excel_matrix(
        cell_value,
        max_row=sheet.nrows,
        max_col=sheet.ncols,
        source_name=source_name,
        source_path=source_path,
    )


def _parse_ate_from_filename_only(
    *, source_name: str = "", source_path: str = ""
) -> dict[str, Any]:
    """Excel 打不开时，仅靠 A061/A139 文件名+目录入库。"""
    meta = _meta_from_a061_filename(source_name or source_path or "")
    barcode = (meta.get("barcode") or "").strip()
    if not barcode and source_name:
        m = re.search(r"SN[_-]?([A-Za-z0-9]+)", source_name, re.I)
        if m:
            barcode = m.group(1)
    if not barcode:
        raise ValueError(f"未解析到序列号: {source_name or 'upload'}")
    result = meta.get("result") or _result_from_ate_path(source_path, source_name) or "UNKNOWN"
    tested_at = meta.get("tested_at")
    return {
        "barcode": barcode,
        "result": result,
        "work_order_no": "",
        "fixture_no": "",
        "part_no": meta.get("part_no") or "",
        "program_name": "",
        "operator": "",
        "started_at": None,
        "ended_at": tested_at,
        "duration": "",
        "tested_at": tested_at,
        "items": [],
    }


def _is_ooxml_workbook(data: bytes, name: str) -> bool:
    n = (name or "").lower()
    if n.endswith(".xlsx") or n.endswith(".xlsm"):
        return True
    return bool(data) and data[:2] == b"PK"


def parse_ate_excel(
    stream: BinaryIO | bytes, *, source_name: str = "", source_path: str = ""
) -> dict[str, Any]:
    """解析单份 ATE Excel 测试报告（xlsx/xlsm/xls）。"""
    data = bytes(stream if isinstance(stream, (bytes, bytearray)) else stream.read())
    name = (source_name or source_path or "").lower()
    is_ooxml = _is_ooxml_workbook(data, name)
    is_xls = (not is_ooxml) and name.endswith(".xls")

    def _openpyxl_parse(*, data_only: bool) -> dict[str, Any]:
        # 禁止 read_only：WPS/部分机台 xlsx 的 dimension 常只写到表头行（如 A1:H8），
        # read_only 信 dimension → max_row 偏小，明细整表丢失（头信息仍在）。
        # ATE 单份通常几十 KB，普通模式可接受。
        wb = load_workbook(io.BytesIO(data), data_only=data_only, read_only=False)
        try:
            ws = wb.active

            def cell_value(r: int, c: int):
                return ws.cell(r, c).value

            return _parse_ate_excel_matrix(
                cell_value,
                max_row=ws.max_row or 0,
                max_col=ws.max_column or 12,
                source_name=source_name,
                source_path=source_path,
            )
        finally:
            wb.close()

    try:
        if is_xls:
            return _parse_ate_excel_xls(
                data, source_name=source_name, source_path=source_path
            )
        # xlsx/xlsm：只用 openpyxl；失败勿回退 xlrd（xlrd2 明确不支持 xlsx）
        last_err: Exception | None = None
        for data_only in (True, False):
            try:
                return _openpyxl_parse(data_only=data_only)
            except Exception as e:
                last_err = e
                continue
        if not is_ooxml:
            # 扩展名像 xlsx 但实际旧格式时才试 xlrd
            try:
                return _parse_ate_excel_xls(
                    data, source_name=source_name, source_path=source_path
                )
            except Exception as e:
                last_err = e
        if _meta_from_a061_filename(source_name or source_path or "").get("barcode"):
            logger.warning(
                "ATE Excel 解析失败，改用文件名入库 name=%s: %s",
                source_name,
                last_err,
            )
            return _parse_ate_from_filename_only(
                source_name=source_name, source_path=source_path
            )
        raise ValueError(
            f"xlsx 解析失败: {source_name or 'upload'}: {last_err}"
        ) from last_err
    except Exception as e:
        if _meta_from_a061_filename(source_name or source_path or "").get("barcode"):
            logger.warning(
                "ATE Excel 解析失败，改用文件名入库 name=%s: %s",
                source_name,
                e,
            )
            return _parse_ate_from_filename_only(
                source_name=source_name, source_path=source_path
            )
        raise


def _upsert_result(
    db: Session,
    parsed: dict[str, Any],
    *,
    machine_id: str,
    source_host: str,
    source_file: str,
) -> AteBoardResult:
    bc = (parsed["barcode"] or "").strip()
    phase = _norm_aging_phase(
        parsed.get("aging_phase") or parsed.get("program_name") or ""
    )
    # 阶段键：老化前/老化后各一行；无阶段用空串（与联合唯一 uq_ate_board_results_barcode_phase 对齐）
    if phase:
        phase_key = phase
        parsed = {**parsed, "program_name": phase, "aging_phase": phase}
    else:
        raw_prog = (parsed.get("program_name") or "").strip()
        # 非老化：仍按「板码 + 程序名」区分；程序名为空则归板级 ATE 行
        phase_key = raw_prog
        parsed = {**parsed, "program_name": phase_key, "aging_phase": ""}

    q = db.query(AteBoardResult).filter(AteBoardResult.barcode == bc)
    row = q.filter(AteBoardResult.program_name == phase_key).first()
    if not row and not phase and phase_key:
        # 兼容旧数据：program_name 曾为空，后补了程序名
        row = (
            q.filter(
                (AteBoardResult.program_name.is_(None)) | (AteBoardResult.program_name == "")
            )
            .order_by(AteBoardResult.id.desc())
            .first()
        )
    if not row:
        row = AteBoardResult(barcode=bc, program_name=phase_key or "")
        db.add(row)

    new_result = (parsed.get("result") or "UNKNOWN").strip().upper() or "UNKNOWN"
    new_tested = parsed.get("tested_at")
    old_tested = row.tested_at
    # 较新测试覆盖旧结果；同时间或无时间时 FAIL 目录不良优先保留
    take_new = True
    if old_tested and new_tested and new_tested < old_tested:
        take_new = False
    elif old_tested and new_tested and new_tested == old_tested:
        if (row.result or "").upper() == "FAIL" and new_result == "PASS":
            take_new = False
    elif old_tested and not new_tested:
        take_new = False
    new_items = parsed.get("items") or []
    try:
        old_items = json.loads(row.detail_json or "[]")
        if not isinstance(old_items, list):
            old_items = []
    except Exception:
        old_items = []
    if take_new:
        row.result = new_result
        if new_tested:
            row.tested_at = new_tested
        row.source_file = source_file or row.source_file
        # 有步骤才覆盖；空明细勿冲掉历史已解析步骤
        if new_items:
            row.detail_json = json.dumps(new_items, ensure_ascii=False)
        elif not old_items:
            row.detail_json = "[]"
    else:
        # 旧解析无明细、新解析有步骤时仍补上（改表头兼容后重放）
        if new_items and not old_items:
            row.detail_json = json.dumps(new_items, ensure_ascii=False)
            row.source_file = source_file or row.source_file
        if new_result == "FAIL" and (row.result or "").upper() != "FAIL":
            # 即使时间更旧，FAIL 文件夹仍记不良（用户规则）
            if _result_from_ate_path(source_file) == "FAIL":
                row.result = "FAIL"

    # txt 无工单/治具/耗时等时，不要冲掉已挂单或历史 Excel 字段
    if (parsed.get("work_order_no") or "").strip():
        row.work_order_no = (parsed.get("work_order_no") or "").strip()
    if (parsed.get("fixture_no") or "").strip():
        row.fixture_no = (parsed.get("fixture_no") or "").strip()
    if (parsed.get("part_no") or "").strip():
        row.part_no = (parsed.get("part_no") or "").strip()
    # 联合唯一依赖 program_name 非 NULL：阶段行固定老化前/后，其它行用程序名或空串
    row.program_name = phase_key or ""
    if (parsed.get("operator") or "").strip():
        row.operator = (parsed.get("operator") or "").strip()
    if parsed.get("started_at"):
        row.started_at = parsed.get("started_at")
    if parsed.get("ended_at"):
        row.ended_at = parsed.get("ended_at")
    if (parsed.get("duration") or "").strip():
        row.duration = (parsed.get("duration") or "").strip()
    row.machine_id = machine_id or row.machine_id
    row.source_host = source_host or row.source_host
    row.synced_at = datetime.utcnow()
    db.flush()
    return row


def rematch_ate_to_orders(db: Session, *, limit: int = 5000) -> dict[str, int]:
    """把 ATE 结果挂到采购单号 / 加工单号，并补料号（避免一单多机型串数）。

    权威顺序（用户规则）：
      1) 板码命中条码打印登记区间 → 直接用登记的 purchase_no + pcba 料号（覆盖机台工单）
      2) 无打印命中时，才用报告工单号 / 生产条码 / 唯一料号兜底

    机台 part_no（如 00004）只是客户端项目号，不是 PCBA 料号；
    只要条码命中打印登记区间，一律用登记的 pcba_code 覆盖 part_no。
    """
    from barcode_print_service import (
        extract_seq_from_barcode,
        normalize_barcode,
    )
    from models import BarcodeBindRange

    linked = 0
    via_print = 0
    part_filled = 0
    corrected = 0
    # 区间只查一次，避免每条 ATE 都全表扫描
    bind_rows = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.barcode_prefix != "")
        .order_by(BarcodeBindRange.id.desc())
        .limit(50000)
        .all()
    )

    def _find_br(barcode: str):
        bc = normalize_barcode(barcode)
        if not bc:
            return None
        hits = []
        for r in bind_rows:
            seq = extract_seq_from_barcode(bc, r.barcode_prefix, r.seq_width, r.seq_suffix)
            if seq is None:
                continue
            if r.seq_from <= seq <= r.seq_to:
                hits.append(r)
        if not hits:
            return None
        hits.sort(key=lambda x: (len(x.barcode_prefix or ""), x.id), reverse=True)
        return hits[0]

    def _fill_so_meta(purchase_no: str, part_code: str = "") -> tuple[str, str]:
        """按采购单(+料号)补客户/加工单。"""
        pn0 = (purchase_no or "").strip()
        if not pn0:
            return "", ""
        q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn0)
        pc = (part_code or "").strip()
        if pc:
            hit = (
                q.filter(SrmOrder.product_goods_no == pc)
                .order_by(SrmOrder.id.desc())
                .first()
            )
            if hit:
                return (hit.customer_id or "").strip(), (hit.workorder_no or "").strip()
        hit = q.order_by(SrmOrder.id.desc()).first()
        if hit:
            return (hit.customer_id or "").strip(), (hit.workorder_no or "").strip()
        return "", ""

    # 含已挂单记录：板码能对上打印区间时一律按打印纠正（工单错选不能压过编码）
    rows = (
        db.query(AteBoardResult)
        .filter(AteBoardResult.barcode.isnot(None), AteBoardResult.barcode != "")
        .order_by(AteBoardResult.id.desc())
        .limit(max(1, min(int(limit or 5000), 200000)))
        .all()
    )
    for row in rows:
        pn = (row.purchase_no or "").strip()
        cid = (row.customer_id or "").strip()
        mo_no = (row.mo_no or "").strip()
        part = (row.part_no or "").strip()
        laser_batch_id = row.laser_batch_id
        bc = (row.barcode or "").strip()
        wo = (row.work_order_no or "").strip()
        print_hit = False
        print_part = ""

        # ① 条码打印登记：唯一权威（覆盖机台工单/已挂错单）
        br = _find_br(bc) if bc else None
        if br:
            print_hit = True
            print_part = (br.pcba_code or "").strip() or (br.model_code or "").strip()
            # 打印 pcba 偶发中文品名时，尽量用条码前缀料号
            if print_part and not re.match(r"^[A-Za-z0-9._\-]+$", print_part):
                head = bc.split(".", 1)[0].strip() if "." in bc else ""
                if head:
                    print_part = head
            if print_part:
                part = print_part
            print_pn = (br.purchase_no or "").strip()
            order_hint = (br.order_no or "").strip()
            if br.laser_batch_id:
                laser_batch_id = br.laser_batch_id
            if not print_pn and order_hint:
                so = (
                    db.query(SrmOrder)
                    .filter(
                        (SrmOrder.purchase_no == order_hint)
                        | (SrmOrder.workorder_no == order_hint)
                    )
                    .order_by(SrmOrder.id.desc())
                    .first()
                )
                if so:
                    print_pn = (so.purchase_no or "").strip()
                else:
                    print_pn = order_hint
            if print_pn:
                if pn and pn != print_pn:
                    corrected += 1
                pn = print_pn
                via_print += 1
                so_cid, so_mo = _fill_so_meta(pn, part)
                cid = so_cid or cid or "barcode_print"
                # 打印命中后加工单跟本单本料，不跟机台错选工单
                if so_mo:
                    mo_no = so_mo

        # ② 无打印命中：才用工单 / 生产条码 / 唯一料号兜底
        if not print_hit and not pn and wo:
            so = (
                db.query(SrmOrder)
                .filter((SrmOrder.purchase_no == wo) | (SrmOrder.workorder_no == wo))
                .order_by(SrmOrder.id.desc())
                .first()
            )
            if so:
                pn = (so.purchase_no or "").strip()
                cid = (so.customer_id or "").strip() or cid
                mo_no = (so.workorder_no or "").strip() or mo_no

        if not print_hit and not pn:
            pbc = db.query(ProductionBarcode).filter(ProductionBarcode.barcode == bc).first()
            if pbc:
                mo = db.query(ProductionOrder).filter(ProductionOrder.id == pbc.mo_id).first()
                if mo:
                    mo_no = mo.mo_no or mo_no
                    pn = (mo.source_so_no or mo.mo_no or "").strip()
                    if not part:
                        part = (mo.material_code or "").strip() or part
                    progress = (
                        db.query(SrmOrder)
                        .filter(SrmOrder.workorder_no == mo.mo_no)
                        .order_by(SrmOrder.id.desc())
                        .first()
                    )
                    if progress:
                        pn = (progress.purchase_no or pn).strip()
                        cid = (progress.customer_id or "").strip() or cid

        if not print_hit and not pn and part:
            concrete_wo = (wo or mo_no or "").strip()
            steal_ok = True
            if concrete_wo and concrete_wo.upper().startswith("MO"):
                steal_ok = False
            elif concrete_wo and len(concrete_wo) >= 6:
                hit = (
                    db.query(SrmOrder.id)
                    .filter(
                        (SrmOrder.purchase_no == concrete_wo)
                        | (SrmOrder.workorder_no == concrete_wo)
                    )
                    .limit(1)
                    .first()
                )
                if not hit:
                    steal_ok = False
            if steal_ok:
                cands = (
                    db.query(SrmOrder)
                    .filter(SrmOrder.product_goods_no == part, SrmOrder.is_completed == False)  # noqa: E712
                    .order_by(SrmOrder.id.desc())
                    .limit(3)
                    .all()
                )
                if len(cands) == 1:
                    pn = (cands[0].purchase_no or "").strip()
                    cid = (cands[0].customer_id or "").strip() or cid
                    mo_no = (cands[0].workorder_no or "").strip() or mo_no

        changed = False
        if pn and pn != (row.purchase_no or "").strip():
            row.purchase_no = pn
            changed = True
        if cid and cid != (row.customer_id or "").strip():
            row.customer_id = cid
            changed = True
        if mo_no and mo_no != (row.mo_no or "").strip():
            row.mo_no = mo_no
            changed = True
        if part and part != (row.part_no or "").strip():
            row.part_no = part
            part_filled += 1
            changed = True
        # 工单号展示：打印命中后跟加工单/采购单；勿保留机台错选 MO
        wo_display = (mo_no or pn or "").strip()
        if wo_display and wo_display != (row.work_order_no or "").strip():
            row.work_order_no = wo_display
            changed = True
        if laser_batch_id and laser_batch_id != row.laser_batch_id:
            row.laser_batch_id = laser_batch_id
            changed = True
        if bc and hasattr(row, "line_key"):
            try:
                from order_barcode_lookup import enrich_row_sales_line

                before_lk = (getattr(row, "line_key", None) or "").strip()
                enrich_row_sales_line(db, row, bc)
                after_lk = (getattr(row, "line_key", None) or "").strip()
                if after_lk and after_lk != before_lk:
                    changed = True
                if (row.purchase_no or "").strip():
                    pn = (row.purchase_no or "").strip() or pn
            except Exception:
                pass
        if changed and pn:
            linked += 1
    db.flush()
    return {
        "linked": linked,
        "via_barcode_print": via_print,
        "part_filled": part_filled,
        "corrected_from_wrong_po": corrected,
        "scanned": len(rows),
    }


def _mark_sync_file(
    db: Session,
    *,
    machine_id: str,
    filename: str,
    mtime: Optional[float],
    size: Optional[int],
    row_count: int,
) -> None:
    rec = (
        db.query(AteSyncFile)
        .filter(AteSyncFile.machine_id == machine_id, AteSyncFile.filename == filename)
        .first()
    )
    if not rec:
        rec = AteSyncFile(machine_id=machine_id, filename=filename)
        db.add(rec)
    rec.file_mtime = mtime
    rec.file_size = size
    rec.row_count = row_count
    rec.processed_at = datetime.utcnow()
    db.flush()


def _already_synced(db: Session, machine_id: str, filename: str, mtime: Optional[float], size: Optional[int]) -> bool:
    rec = (
        db.query(AteSyncFile)
        .filter(AteSyncFile.machine_id == machine_id, AteSyncFile.filename == filename)
        .first()
    )
    if not rec:
        return False
    if mtime is not None and rec.file_mtime and abs(float(rec.file_mtime) - float(mtime)) > 1:
        return False
    if size is not None and rec.file_size and int(rec.file_size) != int(size):
        return False
    return True


_ATE_SUFFIXES = (".xlsx", ".xlsm", ".xls", ".txt", ".csv")
_WATERMARK_PATH = Path(__file__).resolve().parent / "data" / "ate_sync_watermark.json"


def _load_synced_index(db: Session, machine_id: str) -> dict[str, tuple[Optional[float], Optional[int]]]:
    """一次载入已处理文件索引，避免逐文件查库。"""
    rows = (
        db.query(AteSyncFile.filename, AteSyncFile.file_mtime, AteSyncFile.file_size)
        .filter(AteSyncFile.machine_id == machine_id)
        .all()
    )
    out: dict[str, tuple[Optional[float], Optional[int]]] = {}
    for name, mtime, size in rows:
        out[str(name)] = (mtime, size)
    return out


def _index_hit(
    index: dict[str, tuple[Optional[float], Optional[int]]],
    filename: str,
    mtime: Optional[float],
    size: Optional[int],
) -> bool:
    prev = index.get(filename)
    if not prev:
        return False
    pm, ps = prev
    if mtime is not None and pm is not None and abs(float(pm) - float(mtime)) > 1:
        return False
    if size is not None and ps is not None and int(ps) != int(size):
        return False
    return True


def _read_watermark(machine_id: str) -> float:
    try:
        if not _WATERMARK_PATH.exists():
            return 0.0
        data = json.loads(_WATERMARK_PATH.read_text(encoding="utf-8"))
        return float((data.get(machine_id) or {}).get("mtime") or 0)
    except Exception:
        return 0.0


def _write_watermark(machine_id: str, mtime: float) -> None:
    try:
        _WATERMARK_PATH.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {}
        if _WATERMARK_PATH.exists():
            try:
                data = json.loads(_WATERMARK_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        prev = float((data.get(machine_id) or {}).get("mtime") or 0)
        data[machine_id] = {"mtime": max(prev, float(mtime)), "updated_at": datetime.now().isoformat(timespec="seconds")}
        _WATERMARK_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("ATE watermark 写入失败: %s", e)


def _collect_local_ate_candidates(
    root: Path,
    *,
    synced_index: dict[str, tuple[Optional[float], Optional[int]]],
    lookback_days: int,
    watermark_mtime: float,
    overlap_hours: int,
) -> list[tuple[Path, str, float, int]]:
    """scandir 快扫：跳过索引命中；水位以下且已处理的不再进候选。"""
    if not root.exists():
        return []
    cutoff_ts = (datetime.now() - timedelta(days=max(1, lookback_days))).timestamp()
    overlap = max(0, int(overlap_hours)) * 3600
    floor_ts = max(0.0, float(watermark_mtime) - overlap) if watermark_mtime > 0 else 0.0
    out: list[tuple[Path, str, float, int]] = []
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for ent in it:
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            stack.append(Path(ent.path))
                            continue
                        if not ent.is_file(follow_symlinks=False):
                            continue
                        name = ent.name
                        if name.startswith("~$"):
                            continue
                        low = name.lower()
                        if not low.endswith(_ATE_SUFFIXES):
                            continue
                        st = ent.stat(follow_symlinks=False)
                        mtime = float(st.st_mtime)
                        size = int(st.st_size)
                        if mtime < cutoff_ts:
                            continue
                        p = Path(ent.path)
                        try:
                            rel = str(p.relative_to(root))
                        except ValueError:
                            rel = name
                        sync_name = _ate_sync_key(rel)
                        if _index_hit(synced_index, sync_name, mtime, size):
                            # 已处理且落在水位之下：可安心跳过
                            continue
                        # 未处理但很旧：仍要收（追积压）；已处理变更的也会进来
                        if floor_ts and mtime < floor_ts and sync_name in synced_index:
                            continue
                        out.append((p, sync_name, mtime, size))
                    except OSError:
                        continue
        except OSError as e:
            logger.warning("ATE 扫目录失败 %s: %s", cur, e)
    out.sort(key=lambda x: x[2], reverse=True)
    return out


def _sync_local_dir(
    db: Session,
    root: Path,
    *,
    machine_id: str,
    source_host: str,
    max_files: int,
    lookback_days: int,
    overlap_hours: int = 48,
) -> dict[str, int]:
    synced_index = _load_synced_index(db, machine_id)
    watermark = _read_watermark(machine_id)
    candidates = _collect_local_ate_candidates(
        root,
        synced_index=synced_index,
        lookback_days=lookback_days,
        watermark_mtime=watermark,
        overlap_hours=overlap_hours,
    )
    scanned = upserted = skipped = errors = 0
    max_seen_mtime = watermark
    for p, sync_name, mtime, size in candidates:
        if max_files and scanned >= max_files:
            break
        scanned += 1
        max_seen_mtime = max(max_seen_mtime, mtime)
        if _index_hit(synced_index, sync_name, mtime, size):
            skipped += 1
            continue
        try:
            parsed = parse_ate_file(
                p.read_bytes(),
                source_name=p.name,
                source_path=str(p),
            )
            _upsert_result(
                db,
                parsed,
                machine_id=machine_id,
                source_host=source_host,
                source_file=str(p),
            )
            _mark_sync_file(
                db,
                machine_id=machine_id,
                filename=sync_name,
                mtime=mtime,
                size=size,
                row_count=len(parsed.get("items") or []),
            )
            synced_index[sync_name] = (mtime, size)
            upserted += 1
            if upserted % 200 == 0:
                db.commit()
        except Exception as e:
            errors += 1
            logger.warning("ATE 解析失败 %s: %s", p, e)
    if max_seen_mtime > watermark:
        _write_watermark(machine_id, max_seen_mtime)
    return {
        "scanned": scanned,
        "upserted": upserted,
        "skipped": skipped,
        "errors": errors,
        "candidates": len(candidates),
        "indexed": len(synced_index),
    }


def _sync_smb_machine(
    db: Session,
    machine: dict,
    *,
    username: str,
    password: str,
    max_files: int,
    lookback_days: int,
) -> dict[str, Any]:
    from smbclient import listdir, open_file, register_session, reset_connection_cache, stat, walk

    host = (machine.get("host") or "").strip()
    mid = (machine.get("id") or host or "ate").strip()
    share = (machine.get("share") or "D$").strip().strip("\\/")
    subpath = (machine.get("subpath") or "").strip().strip("\\/")
    if not host or host.upper() in ("ATE-HOST", "AOI-HOST", "ICT-HOST"):
        return {"machine_id": mid, "ok": False, "error": "host 未配置或仍为占位"}

    user = (machine.get("username") or username or "").strip()
    pwd = machine.get("password") if machine.get("password") is not None else password
    try:
        if user:
            register_session(host, username=user, password=pwd or "", connection_timeout=15)
        root = rf"\\{host}\{share}"
        if subpath:
            root = root + "\\" + subpath.replace("/", "\\")
        cutoff = datetime.now() - timedelta(days=max(1, lookback_days))
        candidates: list[tuple[str, float, int]] = []
        try:
            walker = walk(root)
        except Exception:
            # 非递归：仅当前目录
            names = listdir(root)
            walker = [(root, [], names)]
        for dirpath, _dirs, files in walker:
            for name in files:
                low = name.lower()
                if not low.endswith(_ATE_SUFFIXES) or name.startswith("~$"):
                    continue
                full = f"{dirpath}\\{name}" if not dirpath.endswith("\\") else f"{dirpath}{name}"
                try:
                    st = stat(full)
                    mtime = float(getattr(st, "st_mtime", 0) or 0)
                    size = int(getattr(st, "st_size", 0) or 0)
                    if datetime.fromtimestamp(mtime) < cutoff:
                        continue
                    candidates.append((full, mtime, size))
                except Exception:
                    continue
        candidates.sort(key=lambda x: x[1], reverse=True)
        scanned = upserted = skipped = errors = 0
        for full, mtime, size in candidates:
            if max_files and scanned >= max_files:
                break
            scanned += 1
            fname = full.rsplit("\\", 1)[-1]
            rel = full
            if full.lower().startswith(root.lower()):
                rel = full[len(root) :].lstrip("\\/")
            sync_name = _ate_sync_key(rel or fname)
            if _already_synced(db, mid, sync_name, mtime, size):
                skipped += 1
                continue
            try:
                with open_file(full, mode="rb") as f:
                    raw = f.read()
                parsed = parse_ate_file(raw, source_name=fname, source_path=full)
                _upsert_result(
                    db,
                    parsed,
                    machine_id=mid,
                    source_host=host,
                    source_file=full,
                )
                _mark_sync_file(
                    db,
                    machine_id=mid,
                    filename=sync_name,
                    mtime=mtime,
                    size=size,
                    row_count=len(parsed.get("items") or []),
                )
                upserted += 1
            except Exception as e:
                errors += 1
                logger.warning("ATE SMB 解析失败 %s: %s", full, e)
        return {
            "machine_id": mid,
            "ok": True,
            "scanned": scanned,
            "upserted": upserted,
            "skipped": skipped,
            "errors": errors,
            "root": root,
        }
    except Exception as e:
        logger.exception("ATE SMB 同步失败 host=%s", host)
        return {"machine_id": mid, "ok": False, "error": str(e)}
    finally:
        try:
            reset_connection_cache()
        except Exception:
            pass


def _ate_source_mode(entry: dict[str, Any] | str, *, default_pull_customers: set[str] | None = None) -> str:
    """解析 ATE 数据源模式：push=机台直推，pull=抓取共享盘。

    - 显式 mode / ingest 优先
    - A061/A139/A131 默认 push（除非显式 pull）
    - 有 local_path/path 的默认 pull
    """
    _ = default_pull_customers
    if isinstance(entry, str):
        return "pull" if (entry or "").strip() else "push"
    mode = (entry.get("mode") or entry.get("ingest") or "").strip().lower()
    if mode in ("push", "direct"):
        return "push"
    if mode in ("pull", "share", "local", "smb"):
        return "pull"
    cust = (entry.get("customer") or "").strip().upper()
    if cust in ("A061", "A139", "A131"):
        return "push"
    if (entry.get("local_path") or entry.get("path") or "").strip():
        return "pull"
    # 仅配了 SMB 主机、未标明 push 客户 → 仍按抓取
    if (entry.get("host") or "").strip():
        return "pull"
    return "push"


def sync_ate_from_shares(db: Session, *, force_all: bool = False) -> dict[str, Any]:
    """定时/手工抓取：仅处理 mode=pull 的共享源；push 客户走机台直推，不在此扫盘。"""
    cfg = load_config().get("ate") or {}
    username = (cfg.get("username") or "").strip()
    password = cfg.get("password") or ""
    max_files = int(cfg.get("max_files_per_sync") or 0)
    if force_all:
        max_files = 0
    lookback = int(cfg.get("lookback_days") or 60)
    overlap_hours = int(cfg.get("mtime_overlap_hours") or 48)
    machines = cfg.get("machines") or []
    results = []
    skipped_push = []
    total = {"scanned": 0, "upserted": 0, "skipped": 0, "errors": 0}

    # 本机/映射盘路径：仅 pull（兼容旧配置纯字符串路径）
    for lp in cfg.get("local_paths") or []:
        if isinstance(lp, dict):
            if _ate_source_mode(lp) != "pull":
                skipped_push.append({"id": lp.get("id") or lp.get("path"), "mode": "push", "reason": "local_paths"})
                continue
            path = (lp.get("path") or lp.get("local_path") or "").strip()
            mid = (lp.get("id") or "ate-local").strip() or "ate-local"
        else:
            path = str(lp or "").strip()
            mid = "ate-local"
        if not path:
            continue
        root = Path(path)
        r = _sync_local_dir(
            db,
            root,
            machine_id=mid[:32],
            source_host="local",
            max_files=max_files,
            lookback_days=lookback,
            overlap_hours=overlap_hours,
        )
        results.append({"path": str(root), "ok": root.exists(), "mode": "pull", **r, "machine_id": mid})
        for k in total:
            total[k] += int(r.get(k) or 0)

    for m in machines:
        if not isinstance(m, dict):
            continue
        mid = (m.get("id") or m.get("customer") or "ate").strip()
        mode = _ate_source_mode(m)
        if mode != "pull":
            skipped_push.append(
                {
                    "machine_id": mid,
                    "customer": m.get("customer") or "",
                    "mode": "push",
                    "reason": "timed_sync_skips_push",
                }
            )
            continue
        # 机台级 local_path
        lp = (m.get("local_path") or "").strip()
        if lp:
            root = Path(lp)
            r = _sync_local_dir(
                db,
                root,
                machine_id=mid[:32],
                source_host=(m.get("host") or m.get("computer_name") or "local"),
                max_files=max_files,
                lookback_days=lookback,
                overlap_hours=overlap_hours,
            )
            results.append(
                {
                    "path": str(root),
                    "ok": root.exists(),
                    "mode": "pull",
                    **r,
                    "machine_id": mid,
                    "customer": m.get("customer") or "",
                }
            )
            for k in total:
                total[k] += int(r.get(k) or 0)
            continue
        # pull 且无本地路径：尝试 SMB（其它客户机台共享）
        if not (m.get("host") or "").strip():
            results.append(
                {
                    "machine_id": mid,
                    "mode": "pull",
                    "ok": False,
                    "error": "pull 源未配置 local_path/host",
                    "customer": m.get("customer") or "",
                }
            )
            continue
        r = _sync_smb_machine(
            db,
            m,
            username=username,
            password=password,
            max_files=max_files,
            lookback_days=lookback,
        )
        r = {**r, "mode": "pull", "customer": m.get("customer") or ""}
        results.append(r)
        for k in total:
            total[k] += int(r.get(k) or 0)

    rematch = rematch_ate_to_orders(db)
    return {
        "machines": results,
        "skipped_push": skipped_push,
        "totals": total,
        "rematch": rematch,
    }


def ingest_ate_upload(
    db: Session,
    raw: bytes,
    *,
    filename: str,
    user: str = "",
) -> dict[str, Any]:
    parsed = parse_ate_file(raw, source_name=filename, source_path=filename)
    row = _upsert_result(
        db,
        parsed,
        machine_id="upload",
        source_host="upload",
        source_file=filename,
    )
    _mark_sync_file(
        db,
        machine_id="upload",
        filename=filename,
        mtime=None,
        size=len(raw),
        row_count=len(parsed.get("items") or []),
    )
    rematch_ate_to_orders(db)
    db.refresh(row)
    return {
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "purchase_no": row.purchase_no,
        "uploaded_by": user,
    }


def _ate_push_cache_root() -> Path:
    return Path(__file__).resolve().parent / "data" / "ate_push_cache"


def _cache_ate_push_file(machine_id: str, rel_path: str, raw: bytes) -> None:
    """缓存机台直推原文，便于改解析后重放。"""
    try:
        base = _ate_push_cache_root()
        mid = re.sub(r"[^\w.\-]+", "_", (machine_id or "machine").strip())[:64] or "machine"
        rel = (rel_path or "ate.bin").replace("\\", "/").lstrip("/")
        dest = base / mid / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
    except Exception as e:
        logger.debug("ATE push cache skip: %s", e)


def _resolve_cached_ate_file(
    machine_id: str | None,
    source_file: str | None,
    *,
    fuzzy: bool = False,
) -> Optional[Path]:
    """按 machine_id + 相对 source_file 定位 push 缓存原文。"""
    rel = (source_file or "").replace("\\", "/").strip().lstrip("/")
    if not rel:
        return None
    base = _ate_push_cache_root()
    mid = re.sub(r"[^\w.\-]+", "_", (machine_id or "").strip())[:64]
    candidates: list[Path] = []
    if mid:
        candidates.append(base / mid / rel)
        candidates.append(base / mid / Path(rel).name)
    if fuzzy:
        name = Path(rel).name
        if name and base.exists():
            for p in base.rglob(name):
                candidates.append(p)
                if len(candidates) > 12:
                    break
    for p in candidates:
        try:
            if p.is_file() and p.stat().st_size > 0:
                return p
        except OSError:
            continue
    return None


def _detail_items_empty(detail_json: str | None) -> bool:
    raw = (detail_json or "").strip()
    if not raw or raw in ("[]", "null", "None"):
        return True
    try:
        data = json.loads(raw)
        return not (isinstance(data, list) and len(data) > 0)
    except Exception:
        return True


def repair_ate_row_detail_from_cache(
    db: Session,
    row: AteBoardResult,
    *,
    fuzzy: bool = True,
) -> bool:
    """对无明细的行，用 push 缓存重解析并写回 detail_json。成功返回 True。"""
    if not row or not _detail_items_empty(row.detail_json):
        return False
    path = _resolve_cached_ate_file(row.machine_id, row.source_file, fuzzy=fuzzy)
    if not path:
        return False
    try:
        raw = path.read_bytes()
        parsed = parse_ate_file(
            raw,
            source_name=path.name,
            source_path=row.source_file or str(path),
        )
    except Exception as e:
        logger.warning(
            "ATE 明细重解析失败 id=%s file=%s: %s",
            getattr(row, "id", None),
            path,
            e,
        )
        return False
    items = parsed.get("items") or []
    if not items:
        return False
    row.detail_json = json.dumps(items, ensure_ascii=False)
    # 顺带补空头字段（不覆盖已有）
    if not (row.program_name or "").strip() and (parsed.get("program_name") or "").strip():
        row.program_name = (parsed.get("program_name") or "").strip()
    if not (row.operator or "").strip() and (parsed.get("operator") or "").strip():
        row.operator = (parsed.get("operator") or "").strip()
    if not row.started_at and parsed.get("started_at"):
        row.started_at = parsed.get("started_at")
    if not row.ended_at and parsed.get("ended_at"):
        row.ended_at = parsed.get("ended_at")
    if not (row.duration or "").strip() and (parsed.get("duration") or "").strip():
        row.duration = (parsed.get("duration") or "").strip()
    db.flush()
    return True


def repair_empty_ate_details_from_cache(
    db: Session,
    *,
    limit: int = 5000,
    machine_id: str = "",
) -> dict[str, Any]:
    """批量：空 detail_json 且缓存仍在的报告 → 重解析补明细。"""
    from sqlalchemy import or_

    lim = max(1, min(int(limit or 5000), 50000))
    q = db.query(AteBoardResult).filter(
        or_(
            AteBoardResult.detail_json.is_(None),
            AteBoardResult.detail_json == "",
            AteBoardResult.detail_json == "[]",
        )
    )
    mid = (machine_id or "").strip()
    if mid:
        q = q.filter(AteBoardResult.machine_id == mid)
    q = q.order_by(AteBoardResult.id.desc()).limit(lim)

    scanned = 0
    repaired = 0
    skipped_no_cache = 0
    skipped_still_empty = 0
    for row in q.all():
        scanned += 1
        path = _resolve_cached_ate_file(row.machine_id, row.source_file, fuzzy=False)
        if not path:
            skipped_no_cache += 1
            continue
        if repair_ate_row_detail_from_cache(db, row, fuzzy=False):
            repaired += 1
        else:
            skipped_still_empty += 1
        if repaired and repaired % 200 == 0:
            db.commit()
    db.flush()
    return {
        "scanned_empty": scanned,
        "repaired": repaired,
        "skipped_no_cache": skipped_no_cache,
        "skipped_still_empty": skipped_still_empty,
        "limit": lim,
        "machine_id": mid or None,
    }


_ATE_PUSH_REMATCH_TS = 0.0
_ATE_PUSH_REMATCH_MIN_INTERVAL_SEC = 15.0


def ingest_ate_machine_push(
    db: Session,
    raw: bytes,
    *,
    filename: str,
    machine_id: str,
    rel_path: str = "",
    file_mtime: Optional[float] = None,
) -> dict[str, Any]:
    """机台直推：解析入库并轻量挂单（不扫共享）。"""
    import time as _time

    global _ATE_PUSH_REMATCH_TS
    mid = (machine_id or "machine").strip()[:64] or "machine"
    fname = (filename or "ate.bin").strip() or "ate.bin"
    rel = (rel_path or fname).replace("\\", "/").strip() or fname
    sync_name = _ate_sync_key(f"{mid}/{rel}")
    _cache_ate_push_file(mid, rel, raw)
    parsed = parse_ate_file(raw, source_name=fname, source_path=rel)
    # 字段长度兜底，避免机台大批量推送时撞库列宽直接 500
    bc = (parsed.get("barcode") or "").strip()
    if len(bc) > 64:
        parsed["barcode"] = bc[:64]
    row = _upsert_result(
        db,
        parsed,
        machine_id=mid,
        source_host=mid[:64],
        source_file=rel[:512],
    )
    _mark_sync_file(
        db,
        # ate_sync_files.machine_id 历史列为 32
        machine_id=mid[:32],
        filename=sync_name,
        mtime=file_mtime,
        size=len(raw),
        row_count=len(parsed.get("items") or []),
    )
    # 机台直推：入库优先；挂单节流（多机并发时每文件 rematch 会把 API worker 打满，连累工位页刷新）
    rematch: dict[str, Any] = {"skipped": True}
    now = _time.monotonic()
    if now - float(_ATE_PUSH_REMATCH_TS or 0) >= _ATE_PUSH_REMATCH_MIN_INTERVAL_SEC:
        _ATE_PUSH_REMATCH_TS = now
        try:
            rematch = rematch_ate_to_orders(db, limit=20)
        except Exception as e:
            logger.warning("ATE 机台直推挂单跳过 machine=%s file=%s: %s", mid, rel, e)
            rematch = {"ok": False, "error": str(e)[:200]}
    try:
        db.refresh(row)
    except Exception:
        pass
    return {
        "ok": True,
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "purchase_no": row.purchase_no,
        "part_no": row.part_no,
        "machine_id": mid,
        "rel_path": rel,
        "rematch": rematch,
    }


def _normalize_code(code: Optional[str]) -> str:
    """与全链路进度同一套料号规范化（保留连字符），避免 ATE 计数对不上机型后整单双计。"""
    from engineering_service import normalize_code

    return normalize_code(code)


def _finished_purchase_nos(db: Session, purchase_nos: list[str]) -> set[str]:
    """成品订单号集合：机台结果应计「整测」，不得计 ATE。"""
    from models import ErpSalesOrder
    from sales_service import normalize_so_category

    pns = [p for p in {(x or "").strip() for x in purchase_nos} if p]
    if not pns:
        return set()
    rows = (
        db.query(ErpSalesOrder.so_no, ErpSalesOrder.order_category)
        .filter(ErpSalesOrder.so_no.in_(pns))
        .all()
    )
    out: set[str] = set()
    for so_no, cat in rows:
        n = (so_no or "").strip()
        if n and normalize_so_category(cat, default="board") == "finished":
            out.add(n)
    return out


def is_finished_purchase_no(db: Session, purchase_no: str) -> bool:
    pn = (purchase_no or "").strip()
    if not pn:
        return False
    return pn in _finished_purchase_nos(db, [pn])


def _machine_test_counts_by_purchase_model(
    db: Session,
    purchase_nos: list[str],
    *,
    kind: str = "ate",
) -> dict[tuple[str, str], int]:
    """机台测试结果按 (采购单, 料号) 去重计数。

    kind:
      - ate：仅单板订单（board）板级 ATE；排除老化前/后
      - assy_fct：成品整测 + 机台「老化前」（组装ATE测试列）
      - assy_aging：机台「老化后」（组装老化列）
    """
    from barcode_print_service import barcode_in_bind_ranges, load_bind_ranges_by_purchase

    want = (kind or "ate").strip().lower()
    if want not in ("ate", "assy_fct", "assy_aging"):
        want = "ate"
    out: dict[tuple[str, str], int] = {}
    pns = [p for p in {(x or "").strip() for x in purchase_nos} if p]
    if not pns:
        return out
    finished = _finished_purchase_nos(db, pns)
    ranges_by_pn = load_bind_ranges_by_purchase(db, pns)
    rows = (
        db.query(
            AteBoardResult.purchase_no,
            AteBoardResult.part_no,
            AteBoardResult.barcode,
            AteBoardResult.program_name,
        )
        .filter(AteBoardResult.purchase_no.in_(pns))
        .all()
    )
    seen: set[tuple[str, str, str]] = set()
    for pn, part, barcode, program_name in rows:
        pk = (pn or "").strip()
        mk = _normalize_code(part)
        bc = (barcode or "").strip()
        if not pk or not bc:
            continue
        phase = _norm_aging_phase(program_name)
        is_finished = pk in finished
        if want == "ate":
            if phase or is_finished:
                continue
        elif want == "assy_fct":
            # 老化前 → 组装ATE测试；非老化的成品整测仍归此列
            if phase == "老化后":
                continue
            if phase != "老化前" and not is_finished:
                continue
        elif want == "assy_aging":
            if phase != "老化后":
                continue
        ranges = ranges_by_pn.get(pk) or []
        if ranges:
            in_range = barcode_in_bind_ranges(bc, ranges, pcba_code=mk) or barcode_in_bind_ranges(
                bc, ranges
            )
            if not in_range:
                continue
        # 同条码同阶段只计一次；阶段写入 key 防老化前/后互吞
        key = (pk, mk, f"{bc.upper()}|{phase or '-'}")
        if key in seen:
            continue
        seen.add(key)
        out_key = (pk, mk)
        out[out_key] = int(out.get(out_key, 0) or 0) + 1
    return out


def counts_by_purchase_model(db: Session, purchase_nos: list[str]) -> dict[tuple[str, str], int]:
    """板级 ATE 计数（成品订单机台结果不计在此，见 fct_counts_by_purchase_model）。"""
    return _machine_test_counts_by_purchase_model(db, purchase_nos, kind="ate")


def fct_counts_by_purchase_model(db: Session, purchase_nos: list[str]) -> dict[tuple[str, str], int]:
    """组装ATE测试计数：成品整测 + 机台老化前。"""
    return _machine_test_counts_by_purchase_model(db, purchase_nos, kind="assy_fct")


def aging_counts_by_purchase_model(db: Session, purchase_nos: list[str]) -> dict[tuple[str, str], int]:
    """组装老化计数：机台老化后。"""
    return _machine_test_counts_by_purchase_model(db, purchase_nos, kind="assy_aging")


def ate_qty_for_order(db: Session, purchase_no: str, product_goods_no: str = "") -> int:
    pn = (purchase_no or "").strip()
    if not pn:
        return 0
    model = _normalize_code(product_goods_no)
    return int(counts_by_purchase_model(db, [pn]).get((pn, model), 0) or 0)


def boards_for_ate_purchase(
    db: Session,
    purchase_no: str,
    *,
    customer_id: str = "",
    keyword: str = "",
    result: str = "",
    include_items: bool = True,
    limit: int = 5000,
    kind: str = "ate",
) -> dict[str, Any]:
    """按采购单返回机台测试合计 + 明细。

    kind=ate：仅单板订单（板级 ATE）
    kind=assy_fct：成品整测 + 老化前（组装ATE测试）
    kind=assy_aging：老化后（组装老化）
    有正式打印区间时只返回区间内条码（与订单进度列同口径）。
    """
    from barcode_print_service import barcode_in_bind_ranges, load_bind_ranges_by_purchase

    pn = (purchase_no or "").strip()
    _ = customer_id  # 保留参数兼容前端，故意不用作过滤
    want = (kind or "ate").strip().lower()
    if want not in ("ate", "assy_fct", "assy_aging"):
        want = "ate"
    finished = bool(pn and is_finished_purchase_no(db, pn))
    if want == "ate" and finished:
        return {
            "purchase_no": pn,
            "kind": "ate",
            "total": 0,
            "pass": 0,
            "fail": 0,
            "unknown": 0,
            "items": [],
            "items_truncated": False,
            "message": "成品订单机台结果计入整测，不在 ATE 列",
        }
    ranges = (load_bind_ranges_by_purchase(db, [pn]).get(pn) or []) if pn else []
    base_rows = (
        db.query(AteBoardResult).filter(AteBoardResult.purchase_no == pn).all() if pn else []
    )
    if ranges:
        base_rows = [
            r
            for r in base_rows
            if barcode_in_bind_ranges(r.barcode or "", ranges, pcba_code=_normalize_code(r.part_no))
            or barcode_in_bind_ranges(r.barcode or "", ranges)
        ]
    # 按工序分流：老化前→assy_fct，老化后→assy_aging；普通 ATE 排除老化
    filtered: list[AteBoardResult] = []
    for r in base_rows:
        phase = _norm_aging_phase(r.program_name)
        if want == "ate":
            if phase:
                continue
        elif want == "assy_fct":
            if phase == "老化后":
                continue
            if phase != "老化前" and not finished:
                continue
        elif want == "assy_aging":
            if phase != "老化后":
                continue
        filtered.append(r)
    base_rows = filtered

    # 与订单进度同口径：机台结果 + 工序 ATE 扫码（机台没有的条码）
    machine_by_bc: dict[str, AteBoardResult] = {}
    for r in base_rows:
        k = (r.barcode or "").strip().upper()
        # 老化前/后同码可并存，key 带阶段
        phase = _norm_aging_phase(r.program_name)
        mk = f"{k}|{phase}" if phase else k
        if mk and mk not in machine_by_bc:
            machine_by_bc[mk] = r

    scan_extras: list[dict[str, Any]] = []
    if pn and want in ("ate", "assy_fct", "assy_aging"):
        try:
            from models import ProcessScanRecord
            from mrs_route_exec import station_scan_aliases

            scan_station = "ate" if want == "ate" else want
            default_alias = {
                "ate": ["ate", "W16"],
                "assy_fct": ["assy_fct", "W24"],
                "assy_aging": ["assy_aging"],
            }.get(want, [scan_station])
            aliases = list(station_scan_aliases(scan_station) or default_alias)
            scan_rows = (
                db.query(ProcessScanRecord)
                .filter(
                    ProcessScanRecord.purchase_no == pn,
                    ProcessScanRecord.station.in_(aliases),
                )
                .order_by(ProcessScanRecord.scanned_at.desc(), ProcessScanRecord.id.desc())
                .all()
            )
            seen_scan: set[str] = set()
            machine_plain = {
                (k.split("|", 1)[0] if "|" in k else k) for k in machine_by_bc.keys()
            }
            for s in scan_rows:
                bc = (s.barcode or "").strip()
                key = bc.upper()
                if not key or key in seen_scan or key in machine_plain or key in machine_by_bc:
                    continue
                if ranges and not (
                    barcode_in_bind_ranges(bc, ranges, pcba_code=_normalize_code(s.model_code))
                    or barcode_in_bind_ranges(bc, ranges)
                ):
                    continue
                seen_scan.add(key)
                res = (
                    (s.final_result or s.manual_result or s.ori_result or "PASS").strip().upper()
                    or "PASS"
                )
                scan_extras.append(
                    {
                        "id": 0,
                        "barcode": bc,
                        "result": res,
                        "part_no": (s.model_code or "").strip() or None,
                        "work_order_no": pn,
                        "program_name": None,
                        "operator": (s.operator or "").strip() or None,
                        "machine_id": None,
                        "tested_at": s.scanned_at.isoformat(sep=" ") if s.scanned_at else None,
                        "duration": None,
                        "source_folder": "工序扫码",
                        "source_file": "process_scan",
                        "source": "process_scan",
                    }
                )
        except Exception:
            logger.exception("%s 明细合并工序扫码失败 purchase=%s", want, pn)

    result_u = lambda r: (r.result or "").strip().upper()
    machine_pass = sum(1 for r in base_rows if result_u(r) == "PASS")
    machine_fail = sum(1 for r in base_rows if result_u(r) in ("FAIL", "FALL", "NG"))
    scan_pass = sum(1 for x in scan_extras if (x.get("result") or "").upper() == "PASS")
    scan_fail = sum(
        1 for x in scan_extras if (x.get("result") or "").upper() in ("FAIL", "FALL", "NG")
    )
    total_n = len(base_rows) + len(scan_extras)
    pass_n = machine_pass + scan_pass
    fail_n = machine_fail + scan_fail
    unknown_n = max(0, total_n - pass_n - fail_n)

    items: list[dict] = []
    items_truncated = False
    result_filter = (result or "").strip().upper()
    kw = (keyword or "").strip().upper()
    # 默认也返回编码列表（用户要能点开报告）；可用 include_items=false 只要汇总
    if include_items:
        rows = list(base_rows)
        if kw:
            rows = [r for r in rows if kw in (r.barcode or "").upper()]
        if result_filter in ("FAIL", "FALL", "NG"):
            rows = [r for r in rows if result_u(r) in ("FAIL", "FALL", "NG")]
        elif result_filter == "PASS":
            rows = [r for r in rows if result_u(r) == "PASS"]
        rows.sort(
            key=lambda r: (
                r.tested_at is not None,
                r.tested_at or datetime.min,
                int(r.id or 0),
            ),
            reverse=True,
        )
        for r in rows:
            items.append(
                {
                    "id": r.id,
                    "barcode": r.barcode,
                    "result": r.result,
                    "part_no": r.part_no,
                    "work_order_no": r.work_order_no,
                    "program_name": r.program_name,
                    "operator": r.operator,
                    "machine_id": r.machine_id,
                    "tested_at": r.tested_at.isoformat(sep=" ") if r.tested_at else None,
                    "duration": r.duration,
                    "source_folder": ate_source_folder(r.source_file),
                    "source_file": r.source_file,
                    "source": "machine",
                }
            )
        extras = list(scan_extras)
        if kw:
            extras = [x for x in extras if kw in (x.get("barcode") or "").upper()]
        if result_filter in ("FAIL", "FALL", "NG"):
            extras = [
                x for x in extras if (x.get("result") or "").upper() in ("FAIL", "FALL", "NG")
            ]
        elif result_filter == "PASS":
            extras = [x for x in extras if (x.get("result") or "").upper() == "PASS"]
        items.extend(extras)
        items.sort(
            key=lambda x: (
                bool(x.get("tested_at")),
                str(x.get("tested_at") or ""),
                int(x.get("id") or 0),
            ),
            reverse=True,
        )
        if len(items) > limit:
            items_truncated = True
            items = items[:limit]

    return {
        "purchase_no": pn,
        "kind": want,
        "total": total_n,
        "pass_count": pass_n,
        "fail_count": fail_n,
        "unknown_count": unknown_n,
        "items": items,
        "items_truncated": items_truncated,
        "result_filter": result_filter,
        "print_range_filtered": bool(ranges),
        "machine_count": len(base_rows),
        "process_scan_count": len(scan_extras),
    }


def get_ate_report(db: Session, report_id: int) -> dict[str, Any]:
    row = db.query(AteBoardResult).filter(AteBoardResult.id == report_id).first()
    if not row:
        raise ValueError("ATE 报告不存在")
    items = []
    try:
        items = json.loads(row.detail_json or "[]")
        if not isinstance(items, list):
            items = []
    except Exception:
        items = []
    # 打开报告时若明细空，尝试用 push 缓存自愈一次并落库
    if not items:
        try:
            if repair_ate_row_detail_from_cache(db, row):
                db.commit()
                try:
                    items = json.loads(row.detail_json or "[]")
                    if not isinstance(items, list):
                        items = []
                except Exception:
                    items = []
        except Exception as e:
            logger.warning("ATE 报告打开时补明细失败 id=%s: %s", report_id, e)
            try:
                db.rollback()
            except Exception:
                pass
            row = db.query(AteBoardResult).filter(AteBoardResult.id == report_id).first() or row
    wo = (row.work_order_no or row.mo_no or row.purchase_no or "").strip() or None
    ended = row.ended_at or row.tested_at
    return {
        "id": row.id,
        "barcode": row.barcode,
        "result": row.result,
        "work_order_no": wo,
        "fixture_no": (row.fixture_no or "").strip() or None,
        "part_no": (row.part_no or "").strip() or None,
        "program_name": (row.program_name or "").strip() or None,
        "operator": (row.operator or "").strip() or None,
        "started_at": row.started_at.isoformat(sep=" ") if row.started_at else None,
        "ended_at": ended.isoformat(sep=" ") if ended else None,
        "duration": (row.duration or "").strip() or None,
        "tested_at": row.tested_at.isoformat(sep=" ") if row.tested_at else None,
        "machine_id": row.machine_id,
        "source_host": row.source_host,
        "source_folder": ate_source_folder(row.source_file),
        "source_file": row.source_file,
        "purchase_no": row.purchase_no,
        "mo_no": row.mo_no,
        "items": items,
    }


def get_ate_report_by_barcode(db: Session, barcode: str) -> dict[str, Any]:
    bc = (barcode or "").strip()
    # 同码可能有老化前/后多行：取最新一条（前端详情可再按 id 打开）
    row = (
        db.query(AteBoardResult)
        .filter(AteBoardResult.barcode == bc)
        .order_by(AteBoardResult.id.desc())
        .first()
    )
    if not row:
        raise ValueError(f"未找到序列号 {bc} 的 ATE 报告")
    return get_ate_report(db, row.id)
