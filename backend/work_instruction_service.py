"""工程作业指导书：视频上传、按时长拆步抽帧、步骤维护与导出。"""
from __future__ import annotations

import logging
import re
import shutil
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook
from sqlalchemy import or_
from sqlalchemy.orm import Session

from engineering_service import normalize_code
from models import EngWorkInstruction, EngWorkInstructionStep
from timeutil import now_shanghai

logger = logging.getLogger(__name__)

_BACKEND_ROOT = Path(__file__).resolve().parent
_UPLOAD_ROOT = _BACKEND_ROOT / "static" / "uploads" / "work-instructions"
_MAX_VIDEO_BYTES = 500 * 1024 * 1024  # 500MB
_DEFAULT_STEPS = 6


def _model_key(model_name: str) -> str:
    raw = (model_name or "").strip()
    if not raw:
        return ""
    head = re.split(r"[\s_]+", raw, maxsplit=1)[0].strip()
    return normalize_code(head) or normalize_code(raw)


def _img_url(rel: str) -> str:
    rel = (rel or "").strip()
    return f"/static/{rel}" if rel else ""


def _video_abs(rel: str) -> Path:
    return _BACKEND_ROOT / "static" / (rel or "").replace("\\", "/").lstrip("/")


def step_to_dict(row: EngWorkInstructionStep) -> dict[str, Any]:
    return {
        "id": row.id,
        "doc_id": row.doc_id,
        "step_no": row.step_no,
        "start_sec": row.start_sec,
        "end_sec": row.end_sec,
        "duration_sec": row.duration_sec,
        "step_label": row.step_label or "",
        "step_desc": row.step_desc or "",
        "key_action": row.key_action or "",
        "img_start_path": row.img_start_path or "",
        "img_end_path": row.img_end_path or "",
        "img_ref_path": row.img_ref_path or "",
        "img_start_url": _img_url(row.img_start_path or ""),
        "img_end_url": _img_url(row.img_end_path or ""),
        "img_ref_url": _img_url(row.img_ref_path or ""),
        "remark": row.remark or "",
    }


def doc_to_dict(doc: EngWorkInstruction, steps: Optional[list[EngWorkInstructionStep]] = None) -> dict[str, Any]:
    out = {
        "id": doc.id,
        "title": doc.title or "",
        "customer_code": doc.customer_code or "",
        "model_name": doc.model_name or "",
        "model_key": doc.model_key or "",
        "process_name": doc.process_name or "",
        "video_path": doc.video_path or "",
        "video_name": doc.video_name or "",
        "video_url": _img_url(doc.video_path or ""),
        "video_duration_sec": doc.video_duration_sec,
        "status": doc.status or "draft",
        "remark": doc.remark or "",
        "updated_by": doc.updated_by or "",
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
        "step_count": 0,
        "steps": [],
    }
    if steps is not None:
        out["steps"] = [step_to_dict(s) for s in steps]
        out["step_count"] = len(steps)
    return out


