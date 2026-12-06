import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from database import Base, SessionLocal, engine, get_db
import models  # noqa: F401 — 注册 ORM 元数据
from migrate import migrate
from system_auth import AuthPrincipal, require_system_auth
from routers import (
    aftersales,
    aoi_collector,
    auth,
    barcode_print,
    std_work_hours,
    work_instructions,
    customer_supply,
    engineering,
    finance,
    flow,
    hr,
    intelligence,
    laser,
    master,
    material_control,
    orders,
    org,
    outsource,
    packing,
    planning,
    pmc_agent,
    orchestrator,
    pre_production,
    process_scan,
    production,
    purchase,
    quality,
    rack,
    sales,
    scan,
    scheduling,
    pmc_command,
    pmc_clearance,
    pmc_today,
    mc_workbench,
    ship_plan,
    shipping,
    sync,
    todos,
    warehouse,
    shop_agents,
    shop_supplement,
)
from security_hardening import (
    check_api_auth,
    check_rate_limit,
    is_probe_path,
    security_cfg,
    security_headers,
)
from system_auth import token_must_change_password
from user_service import ensure_default_users

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 多 worker 启动时并发 create_all/migrate 会抢表锁拖垮整站。
    # 正式启动脚本会先单次跑 migrate.py，再设 EMS_SKIP_STARTUP_MIGRATE=1。
    import os as _os

    _skip_mig = (_os.environ.get("EMS_SKIP_STARTUP_MIGRATE") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if _skip_mig:
        logger.info("EMS_SKIP_STARTUP_MIGRATE=1：跳过启动期 create_all/migrate（已由发布脚本单次执行）")
    else:
        logger.warning(
            "启动期执行 create_all/migrate（建议用 restart/start 脚本先单次迁移）。"
            "多 worker 下可能锁表。"
        )
        Base.metadata.create_all(bind=engine)
        migrate()
    db = SessionLocal()
    try:
        ensure_default_users(db)
        from master_data_service import ensure_master_defaults

        ensure_master_defaults(db)
        from org_service import ensure_org_defaults

        ensure_org_defaults(db)
        db.commit()
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()
    yield


# 关闭公开 API 文档，降低被探测面
app = FastAPI(
    title="EMS",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.add_middleware(GZipMiddleware, minimum_size=500)
_sec = security_cfg()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_sec["cors_origins"],
    allow_origin_regex=_sec.get("cors_origin_regex"),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Auth-Token",
        "X-Api-Key",
        "X-ATE-Gate-Key",
        "Accept",
    ],
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path

    if is_probe_path(path):
        resp = JSONResponse(status_code=404, content={"detail": "Not Found"})
        security_headers(resp)
        return resp

    # 文档入口一律 404（即使误开也挡）
    if path in ("/docs", "/redoc", "/openapi.json", "/docs/", "/redoc/"):
        resp = JSONResponse(status_code=404, content={"detail": "Not Found"})
        security_headers(resp)
        return resp

    limited = check_rate_limit(request)
    if limited is not None:
        security_headers(limited)
        return limited

    denied = check_api_auth(request)
    if denied is not None:
        security_headers(denied)
        return denied

    response = await call_next(request)
    security_headers(response)
    return response


@app.middleware("http")
async def no_cache_html_and_classic(request: Request, call_next):
    """局域网浏览器易缓存旧壳页/classic 脚本，导致看起来像「没同步」。"""
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/api/"):
        # 进度数字（ATE 等）变更后禁止浏览器复用旧 JSON
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    elif (
        path in ("/", "/classic", "/classic/")
        or path.endswith(".html")
        or path.startswith("/classic/")
        or (path.startswith("/static/classic/") and path.endswith((".js", ".css", ".html")))
        or (
            not path.startswith(("/api/", "/assets/", "/static/", "/docs", "/redoc", "/openapi"))
            and "." not in path.rsplit("/", 1)[-1]
        )
    ):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


PASSWORD_CHANGE_SKIP = {
    "/api/auth/login",
    "/api/auth/status",
    "/api/auth/change-password",
    "/api/health",
}


@app.middleware("http")
async def enforce_password_change(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PASSWORD_CHANGE_SKIP:
        token = request.headers.get("X-Auth-Token") or request.query_params.get("access_token")
        # 与 parse_token 共用短缓存，避免每请求额外再开一次库连接
        if token and token_must_change_password(token):
            resp = JSONResponse(status_code=403, content={"detail": "请先修改初始密码"})
            security_headers(resp)
            return resp
    return await call_next(request)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    path = request.url.path or ""
    # 统一脱敏：5xx 不回内部信息；机台直推保留入库失败原因，便于现场排障
    if exc.status_code >= 500:
        if path.startswith("/api/ate-machine/") and isinstance(detail, str) and detail.strip():
            detail = detail.strip()[:300]
        else:
            detail = "服务暂时不可用"
    elif not isinstance(detail, (str, list, dict)):
        detail = "请求失败"
    resp = JSONResponse(status_code=exc.status_code, content={"detail": detail})
    security_headers(resp)
    return resp


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    resp = JSONResponse(status_code=422, content={"detail": "请求参数无效"})
    security_headers(resp)
    return resp


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("未处理异常 %s %s", request.method, request.url.path)
    path = request.url.path or ""
    detail = "服务暂时不可用"
    if path.startswith("/api/ate-machine/"):
        detail = f"入库失败: {exc}"[:300]
    resp = JSONResponse(status_code=500, content={"detail": detail})
    security_headers(resp)
    return resp


# 仅挂载流程图范围内 API（销售→齐套→客供/采购→入库→计划/派工→生产|委外→出货→退货→对账）
app.include_router(auth.router)
app.include_router(org.router)
app.include_router(hr.router)
app.include_router(master.router)
app.include_router(sales.router)
app.include_router(flow.router)
app.include_router(intelligence.router)
app.include_router(orders.router)
app.include_router(packing.router)
app.include_router(packing.public_router)
app.include_router(sync.router)
app.include_router(material_control.router)
app.include_router(engineering.router)
# 产线热路径 / AOI：网关模式下由独立进程承接（见 EMS_SKIP_*）
import os as _os

if (_os.environ.get("EMS_SKIP_SHOP_INGEST") or "").strip() not in ("1", "true", "yes"):
    app.include_router(process_scan.router)
else:
    logger.info("EMS_SKIP_SHOP_INGEST=1：本进程不挂载 /api/process-scan（由 shop_ingest 承接）")
app.include_router(scan.router)
app.include_router(laser.router)
from routers import ate_machine as ate_machine_router

# 机台 ATE 推送挂业务 API：不占扫码热路径；网关将 /api/ate-machine 指到本进程
app.include_router(ate_machine_router.router)
app.include_router(barcode_print.router)
app.include_router(std_work_hours.router)
app.include_router(work_instructions.router)
app.include_router(planning.router)
app.include_router(scheduling.router)
app.include_router(pmc_command.router)
app.include_router(pmc_clearance.router)
app.include_router(pmc_today.router)
app.include_router(mc_workbench.router)
app.include_router(ship_plan.router)
app.include_router(pmc_agent.router)
app.include_router(orchestrator.router)
app.include_router(shop_agents.router)
app.include_router(purchase.router)
app.include_router(customer_supply.router)
app.include_router(pre_production.router)
app.include_router(warehouse.router)
app.include_router(production.router)
app.include_router(shop_supplement.router)
app.include_router(todos.router)
app.include_router(outsource.router)
app.include_router(shipping.router)
app.include_router(aftersales.router)
app.include_router(finance.router)
app.include_router(quality.router)
app.include_router(rack.router)
# AOI 采集：/aoi/api/* 须在 SPA 兜底之前挂载，否则 POST 会被前端路由吃掉成 405
# 网关模式下由独立 aoi_ingest_app 承接，业务 API 不再挂载，避免机台流量占满 worker
if (_os.environ.get("EMS_SKIP_AOI_COLLECTOR") or "").strip() not in ("1", "true", "yes"):
    app.include_router(aoi_collector.router)
else:
    logger.info("EMS_SKIP_AOI_COLLECTOR=1：本进程不挂载 /aoi（由 aoi_ingest 承接）")

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

VUE_DIR = STATIC_DIR / "vue"
VUE_ASSETS = VUE_DIR / "assets"


@app.get("/assets/{asset_path:path}")
@app.head("/assets/{asset_path:path}")
def serve_vue_asset(asset_path: str):
    """Vue 构建产物。不用 Mount：与 /{full_path:path} 并存时部分环境下 /assets 会被 SPA 兜底吃掉成 404。"""
    root = VUE_ASSETS.resolve()
    if not root.is_dir():
        raise HTTPException(status_code=404, detail="Not Found")
    target = (root / asset_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Not Found") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(
        target,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


def _frontend_build_info() -> dict:
    """读 static/vue/build.json（前端每次 npm build 写入），本机/局域网同入口对齐用。"""
    import json

    path = (Path(__file__).parent / "static" / "vue" / "build.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "frontend_build": str(data.get("tag") or "").strip(),
                "frontend_built_at": str(data.get("at") or "").strip(),
            }
    except Exception:
        pass
    return {"frontend_build": "", "frontend_built_at": ""}


@app.get("/api/health")
def health():
    from database import get_data_revision

    fe = _frontend_build_info()
    # build_tag：确认 API 进程已加载本机最新 main.py；frontend_build：与页面守卫对齐
    return {
        "status": "ok",
        "rev": get_data_revision(),
        "build_tag": "bind-sub-prev-gate-20261128",
        "frontend_build": fe["frontend_build"] or "align-local-20251119",
        "frontend_built_at": fe["frontend_built_at"],
    }


@app.get("/api/order-by-barcode")
def api_order_by_barcode(
    barcode: str = Query("", min_length=0, description="板码或订单号"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """扫板码查全链路订单（挂在 main 顶层，不经过 /api/orders 子路由）。"""
    from order_barcode_lookup import lookup_order_by_barcode

    return lookup_order_by_barcode(db, barcode)


@app.get("/api/public/material-label/{record_id}")
def public_material_label(record_id: int):
    """物料标签公开详情（微信/扫码枪打开短链，无需登录）。"""
    from database import SessionLocal
    from material_inbound_service import get_material_label_public

    db = SessionLocal()
    try:
        item = get_material_label_public(db, record_id)
        if not item:
            raise HTTPException(status_code=404, detail="标签不存在")
        return {
            "record_id": item.get("record_id"),
            "customer_id": item.get("customer_id") or "",
            "material_code": item.get("material_code") or "",
            "material_name": item.get("material_name") or "",
            "spec": item.get("spec") or "",
            "lot_no": item.get("lot_no") or "",
            "qty": item.get("qty") or 0,
            "qty_text": item.get("qty_text") or "",
            "scan_text": item.get("scan_text") or "",
        }
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


@app.get("/p/ml/{record_id}", response_class=HTMLResponse)
def public_material_label_page(record_id: int):
    """微信扫码落地页：直接展示客户代码/品名等字段，无需复制。"""
    page = STATIC_DIR / "material_label_view.html"
    if not page.exists():
        raise HTTPException(status_code=404, detail="页面不存在")
    # 用同一静态页，由前端按路径取 id
    return FileResponse(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/classic")
@app.get("/classic/")
def classic_index():
    """经典壳已下线，统一进 Vue 流程图主流程。"""
    return RedirectResponse(url="/sales/flow")


@app.get("/")
def index():
    vue_index = VUE_DIR / "index.html"
    if vue_index.exists():
        return FileResponse(vue_index, headers={"Cache-Control": "no-cache"})
    classic_file = STATIC_DIR / "classic" / "index.html"
    if classic_file.exists():
        return FileResponse(classic_file)
    return {"status": "ok"}


def _serve_vue_spa():
    vue_index = VUE_DIR / "index.html"
    if vue_index.exists():
        return FileResponse(vue_index, headers={"Cache-Control": "no-cache"})
    raise HTTPException(status_code=404, detail="Not Found")


@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    """Vue history 模式：子路径刷新/直链需回退到 index.html。"""
    if full_path.startswith(("api/", "static/", "assets/", "classic/", "p/", "swiftmom/")):
        raise HTTPException(status_code=404, detail="Not Found")
    if full_path in ("docs", "redoc", "openapi.json"):
        raise HTTPException(status_code=404, detail="Not Found")
    return _serve_vue_spa()
