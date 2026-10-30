"""智能料架控制服务客户端（控灯接口 V1.0）。

只负责 HTTP 调用，不绑定领料业务。
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx

from config import load_config


def rack_settings() -> dict[str, Any]:
    cfg = load_config()
    base = (os.environ.get("RACK_BASE_URL") or cfg.get("rack_base_url") or "").strip().rstrip("/")
    try:
        timeout = float(cfg.get("rack_timeout_seconds") or 8)
    except (TypeError, ValueError):
        timeout = 8.0
    return {
        "base_url": base,
        "user_id": (os.environ.get("RACK_USER_ID") or cfg.get("rack_user_id") or "ems").strip() or "ems",
        "client_id": (os.environ.get("RACK_CLIENT_ID") or cfg.get("rack_client_id") or "ems-web").strip() or "ems-web",
        "timeout": max(2.0, min(timeout, 30.0)),
    }


def _session_id() -> str:
    return str(uuid.uuid4())


def _post(path: str, body: dict) -> dict[str, Any]:
    settings = rack_settings()
    base = settings["base_url"]
    if not base:
        raise ValueError("未配置料架服务地址 rack_base_url")
    url = f"{base}{path}"
    try:
        with httpx.Client(timeout=settings["timeout"]) as client:
            resp = client.post(url, json=body, headers={"Content-Type": "application/json"})
    except httpx.TimeoutException as exc:
        raise ValueError(f"料架服务超时：{base}") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"连不上料架服务 {base}：{exc}") from exc
    try:
        data = resp.json()
    except Exception as exc:
        raise ValueError(f"料架服务返回非 JSON（HTTP {resp.status_code}）") from exc
    if not isinstance(data, dict):
        raise ValueError("料架服务返回格式不对")
    data["_http_status"] = resp.status_code
    return data


def probe_rack() -> dict[str, Any]:
    """探测服务是否可达。不点灯。"""
    settings = rack_settings()
    base = settings["base_url"]
    if not base:
        return {"ok": False, "base_url": "", "message": "未配置料架服务地址"}
    url = f"{base}/api/RackCellMgr/GetRackCell"
    params = {"RackId": "", "PageIndex": 1, "PageSize": 1}
    try:
        with httpx.Client(timeout=settings["timeout"]) as client:
            resp = client.get(url, params=params)
    except httpx.TimeoutException:
        return {"ok": False, "base_url": base, "message": "料架服务超时"}
    except httpx.HTTPError as exc:
        return {"ok": False, "base_url": base, "message": f"连不上料架服务：{exc}"}
    body: Any = None
    try:
        body = resp.json()
    except Exception:
        body = None
    code = body.get("code") if isinstance(body, dict) else None
    reachable = resp.status_code < 500
    return {
        "ok": reachable and (code in (0, None) or resp.status_code < 400),
        "reachable": reachable,
        "base_url": base,
        "http_status": resp.status_code,
        "code": code,
        "message": (body.get("message") if isinstance(body, dict) else None) or ("已连通" if reachable else "服务异常"),
    }


def light_cell(
    *,
    cell_id: str,
    led_color: int = 2,
    is_blink: bool = False,
    turn_on_time: int = 5,
    user: str = "",
) -> dict[str, Any]:
    """点亮一个储位。led_color：0灭 1红 2绿 3黄 4蓝 5洋红 6青 7白。"""
    cell = (cell_id or "").strip()
    if not cell:
        raise ValueError("请填写储位号")
    color = int(led_color)
    if color < 0 or color > 7:
        raise ValueError("灯色须为 0–7")
    settings = rack_settings()
    session_id = _session_id()
    data = _post(
        "/api/RackCellMgr/LightUpCellLed",
        {
            "cellId": cell,
            "ledColor": color,
            "isBlink": bool(is_blink),
            "turnOnTime": int(turn_on_time or 0),
            "userId": (user or settings["user_id"]).strip(),
            "clientId": settings["client_id"],
            "sessionId": session_id,
        },
    )
    code = data.get("code")
    return {
        "ok": code == 0,
        "base_url": settings["base_url"],
        "cell_id": cell,
        "led_color": color,
        "code": code,
        "message": data.get("message") or "",
        "session_id": data.get("sessionId") or session_id,
    }


def rack_test(*, rack_or_cell_id: str, test_mode: int = 1) -> dict[str, Any]:
    """灯珠测试。test_mode：0取消 1RGB 2灯序 4警示灯 8感应。"""
    target = (rack_or_cell_id or "").strip()
    if not target:
        raise ValueError("请填写料架号或储位号")
    mode = int(test_mode)
    if mode not in (0, 1, 2, 4, 8):
        raise ValueError("测试模式无效")
    session_id = _session_id()
    settings = rack_settings()
    data = _post(
        "/api/RackMgr/RackTest",
        {"id": target, "testMode": mode, "interval": 0},
    )
    code = data.get("code")
    return {
        "ok": code == 0,
        "base_url": settings["base_url"],
        "id": target,
        "test_mode": mode,
        "code": code,
        "message": data.get("message") or "",
        "session_id": data.get("sessionId") or session_id,
    }