def list_docs(
    db: Session,
    *,
    q: str = "",
    customer_code: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    query = db.query(EngWorkInstruction)
    cust = (customer_code or "").strip().upper()
    if cust:
        query = query.filter(EngWorkInstruction.customer_code == cust)
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        query = query.filter(
            or_(
                EngWorkInstruction.title.ilike(like),
                EngWorkInstruction.model_name.ilike(like),
                EngWorkInstruction.model_key.ilike(like),
                EngWorkInstruction.process_name.ilike(like),
                EngWorkInstruction.customer_code.ilike(like),
            )
        )
    total = query.count()
    rows = (
        query.order_by(EngWorkInstruction.id.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
        .all()
    )
    items = []
    for d in rows:
        sc = (
            db.query(EngWorkInstructionStep)
            .filter(EngWorkInstructionStep.doc_id == d.id)
            .count()
        )
        item = doc_to_dict(d)
        item["step_count"] = sc
        items.append(item)
    return {"total": total, "page": page, "page_size": page_size, "items": items}


def get_doc(db: Session, doc_id: int) -> Optional[dict[str, Any]]:
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        return None
    steps = (
        db.query(EngWorkInstructionStep)
        .filter(EngWorkInstructionStep.doc_id == doc.id)
        .order_by(EngWorkInstructionStep.step_no.asc(), EngWorkInstructionStep.id.asc())
        .all()
    )
    return doc_to_dict(doc, steps)


def create_doc(db: Session, payload: dict[str, Any], *, operator: str = "") -> dict[str, Any]:
    title = (payload.get("title") or "").strip()
    model_name = (payload.get("model_name") or "").strip()
    if not title and not model_name:
        raise ValueError("请填写标题或机型")
    doc = EngWorkInstruction(
        title=title or f"{model_name}作业指导书",
        customer_code=(payload.get("customer_code") or "").strip().upper(),
        model_name=model_name,
        model_key=_model_key(model_name),
        process_name=(payload.get("process_name") or "").strip(),
        remark=(payload.get("remark") or "").strip(),
        status="draft",
        updated_by=(operator or "")[:64],
        created_at=now_shanghai(),
        updated_at=now_shanghai(),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return get_doc(db, doc.id) or doc_to_dict(doc, [])


def update_doc(db: Session, doc_id: int, payload: dict[str, Any], *, operator: str = "") -> dict[str, Any]:
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    if "title" in payload:
        doc.title = (payload.get("title") or "").strip() or doc.title
    if "customer_code" in payload:
        doc.customer_code = (payload.get("customer_code") or "").strip().upper()
    if "model_name" in payload:
        doc.model_name = (payload.get("model_name") or "").strip()
        doc.model_key = _model_key(doc.model_name)
    if "process_name" in payload:
        doc.process_name = (payload.get("process_name") or "").strip()
    if "remark" in payload:
        doc.remark = (payload.get("remark") or "").strip()
    if "status" in payload:
        st = (payload.get("status") or "").strip()
        if st in ("draft", "ready"):
            doc.status = st
    doc.updated_by = (operator or doc.updated_by or "")[:64]
    doc.updated_at = now_shanghai()
    db.commit()
    return get_doc(db, doc.id) or doc_to_dict(doc)


def delete_doc(db: Session, doc_id: int) -> None:
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    db.query(EngWorkInstructionStep).filter(EngWorkInstructionStep.doc_id == doc.id).delete()
    # 清理目录
    folder = _UPLOAD_ROOT / str(doc.id)
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    db.delete(doc)
    db.commit()


def _probe_video(path: Path) -> tuple[float, float, int]:
    """返回 (duration_sec, fps, frame_count)。"""
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("无法打开视频，请确认格式（建议 mp4）")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 25.0
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = frames / fps if fps > 0 and frames > 0 else 0.0
        if dur <= 0:
            # 兜底读到末尾
            dur = 0.0
            while True:
                ok, _ = cap.read()
                if not ok:
                    break
                dur += 1.0 / fps
        return max(dur, 0.1), fps, max(frames, 1)
    finally:
        cap.release()


def _extract_frame_jpeg(path: Path, at_sec: float, dest: Path) -> bool:
    import cv2

    # Windows + 中文路径下，部分 OpenCV 构建对宽字符路径不稳；先试原路径，再拷到短临路径
    candidates: list[Path] = [path]
    tmp_copy: Optional[Path] = None
    try:
        import tempfile

        if any(ord(ch) > 127 for ch in str(path)):
            tmp_copy = Path(tempfile.gettempdir()) / f"ems_wi_{path.stat().st_size}_{path.name}"
            if not tmp_copy.is_file() or tmp_copy.stat().st_size != path.stat().st_size:
                shutil.copyfile(path, tmp_copy)
            candidates.append(tmp_copy)
    except Exception:
        logger.exception("prepare temp video copy fail")

    frame = None
    for vp in candidates:
        cap = cv2.VideoCapture(str(vp))
        if not cap.isOpened():
            continue
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 25.0
            frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            sec = max(0.0, float(at_sec))
            # 优先按毫秒定位，失败再按帧号
            cap.set(cv2.CAP_PROP_POS_MSEC, sec * 1000.0)
            ok, frame = cap.read()
            if (not ok or frame is None) and fps > 0:
                idx = int(sec * fps)
                if frames > 0:
                    idx = min(max(0, idx), frames - 1)
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
            if ok and frame is not None:
                break
            frame = None
        finally:
            cap.release()

    if frame is None:
        logger.warning("extract frame fail path=%s at=%.3f", path, at_sec)
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        h, w = frame.shape[:2]
        if w > 960:
            scale = 960.0 / w
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
        # 避免中文路径写失败：先写临时再搬
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
            tmp_jpg = Path(tf.name)
        if not cv2.imwrite(str(tmp_jpg), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85]):
            tmp_jpg.unlink(missing_ok=True)
            return False
        shutil.move(str(tmp_jpg), str(dest))
        return dest.is_file() and dest.stat().st_size > 0
    except Exception:
        logger.exception("write frame jpeg fail %s", dest)
        return False


def save_video(
    db: Session,
    doc_id: int,
    *,
    filename: str,
    data: bytes,
    operator: str = "",
) -> dict[str, Any]:
    if not data:
        raise ValueError("空文件")
    if len(data) > _MAX_VIDEO_BYTES:
        raise ValueError("视频超过 500MB，请压缩后上传")
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    ext = Path(filename or "video.mp4").suffix.lower() or ".mp4"
    if ext not in {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}:
        raise ValueError("仅支持 mp4/mov/avi/mkv/webm")
    folder = _UPLOAD_ROOT / str(doc.id)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"source{ext}"
    dest.write_bytes(data)
    try:
        dur, _, _ = _probe_video(dest)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise ValueError(f"视频解析失败：{e}") from e
    rel = f"uploads/work-instructions/{doc.id}/source{ext}"
    doc.video_path = rel
    doc.video_name = (filename or dest.name)[:256]
    doc.video_duration_sec = round(dur, 3)
    doc.updated_by = (operator or "")[:64]
    doc.updated_at = now_shanghai()
    db.commit()
    return get_doc(db, doc.id) or doc_to_dict(doc)


def generate_draft_steps(
    db: Session,
    doc_id: int,
    *,
    step_count: int = _DEFAULT_STEPS,
    operator: str = "",
) -> dict[str, Any]:
    """按视频时长均分步骤，并抽取开始/结束帧作为初稿。"""
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    if not doc.video_path:
        raise ValueError("请先上传作业视频")
    n = int(step_count or _DEFAULT_STEPS)
    if n < 2 or n > 40:
        raise ValueError("步骤数请在 2～40")
    video = _video_abs(doc.video_path)
    if not video.is_file():
        raise ValueError("视频文件缺失，请重新上传")
    dur = float(doc.video_duration_sec or 0)
    if dur <= 0:
        dur, _, _ = _probe_video(video)
        doc.video_duration_sec = round(dur, 3)
    # 清旧步骤
    db.query(EngWorkInstructionStep).filter(EngWorkInstructionStep.doc_id == doc.id).delete()
    db.flush()
    folder = _UPLOAD_ROOT / str(doc.id) / "frames"
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)

    seg = dur / n
    for i in range(n):
        start = round(i * seg, 3)
        end = round(dur if i == n - 1 else (i + 1) * seg, 3)
        if end < start:
            end = start
        step = EngWorkInstructionStep(
            doc_id=doc.id,
            step_no=i + 1,
            start_sec=start,
            end_sec=end,
            duration_sec=round(max(0.0, end - start), 3),
            step_label=f"步骤{i + 1}",
            step_desc="（请按视频补全操作说明）",
            key_action="",
            updated_at=now_shanghai(),
        )
        start_img = folder / f"s{i + 1:02d}_start.jpg"
        end_img = folder / f"s{i + 1:02d}_end.jpg"
        ok_s = _extract_frame_jpeg(video, start, start_img)
        ok_e = _extract_frame_jpeg(video, max(start, end - 0.05), end_img)
        if ok_s:
            step.img_start_path = f"uploads/work-instructions/{doc.id}/frames/{start_img.name}"
        if ok_e:
            step.img_end_path = f"uploads/work-instructions/{doc.id}/frames/{end_img.name}"
        if not ok_s or not ok_e:
            logger.warning(
                "doc=%s step=%s frame incomplete start=%s end=%s",
                doc.id,
                i + 1,
                ok_s,
                ok_e,
            )
        db.add(step)

    doc.status = "draft"
    doc.updated_by = (operator or "")[:64]
    doc.updated_at = now_shanghai()
    db.commit()
    out = get_doc(db, doc.id) or doc_to_dict(doc)
    # 统计抽帧结果，便于前端提示
    steps = out.get("steps") or []
    framed = sum(1 for s in steps if s.get("img_start_url") or s.get("img_end_url"))
    out["frames_ok"] = framed
    out["frames_total"] = len(steps) * 2
    if steps and framed == 0:
        raise ValueError("步骤已生成，但关键帧抽取失败，请重试「生成步骤初稿」或手工换图")
    # 拆步后自动写说明（有云端视觉则优先，否则本地视觉草稿）
    try:
        out = ai_fill_step_texts(db, doc_id, operator=operator)
    except Exception:
        logger.exception("auto ai_fill_step_texts fail doc=%s", doc_id)
    return out


def upsert_step(db: Session, doc_id: int, payload: dict[str, Any], *, operator: str = "") -> dict[str, Any]:
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    sid = payload.get("id")
    step: Optional[EngWorkInstructionStep] = None
    if sid:
        step = (
            db.query(EngWorkInstructionStep)
            .filter(EngWorkInstructionStep.id == int(sid), EngWorkInstructionStep.doc_id == doc.id)
            .first()
        )
    if not step:
        max_no = (
            db.query(EngWorkInstructionStep.step_no)
            .filter(EngWorkInstructionStep.doc_id == doc.id)
            .order_by(EngWorkInstructionStep.step_no.desc())
            .first()
        )
        next_no = int(max_no[0]) + 1 if max_no else 1
        step = EngWorkInstructionStep(doc_id=doc.id, step_no=int(payload.get("step_no") or next_no))
        db.add(step)
    if "step_no" in payload and payload.get("step_no"):
        step.step_no = int(payload["step_no"])
    if "start_sec" in payload:
        step.start_sec = float(payload.get("start_sec") or 0)
    if "end_sec" in payload:
        step.end_sec = float(payload.get("end_sec") or 0)
    step.duration_sec = round(max(0.0, float(step.end_sec) - float(step.start_sec)), 3)
    if "step_label" in payload:
        step.step_label = (payload.get("step_label") or "").strip()[:256]
    if "step_desc" in payload:
        step.step_desc = (payload.get("step_desc") or "").strip()
    if "key_action" in payload:
        step.key_action = (payload.get("key_action") or "").strip()[:256]
    if "remark" in payload:
        step.remark = (payload.get("remark") or "").strip()[:256]
    step.updated_at = now_shanghai()
    doc.updated_by = (operator or "")[:64]
    doc.updated_at = now_shanghai()
    db.commit()
    return get_doc(db, doc.id) or doc_to_dict(doc)


def delete_step(db: Session, doc_id: int, step_id: int) -> dict[str, Any]:
    step = (
        db.query(EngWorkInstructionStep)
        .filter(EngWorkInstructionStep.id == int(step_id), EngWorkInstructionStep.doc_id == int(doc_id))
        .first()
    )
    if not step:
        raise ValueError("步骤不存在")
    db.delete(step)
    db.commit()
    # 重排序号
    rows = (
        db.query(EngWorkInstructionStep)
        .filter(EngWorkInstructionStep.doc_id == int(doc_id))
        .order_by(EngWorkInstructionStep.step_no.asc(), EngWorkInstructionStep.id.asc())
        .all()
    )
    for i, r in enumerate(rows, start=1):
        r.step_no = i
    db.commit()
    return get_doc(db, doc_id) or {"id": doc_id, "steps": []}


def save_step_image(
    db: Session,
    doc_id: int,
    step_id: int,
    *,
    side: str,
    filename: str,
    data: bytes,
    operator: str = "",
) -> dict[str, Any]:
    side_key = (side or "").strip().lower()
    if side_key not in ("start", "end", "ref"):
        raise ValueError("side 仅支持 start/end/ref")
    if not data:
        raise ValueError("空图片")
    step = (
        db.query(EngWorkInstructionStep)
        .filter(EngWorkInstructionStep.id == int(step_id), EngWorkInstructionStep.doc_id == int(doc_id))
        .first()
    )
    if not step:
        raise ValueError("步骤不存在")
    ext = Path(filename or "img.jpg").suffix.lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
        ext = ".jpg"
    folder = _UPLOAD_ROOT / str(doc_id) / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"manual_{step_id}_{side_key}{ext}"
    dest.write_bytes(data)
    rel = f"uploads/work-instructions/{doc_id}/frames/{dest.name}"
    if side_key == "start":
        step.img_start_path = rel
    elif side_key == "end":
        step.img_end_path = rel
    else:
        step.img_ref_path = rel
    step.updated_at = now_shanghai()
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if doc:
        doc.updated_by = (operator or "")[:64]
        doc.updated_at = now_shanghai()
    db.commit()
    return get_doc(db, doc_id) or doc_to_dict(doc)  # type: ignore[arg-type]


def export_doc_xlsx(db: Session, doc_id: int) -> bytes:
    data = get_doc(db, doc_id)
    if not data:
        raise ValueError("指导书不存在")
    wb = Workbook()
    ws = wb.active
    ws.title = "作业指导书"
    ws.append(
        [
            "步骤序",
            "开始秒",
            "结束秒",
            "用时",
            "步骤标签",
            "步骤说明",
            "关键操作",
            "开始图面",
            "结束图面",
            "参考图",
        ]
    )
    for s in data.get("steps") or []:
        ws.append(
            [
                s.get("step_no"),
                s.get("start_sec"),
                s.get("end_sec"),
                s.get("duration_sec"),
                s.get("step_label"),
                s.get("step_desc"),
                s.get("key_action"),
                s.get("img_start_path") or "",
                s.get("img_end_path") or "",
                s.get("img_ref_path") or "",
            ]
        )
    # 另页嵌入缩略图路径说明（大图不强制塞 xlsx，避免导出过大）
    ws2 = wb.create_sheet("封面")
    ws2.append(["标题", data.get("title")])
    ws2.append(["客户", data.get("customer_code")])
    ws2.append(["机型", data.get("model_name")])
    ws2.append(["工序", data.get("process_name")])
    ws2.append(["视频时长(秒)", data.get("video_duration_sec")])
    ws2.append(["状态", data.get("status")])
    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _wi_vision_cfg() -> dict[str, Any]:
    try:
        from config import load_config

        return dict((load_config().get("work_instruction") or {}))
    except Exception:
        return {}


def _img_b64(path: Path) -> str:
    import base64

    raw = path.read_bytes()
    return base64.b64encode(raw).decode("ascii")


def _frame_motion_score(start_p: Path, end_p: Path) -> float:
    """0~1，越大表示起止帧变化越大。"""
    import cv2
    import numpy as np

    if not start_p.is_file() or not end_p.is_file():
        return 0.0
    a = cv2.imread(str(start_p))
    b = cv2.imread(str(end_p))
    if a is None or b is None:
        return 0.0
    h = min(a.shape[0], b.shape[0], 240)
    w = min(a.shape[1], b.shape[1], 320)
    a = cv2.resize(a, (w, h))
    b = cv2.resize(b, (w, h))
    diff = cv2.absdiff(a, b)
    return float(np.mean(diff) / 255.0)


def _local_describe_step(
    *,
    process_name: str,
    model_name: str,
    step_no: int,
    total: int,
    start_sec: float,
    end_sec: float,
    start_path: Path,
    end_path: Path,
) -> tuple[str, str, str]:
    """无云端模型时的本地视觉草稿（基于工序+起止帧变化）。"""
    motion = _frame_motion_score(start_path, end_path)
    proc = (process_name or "作业").strip() or "作业"
    model = (model_name or "").strip()
    dur = max(0.0, float(end_sec) - float(start_sec))
    # 按步骤位置给常见组装线动作骨架，再按运动量微调
    skeletons = [
        ("线体准备与确认", "确认工装/线体与静电防护到位，核对机型与物料；将待作业板摆放到轨/治具上，目视外观无损伤。"),
        ("取料", "从料盒/料袋取出本步所需器件，核对规格与极性/方向，放于顺手位置，避免混料。"),
        ("安装器件", "按作业指导位置将器件装入PCB，双手配合定位，确保到位、无翘脚、无装反。"),
        ("补齐与复检", "继续安装剩余同工位器件；对照样板或图纸快速复检漏装、反装、歪斜。"),
        ("整理与流转", "整理线体余料与静电袋，将完成板沿轨流转到下一工位，保持工位整洁。"),
        ("收尾确认", "确认本工位作业完成，关键器件已装齐；必要时标记或交接给下一工序。"),
    ]
    if total <= 0:
        total = 1
    idx = min(len(skeletons) - 1, max(0, int(round((step_no - 1) * (len(skeletons) - 1) / max(total - 1, 1)))))
    label, base = skeletons[idx]
    if motion < 0.05:
        tip = "本段画面变化较小，请对照视频确认是否为等待/定位动作。"
    elif motion > 0.18:
        tip = "本段操作动作明显，重点写清取料→定位→安装的手部动作与防呆点。"
    else:
        tip = "按视频补全具体料号与安装位号。"
    head = f"【{proc}】" + (f"{model}，" if model else "")
    desc = (
        f"{head}{base}"
        f"建议用时约 {dur:.1f} 秒（{start_sec:.1f}s～{end_sec:.1f}s）。{tip}"
    )
    action = "取料安装" if "安装" in label or "取料" in label else "确认流转"
    return label, desc, action


def _cloud_describe_steps(
    *,
    process_name: str,
    model_name: str,
    steps: list[EngWorkInstructionStep],
) -> list[dict[str, str]]:
    """OpenAI 兼容视觉接口：一次请求返回全部步骤 JSON。"""
    import json

    import httpx

    cfg = _wi_vision_cfg()
    base = (cfg.get("vision_base_url") or "").strip().rstrip("/")
    key = (cfg.get("vision_api_key") or "").strip()
    model = (cfg.get("vision_model") or "gpt-4o-mini").strip()
    if not base or not key or key in {"CHANGE_ME", "changeme"}:
        raise ValueError("未配置视觉模型")

    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                "你是电子厂IE/工艺工程师。根据每步「开始图+结束图」写出中文作业指导书步骤。"
                f"工序={process_name or '组装'}，机型={model_name or '未知'}。"
                "严格输出 JSON 数组，每项字段：step_no, step_label, step_desc, key_action。"
                "step_label≤12字；step_desc 写清动作/注意点，40～120字；key_action≤8字。"
                "不要markdown，不要解释。"
            ),
        }
    ]
    for s in steps:
        sp = _BACKEND_ROOT / "static" / (s.img_start_path or "")
        ep = _BACKEND_ROOT / "static" / (s.img_end_path or "")
        content.append(
            {
                "type": "text",
                "text": f"步骤{s.step_no}: {s.start_sec:.2f}s ~ {s.end_sec:.2f}s",
            }
        )
        if sp.is_file():
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{_img_b64(sp)}"},
                }
            )
        if ep.is_file():
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{_img_b64(ep)}"},
                }
            )

    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0.2,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = (
        (((data.get("choices") or [{}])[0].get("message") or {}).get("content"))
        or ""
    ).strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    arr = json.loads(text)
    if not isinstance(arr, list):
        raise ValueError("模型返回非数组")
    out: list[dict[str, str]] = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "step_no": str(item.get("step_no") or ""),
                "step_label": str(item.get("step_label") or "").strip()[:256],
                "step_desc": str(item.get("step_desc") or "").strip(),
                "key_action": str(item.get("key_action") or "").strip()[:256],
            }
        )
    return out


