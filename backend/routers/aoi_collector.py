"""AOI 终端采集接口（路径对齐 SwiftMOM，便于双写）。

现场配置：
- 上传数据URL 改为指向本 EMS，例如：
  http://<EMS电脑IP>:8000/swiftmom/api/createAOIData
- 登录 / 拼版 / 过站 可仍指向 SwiftMOM，也可改指向本机（本机透传）。

createAOIData：先写入 D:\\EMS-collector，再写入 EMS 业务库，再转发 SwiftMOM。
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from aoi_collector_db import init_collector_db, list_recent, stats
from aoi_collector_service import (
    backfill_from_collector_raw,
    handle_create_aoi_data,
    proxy_swiftmom,
)
from database import get_db
from system_auth import AuthPrincipal, require_admin_or_planner

router = APIRouter(tags=["AOI采集"])


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    if request.client and request.client.host:
        return request.client.host
    return ""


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
    "/swiftmom/api/clientLogin",
    methods=["GET", "POST"],
    include_in_schema=True,
)
async def api_client_login(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    return JSONResponse(proxy_swiftmom("clientLogin", body, forward_headers=_forward_headers(request)))


@router.api_route(
    "/swiftmom/api/getRelationPcbSeqAndSn",
    methods=["GET", "POST"],
)
async def api_get_relation(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    return JSONResponse(
        proxy_swiftmom("getRelationPcbSeqAndSn", body, forward_headers=_forward_headers(request))
    )


@router.api_route(
    "/swiftmom/api/checkRoute",
    methods=["GET", "POST"],
)
async def api_check_route(request: Request):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
    return JSONResponse(proxy_swiftmom("checkRoute", body, forward_headers=_forward_headers(request)))


@router.api_route(
    "/swiftmom/api/createAOIData",
    methods=["GET", "POST"],
)
async def api_create_aoi_data(
    request: Request,
    db: Session = Depends(get_db),
):
    body = await _read_body(request) if request.method == "POST" else dict(request.query_params)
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
    _principal: AuthPrincipal = Depends(require_admin_or_planner),
):
    """用 D 盘原始 AOI 报文重挂业务库（补机型/采购单，供生产进度）。"""
    return backfill_from_collector_raw(db, limit=limit)
