"""本机网关：8888 入口分流。

- /swiftmom/* → AOI 采集进程（默认 8890）
- 其它 → 业务 API（默认 8891）

这样 AOI 入库/转发不再占用业务 API 的 worker，点明细不会被机台请求堵死。
"""
from __future__ import annotations

import logging
import os

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ems_gateway")

API_UPSTREAM = (os.environ.get("EMS_API_UPSTREAM") or "http://127.0.0.1:8891").rstrip("/")
AOI_UPSTREAM = (os.environ.get("EMS_AOI_UPSTREAM") or "http://127.0.0.1:8890").rstrip("/")
# 大报文/长转发：采集侧超时可略长；业务侧保持适中
_TIMEOUT = httpx.Timeout(connect=5.0, read=120.0, write=30.0, pool=10.0)
_client: httpx.AsyncClient | None = None


def _upstream(path: str) -> str:
    if (
        path.startswith("/swiftmom/")
        or path == "/swiftmom"
        or path.startswith("/api/aoi-collector/")
        or path == "/api/aoi-collector"
    ):
        return AOI_UPSTREAM
    return API_UPSTREAM


async def _proxy(request: Request) -> Response:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)
    base = _upstream(request.url.path)
    url = f"{base}{request.url.path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length", "transfer-encoding", "connection")
    }
    body = await request.body()
    try:
        upstream = await _client.request(
            request.method,
            url,
            headers=headers,
            content=body if body else None,
        )
    except httpx.RequestError as exc:
        logger.warning("gateway upstream fail %s %s: %s", request.method, url, exc)
        return Response(
            content='{"detail":"upstream unavailable"}'.encode("utf-8"),
            status_code=502,
            media_type="application/json",
        )
    excluded = {"content-encoding", "content-length", "transfer-encoding", "connection"}
    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in excluded}
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=out_headers,
        media_type=upstream.headers.get("content-type"),
    )


async def _health(_request: Request) -> Response:
    """网关自身探活；同时带上分流目标。"""
    return Response(
        content=(
            f'{{"status":"ok","role":"gateway","api":"{API_UPSTREAM}","aoi":"{AOI_UPSTREAM}"}}'
        ).encode("utf-8"),
        media_type="application/json",
    )


async def on_startup() -> None:
    global _client
    _client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)
    logger.info("gateway api=%s aoi=%s", API_UPSTREAM, AOI_UPSTREAM)


async def on_shutdown() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


app = Starlette(
    routes=[
        Route("/api/gateway-health", _health, methods=["GET"]),
        Route("/{path:path}", _proxy, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]),
        Route("/", _proxy, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]),
    ],
    on_startup=[on_startup],
    on_shutdown=[on_shutdown],
)