def ai_fill_step_texts(
    db: Session,
    doc_id: int,
    *,
    operator: str = "",
    force_local: bool = False,
) -> dict[str, Any]:
    """根据关键帧自动填写步骤标签/说明/关键操作。"""
    doc = db.query(EngWorkInstruction).filter(EngWorkInstruction.id == int(doc_id)).first()
    if not doc:
        raise ValueError("指导书不存在")
    steps = (
        db.query(EngWorkInstructionStep)
        .filter(EngWorkInstructionStep.doc_id == doc.id)
        .order_by(EngWorkInstructionStep.step_no.asc(), EngWorkInstructionStep.id.asc())
        .all()
    )
    if not steps:
        raise ValueError("请先生成步骤初稿")

    mode = "local"
    cloud_map: dict[int, dict[str, str]] = {}
    cfg = _wi_vision_cfg()
    can_cloud = (
        not force_local
        and bool(cfg.get("vision_enabled", True))
        and (cfg.get("vision_api_key") or "").strip()
        and (cfg.get("vision_api_key") or "").strip() not in {"CHANGE_ME", "changeme"}
        and (cfg.get("vision_base_url") or "").strip()
    )
    if can_cloud:
        try:
            for item in _cloud_describe_steps(
                process_name=doc.process_name or "",
                model_name=doc.model_name or "",
                steps=steps,
            ):
                try:
                    n = int(float(item.get("step_no") or 0))
                except Exception:
                    continue
                if n > 0:
                    cloud_map[n] = item
            if cloud_map:
                mode = "cloud"
        except Exception:
            logger.exception("cloud vision describe fail, fallback local")

    for s in steps:
        sp = _BACKEND_ROOT / "static" / (s.img_start_path or "")
        ep = _BACKEND_ROOT / "static" / (s.img_end_path or "")
        hit = cloud_map.get(int(s.step_no))
        if hit and (hit.get("step_label") or hit.get("step_desc")):
            if hit.get("step_label"):
                s.step_label = hit["step_label"]
            if hit.get("step_desc"):
                s.step_desc = hit["step_desc"]
            if hit.get("key_action"):
                s.key_action = hit["key_action"]
        else:
            label, desc, action = _local_describe_step(
                process_name=doc.process_name or "",
                model_name=doc.model_name or "",
                step_no=int(s.step_no),
                total=len(steps),
                start_sec=float(s.start_sec or 0),
                end_sec=float(s.end_sec or 0),
                start_path=sp,
                end_path=ep,
            )
            s.step_label = label
            s.step_desc = desc
            s.key_action = action
        s.updated_at = now_shanghai()

    doc.updated_by = (operator or "")[:64]
    doc.updated_at = now_shanghai()
    db.commit()
    out = get_doc(db, doc.id) or doc_to_dict(doc)
    out["ai_mode"] = mode
    out["ai_filled"] = len(steps)
    return out

