"""独立同步进程：与 uvicorn API 分离，避免 ICT/AOI/库管王写库时拖死请求。

用法（生产）:
  set EMS_SYNC_WORKER=1
  set EMS_DB=ems.db
  set EMS_USE_SQLITE=1
  .venv\\Scripts\\python.exe scripts\\run_sync_worker.py

API 进程建议:
  set EMS_SYNC_IN_API=0
  （PUT /api/sync/config 仍可改配置，但不会在 API 进程里启动重任务）
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("EMS_SYNC_WORKER", "1")
# 独立 worker 默认不走 DEV 禁同步
if os.environ.get("EMS_DEV_MODE", "").strip() in ("1", "true", "TRUE", "yes", "YES"):
    logging.warning("EMS_DEV_MODE=1 时 worker 不会调度任务；请取消 DEV 或只用 API 手工同步")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [sync-worker] %(message)s",
)
logger = logging.getLogger("sync_worker")


def main() -> int:
    from sync_scheduler import reload_scheduler, scheduler, shutdown_scheduler

    stop = {"flag": False}

    def _stop(*_args):
        stop["flag"] = True
        logger.info("收到退出信号，正在关闭调度器…")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    logger.info("启动同步 worker（BackgroundScheduler + 单线程池）")
    reload_scheduler()
    jobs = scheduler.get_jobs() if scheduler.running else []
    logger.info("已注册任务 %s 个：%s", len(jobs), [j.id for j in jobs])

    while not stop["flag"]:
        time.sleep(2)

    shutdown_scheduler()
    logger.info("同步 worker 已退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
