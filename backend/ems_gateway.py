"""本机网关：8888 入口分流。

- /aoi/*、/api/aoi-collector/* → AOI 采集进程（默认 8891）
- /api/process-scan/* → 产线热路径（默认 8892）
- /api/ate-machine/* → 业务 API（默认 8897；机台推送，不占扫码口）
- 其它 → 业务 API（默认 8897；兼容 8896）

上游地址优先读 runtime/ems_upstreams.json（启动脚本每次写入），约 2 秒刷新。
业务 API 连接失败时自动探测 8897/8896，命中则自愈写回 upstreams，杜绝口子指错导致整站 502。
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ems_gateway")

# 现场标准口：与 start_local_windows / restart_api_only 一致
_DEFAULT_API = "http://127.0.0.1:8897"
_DEFAULT_AOI = "http://127.0.0.1:8891"
_DEFAULT_SHOP = "http://127.0.0.1:8892"
# 探测顺序：标准口优先，再兼容历史 8896
_API_CANDIDATES = (
    "http://127.0.0.1:8897",
    "http://127.0.0.1:8896",
)
_UPSTREAMS_FILE = Path(__file__).resolve().parent / "runtime" / "ems_upstreams.json"
# 大 Excel 解析/提交（万行级）需更长读写；过短会报 upstream unavailable
_TIMEOUT = httpx.Timeout(connect=5.0, read=300.0, write=120.0, pool=10.0)
_PROBE_TIMEOUT = httpx.Timeout(connect=1.0, read=2.0, write=2.0, pool=2.0)
_client: httpx.AsyncClient | None = None
_cache: dict[str, object] = {
    "api": _DEFAULT_API,
    "aoi": _DEFAULT_AOI,
    "shop": _DEFAULT_SHOP,
    "mtime": None,
    "checked": 0.0,
}
_api_live: dict[str, object] = {"base": "", "until": 0.0}


def _norm(url: object, fallback: str) -> str:
    text = str(url or "").strip().rstrip("/")
    return text or fallback


def _read_upstreams() -> tuple[str, str, str]:
    """文件 > 环境变量 > 默认。文件变更或缓存过期时重读。"""
    now = time.monotonic()
    checked = float(_cache.get("checked") or 0.0)
    try:
        file_mtime = _UPSTREAMS_FILE.stat().st_mtime if _UPSTREAMS_FILE.is_file() else None
    except OSError:
        file_mtime = None
    cached_mtime = _cache.get("mtime")
    if now - checked < 2.0 and file_mtime == cached_mtime:
        return str(_cache["api"]), str(_cache["aoi"]), str(_cache["shop"])

    api = _norm(os.environ.get("EMS_API_UPSTREAM"), _DEFAULT_API)
    aoi = _norm(os.environ.get("EMS_AOI_UPSTREAM"), _DEFAULT_AOI)
    shop = _norm(os.environ.get("EMS_SHOP_UPSTREAM"), _DEFAULT_SHOP)
    if file_mtime is not None:
        try:
            data = json.loads(_UPSTREAMS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                # 文件优先，覆盖环境残留
                api = _norm(data.get("api"), api)
                aoi = _norm(data.get("aoi"), aoi)
                # 旧文件无 shop 时回落到默认产线口
                shop = _norm(data.get("shop"), shop)
        except Exception as exc:
            logger.warning("gateway upstreams file read fail: %s", exc)

    prev = (str(_cache.get("api")), str(_cache.get("aoi")), str(_cache.get("shop")))
    _cache["api"] = api
    _cache["aoi"] = aoi
    _cache["shop"] = shop
    _cache["mtime"] = file_mtime
    _cache["checked"] = now
    if prev != (api, aoi, shop):
        logger.info("gateway upstreams api=%s aoi=%s shop=%s", api, aoi, shop)
    return api, aoi, shop


def _persist_api_upstream(api: str) -> None:
    """自愈：把探测到的活 API 写回 upstreams，避免持续 502。"""
    api = _norm(api, _DEFAULT_API)
    try:
        _UPSTREAMS_FILE.parent.mkdir(parents=True, exist_ok=True)
        data: dict = {}
        if _UPSTREAMS_FILE.is_file():
            try:
                raw = json.loads(_UPSTREAMS_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except Exception:
                data = {}
        cur = _norm(data.get("api"), "")
        if cur == api:
            return
        data["api"] = api
        data["aoi"] = _norm(data.get("aoi"), _DEFAULT_AOI)
        data["shop"] = _norm(data.get("shop"), _DEFAULT_SHOP)
        data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        data["healed_by"] = "ems_gateway"
        _UPSTREAMS_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        _cache["api"] = api
        _cache["checked"] = 0.0
        _cache["mtime"] = None
        logger.warning("gateway healed api upstream -> %s (wrote %s)", api, _UPSTREAMS_FILE)
    except Exception as exc:
        logger.warning("gateway heal write fail: %s", exc)


def _upstream(path: str) -> tuple[str, str]:
    """返回 (base, role)，role 为 api/aoi/shop。"""
    api, aoi, shop = _read_upstreams()
    if (
        path.startswith("/aoi/")
        or path == "/aoi"
        or path.startswith("/api/aoi-collector/")
        or path == "/api/aoi-collector"
    ):
        return aoi, "aoi"
    if path.startswith("/api/process-scan/") or path == "/api/process-scan":
        return shop, "shop"
    # 短时记住已探测到的活 API，减少反复失败；并回写错误配置
    live = str(_api_live.get("base") or "").strip()
    until = float(_api_live.get("until") or 0.0)
    if live and time.monotonic() < until:
        if live != api:
            _persist_api_upstream(live)
        return live, "api"
    return api, "api"


async def _probe_api_base(client: httpx.AsyncClient, preferred: str) -> str | None:
    """探测 preferred + 候选口，返回第一个健康的 API base。"""
    seen: set[str] = set()
    ordered: list[str] = []
    for u in (preferred, *_API_CANDIDATES):
        u = _norm(u, "")
        if not u or u in seen:
            continue
        seen.add(u)
        ordered.append(u)
    for base in ordered:
        try:
            r = await client.get(f"{base}/api/health", timeout=_PROBE_TIMEOUT)
            if r.status_code < 500:
                return base
        except httpx.RequestError:
            continue
    return None


async def _proxy(request: Request) -> Response:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)
    base, role = _upstream(request.url.path)
    url = f"{base}{request.url.path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length", "transfer-encoding", "connection")
    }
    client_host = request.client.host if request.client else ""
    if client_host:
        prior = (headers.get("x-forwarded-for") or "").strip()
        headers["x-forwarded-for"] = f"{prior}, {client_host}" if prior else client_host
        headers["x-real-ip"] = client_host
    body = await request.body()
    client = _client

    async def _do(target_base: str) -> httpx.Response:
        target = f"{target_base}{request.url.path}"
        if request.url.query:
            target = f"{target}?{request.url.query}"
        return await client.request(
            request.method,
            target,
            headers=headers,
            content=body if body else None,
        )

    try:
        upstream = await _do(base)
    except httpx.RequestError as exc:
        logger.warning("gateway upstream fail %s %s: %s", request.method, url, exc)
        _cache["checked"] = 0.0  # 下次立刻重读配置
        if role == "api":
            healed = await _probe_api_base(client, base)
            if healed and healed != base:
                _persist_api_upstream(healed)
                _api_live["base"] = healed
                _api_live["until"] = time.monotonic() + 30.0
                try:
                    upstream = await _do(healed)
                except httpx.RequestError as exc2:
                    logger.warning("gateway healed retry fail %s: %s", healed, exc2)
                    return Response(
                        content=(
                            f'{{"detail":"upstream unavailable","upstream":"{base}",'
                            f'"tried":"{healed}"}}'
                        ).encode("utf-8"),
                        status_code=502,
                        media_type="application/json",
                    )
            else:
                _api_live["base"] = ""
                _api_live["until"] = 0.0
                return Response(
                    content=f'{{"detail":"upstream unavailable","upstream":"{base}"}}'.encode(
                        "utf-8"
                    ),
                    status_code=502,
                    media_type="application/json",
                )
        else:
            return Response(
                content=f'{{"detail":"upstream unavailable","upstream":"{base}"}}'.encode("utf-8"),
                status_code=502,
                media_type="application/json",
            )
    # 产线待做/最近列表偶发 5xx 时，降级为空列表，避免工位页一直转圈；扫码 POST 原样透传
    path = request.url.path or ""
    if (
        role == "shop"
        and request.method.upper() == "GET"
        and upstream.status_code >= 500
        and (
            path.startswith("/api/process-scan/waiting")
            or path.startswith("/api/process-scan/recent")
        )
    ):
        logger.warning(
            "gateway degrade shop %s %s -> empty items (upstream %s)",
            request.method,
            path,
            upstream.status_code,
        )
        return Response(
            content=b'{"items":[]}',
            status_code=200,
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
    api, aoi, shop = _read_upstreams()
    live = str(_api_live.get("base") or "")
    return Response(
        content=(
            f'{{"status":"ok","role":"gateway","api":"{api}","aoi":"{aoi}",'
            f'"shop":"{shop}","api_live":"{live}"}}'
        ).encode("utf-8"),
        media_type="application/json",
    )


async def on_startup() -> None:
    global _client
    _client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)
    api, aoi, shop = _read_upstreams()
    # 启动时主动探测，避免配置写错立刻 502
    try:
        healed = await _probe_api_base(_client, api)
        if healed and healed != api:
            _persist_api_upstream(healed)
            api = healed
            _api_live["base"] = healed
            _api_live["until"] = time.monotonic() + 60.0
        elif healed:
            _api_live["base"] = healed
            _api_live["until"] = time.monotonic() + 60.0
    except Exception as exc:
        logger.warning("gateway startup probe fail: %s", exc)
    logger.info("gateway ready api=%s aoi=%s shop=%s file=%s", api, aoi, shop, _UPSTREAMS_FILE)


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
