"""AOI 采集专用进程（与业务 API 隔离，避免入库拖死生产进度）。

启动：uvicorn aoi_ingest_app:app --host 0.0.0.0 --port 8890
由 start_local_windows.ps1 网关把 /aoi/* 转到本进程。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from aoi_collector_db import init_collector_db
from routers import aoi_collector

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("aoi_ingest")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_collector_db()
    logger.info("AOI ingest ready (collector db)")
    yield


app = FastAPI(title="EMS AOI Ingest", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(aoi_collector.router)


@app.get("/api/health")
def health():
    import aoi_sync

    return {
        "status": "ok",
        "role": "aoi_ingest",
        "aoi_sync_file": getattr(aoi_sync, "__file__", ""),
        "side_force": aoi_sync.side_from_program_name("A103-315401921-B-261112-1"),
        "has_force": hasattr(aoi_sync, "_force_side_from_program"),
    }


@app.get("/")
def root():
    return JSONResponse({"service": "ems-aoi-ingest", "paths": ["/aoi/api/*"]})
