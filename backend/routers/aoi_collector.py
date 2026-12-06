"""AOI 终端采集接口（本厂 EMS）。

现场机台配置根地址：
  http://192.168.110.236:8888/aoi/api

  http://192.168.110.236:8888/aoi/api/clientLogin
  http://192.168.110.236:8888/aoi/api/getRelationPcbSeqAndSn
  http://192.168.110.236:8888/aoi/api/checkRoute
  http://192.168.110.236:8888/aoi/api/createAOIData

local_mes_enabled=True：登录/拼版/过站由 EMS 本地处理。
DIP 炉后合格 → 后焊；SMT-AOI 站位 → aoi_board_results。

鉴权：createAOIData / checkRoute / getRelation 保持机台免登录。
改成系统 Token 会停线。加固只改配置备注，不改这几个采集口。
配置见 srm_config.json → aoi_collector.remark。
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from aoi_collector_db import init_collector_db, list_recent, stats
from aoi_collector_service import (
    backfill_from_collector_raw,
    handle_check_route,
    handle_client_login,
    handle_create_aoi_data,
    handle_get_relation,
)
from database import get_db
from system_auth import AuthPrincipal, require_admin, require_admin_or_planner

router = APIRouter(tags=["AOI采集"])


def _client_ip(request: Request) -> str:
    """优先真实机台 IP（网关写入的 X-Real-IP / X-Forwarded-For），跳过本机回环。"""
    candidates: list[str] = []
    real = (request.headers.get("x-real-ip") or "").strip()
    if real:
        candidates.append(real)
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        candidates.extend(p.strip() for p in forwarded.split(",") if p.strip())
    if request.client and request.client.host:
        candidates.append(request.client.host)
    for ip in candidates:
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        if ip and ip not in ("127.0.0.1", "::1", "localhost"):
            return ip
    return candidates[0] if candidates else ""


def _forward_headers(request: Request) -> dict[str, str]:
    keep = {}
    for name in ("token", "authorization", "cookie", "user-agent"):
        val = request.headers.get(name)
        if val:
            keep[name] = val
    return keep


async def _read_body(request: Request) -> Any:
    try:
        return await request.json()
    except Exception:
        form = await request.form()
        if form:
            return {k: form.get(k) for k in form.keys()}
        raw = (await request.body()).decode("utf-8", "replace").strip()
        return {"_text": raw} if raw else {}


@router.api_route(
    "/aoi/api/clientLogin",
    methods=["GET", "POST"],
    include_in_schema=True,
)
async def api_client_login(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    import logging

    logging.getLogger("aoi_ingest").info(
        "clientLogin ip=%s body_keys=%s userNo=%s",
        _client_ip(request),
        list(body.keys()) if isinstance(body, dict) else type(body).__name__,
        (body or {}).get("userNo") if isinstance(body, dict) else "",
    )
    return JSONResponse(handle_client_login(body))


@router.api_route(
    "/aoi/api/getRelationPcbSeqAndSn",
    methods=["GET", "POST"],
)
async def api_get_relation(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    import logging

    logging.getLogger("aoi_ingest").info(
        "getRelation ip=%s keys=%s",
        _client_ip(request),
        list(body.keys()) if isinstance(body, dict) else type(body).__name__,
    )
    return JSONResponse(handle_get_relation(body))


@router.api_route(
    "/aoi/api/checkRoute",
    methods=["GET", "POST"],
)
async def api_check_route(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    import logging

    logging.getLogger("aoi_ingest").info(
        "checkRoute ip=%s keys=%s",
        _client_ip(request),
        list(body.keys()) if isinstance(body, dict) else type(body).__name__,
    )
    return JSONResponse(handle_check_route(body))


@router.api_route(
    "/aoi/api/createAOIData",
    methods=["GET", "POST"],
)
async def api_create_aoi_data(
    request: Request,
    db: Session = Depends(get_db),
):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    import logging

    logging.getLogger("aoi_ingest").info(
        "createAOIData ip=%s ctype=%s keys=%s",
        _client_ip(request),
        request.headers.get("content-type"),
        list(body.keys()) if isinstance(body, dict) else type(body).__name__,
    )
    out = handle_create_aoi_data(
        db,
        body,
        client_ip=_client_ip(request),
        forward_headers=_forward_headers(request),
    )
    return JSONResponse(out)


@router.get("/api/aoi-collector/status")
def api_collector_status(
    _principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    init_collector_db()
    return stats()


@router.get("/api/aoi-collector/recent")
def api_collector_recent(
    limit: int = 50,
    _principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    return {"items": list_recent(limit)}


@router.post("/api/aoi-collector/backfill")
def api_collector_backfill(
    limit: int = 500,
    db: Session = Depends(get_db),
    _principal: AuthPrincipal = Depends(require_admin),
):
    """用 D 盘原始 AOI 报文重挂业务库（补机型/采购单，供生产进度）。仅管理员。"""
    return backfill_from_collector_raw(db, limit=limit)
