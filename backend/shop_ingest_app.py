"""产线热路径专用进程（与业务 API 隔离，对齐 aoi_ingest）。

承接：
- /api/process-scan/*  DIP/后焊/工序扫码
- /api/ate-machine/*   测试机推送

启动：uvicorn shop_ingest_app:app --host 127.0.0.1 --port 8892
网关把上述路径转到本进程；restart_api_only 不杀本进程。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from routers import ate_machine as ate_machine_router
from routers import process_scan

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("shop_ingest")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("shop ingest ready (process-scan + ate-machine)")
    yield


app = FastAPI(title="EMS Shop Ingest", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(process_scan.router)
app.include_router(ate_machine_router.router)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "role": "shop_ingest",
        "paths": ["/api/process-scan/*", "/api/ate-machine/*"],
    }


@app.get("/")
def root():
    return JSONResponse(
        {
            "service": "ems-shop-ingest",
            "paths": ["/api/process-scan/*", "/api/ate-machine/*"],
        }
    )
