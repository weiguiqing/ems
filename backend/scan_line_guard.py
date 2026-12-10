"""扫码线别 / 机型硬卡：选中订单行与板码机型冲突时拦截。"""
from __future__ import annotations

from typing import Any, Optional


def _jlc_pcba_prefix(barcode: str) -> str:
    """景立创贴码：315404111.S002489.2611030209 → 315404111。"""
    raw = (barcode or "").strip()
    if "." not in raw:
        return ""
    head = raw.split(".", 1)[0].strip()
    if head.isdigit() and len(head) >= 6:
        return head
    return ""


def _model_from_barcode(barcode: str) -> str:
    head = _jlc_pcba_prefix(barcode)
    if head:
        return head
    try:
        from pcba_barcode import parse_pcba_barcode

        parsed = parse_pcba_barcode(barcode) or {}
        guess = (parsed.get("model_code_guess") or "").strip()
        if guess:
            return guess
    except Exception:
        pass
    return ""


def selection_mismatch_message(
    *args: Any,
    selected_purchase_no: str = "",
    selected_model_code: str = "",
    barcode: str = "",
    laser_batch: Any = None,
    **kwargs: Any,
) -> str:
    """选中行机型与板码/镭雕(打印)机型不一致时返回提示文案；无法判定则放行。

    兼容位置参数调用：
      (selected_purchase_no, selected_model_code, barcode, laser_batch)
    """
    if args:
        # 兼容旧式位置传参
        if len(args) >= 1 and not selected_purchase_no:
            selected_purchase_no = str(args[0] or "")
        if len(args) >= 2 and not selected_model_code:
            selected_model_code = str(args[1] or "")
        if len(args) >= 3 and not barcode:
            barcode = str(args[2] or "")
        if len(args) >= 4 and laser_batch is None:
            laser_batch = args[3]

    try:
        from engineering_service import normalize_code
    except Exception:
        def normalize_code(value: Optional[str]) -> str:  # type: ignore
            return (value or "").strip().upper().replace(" ", "")

    sel_model = normalize_code(selected_model_code)
    if not sel_model:
        return ""

    board_model = ""
    if laser_batch is not None:
        board_model = normalize_code(getattr(laser_batch, "model_code", None) or "")
    if not board_model:
        board_model = normalize_code(_model_from_barcode(barcode))

    if board_model and board_model != sel_model:
        shown = (selected_model_code or "").strip() or sel_model
        return (
            f"此板机型为 {board_model}，当前订单行为 {shown}，"
            f"请切换到正确机型订单再扫"
        )
    return ""
