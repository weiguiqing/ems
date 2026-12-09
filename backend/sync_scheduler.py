import logging
import os

from apscheduler.executors.pool import ThreadPoolExecutor as ApsThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from config import load_config
from database import SessionLocal
from srm_sync import sync_srm_orders
from warehouse_sync import sync_warehouse_materials

logger = logging.getLogger(__name__)

# 同步任务进线程池，避免堵死 API 事件循环。
# workers=2：ATE 与 ICT 可并行（Postgres）；单任务仍 max_instances=1 防同任务叠跑。
_SYNC_EXECUTORS = {"default": ApsThreadPoolExecutor(2)}
_SYNC_JOB_DEFAULTS = {
    "coalesce": True,
    "max_instances": 1,
    "misfire_grace_time": 600,
}
scheduler = BackgroundScheduler(executors=_SYNC_EXECUTORS, job_defaults=_SYNC_JOB_DEFAULTS)

SRM_JOB_ID = "srm_sync"
WAREHOUSE_JOB_ID = "warehouse_sync"
AOI_JOB_ID = "aoi_sync"
PRE_OVEN_AOI_JOB_ID = "pre_oven_aoi_sync"
ICT_JOB_ID = "ict_sync"
ATE_JOB_ID = "ate_sync"
ENJIU_ATS_JOB_ID = "enjiu_ats_sync"
TTS_LASER_JOB_ID = "tts_laser_sync"
DEVICE_RETENTION_JOB_ID = "device_data_retention"
WANG123_LEGACY_JOB_ID = "wang123_legacy_sync"
QA_MONTHLY_JOB_ID = "qa_monthly_sync"
BARCODE_PRINT_JOB_ID = "barcode_print_sync"
KUGUANWANG_SALES_JOB_ID = "kuguanwang_sales_sync"  # 兼容旧 id，注册时改挂日链路
KUGUANWANG_DAILY_JOB_ID = "kuguanwang_daily_sync"
PMC_AUTO_JOB_ID = "pmc_auto_processor"
# 恩玖 ATS 相对菲利斯 ICT 错开，避免同秒抢盘/抢库
ENJIU_ATS_OFFSET_SEC = 120
# 条码打印相对其它 SMB 任务错开，避免同秒抢资材盘
BARCODE_PRINT_OFFSET_SEC = 90


def _env_truthy(name: str, default: str = "") -> bool:
    return (os.environ.get(name, default) or "").strip().lower() in ("1", "true", "yes", "on")


def sync_allowed_in_this_process() -> bool:
    """独立 worker 设 EMS_SYNC_WORKER=1；API 设 EMS_SYNC_IN_API=0 禁止在本进程跑重同步。"""
    if _env_truthy("EMS_DEV_MODE"):
        return False
    if _env_truthy("EMS_SYNC_WORKER"):
        return True
    # 显式关闭：API 进程不跑定时同步
    if "EMS_SYNC_IN_API" in os.environ and not _env_truthy("EMS_SYNC_IN_API", "0"):
        return False
    return True


def _wrap_job(name: str, fn):
    """统一日志；同步函数由 BackgroundScheduler + ThreadPool 执行。"""

    def _runner(*args, **kwargs):
        logger.info("同步任务开始：%s", name)
        try:
            return fn(*args, **kwargs)
        finally:
            logger.info("同步任务结束：%s", name)

    _runner.__name__ = getattr(fn, "__name__", name)
    return _runner


def scheduled_wang123_legacy_sync():
    cfg = load_config()
    wcfg = cfg.get("wang123_legacy") or {}
    if not wcfg.get("auto_sync_enabled", False):
        return
    from wang123_client import Wang123Client
    from wang123_packing_sync import sync_packaged_from_wang123

    db = SessionLocal()
    try:
        client = Wang123Client(
            api_base=wcfg.get("api_base") or "https://zym.wang123.online",
            username=wcfg.get("username") or "blue",
            password=wcfg.get("password") or "blue1",
            token=Wang123Client.load_token(),
        )
        result = sync_packaged_from_wang123(
            db,
            client,
            full=True,
            default_status=wcfg.get("default_scan_status") or "shipped",
        )
        logger.info("旧站包装同步: %s", result.get("message") or result)
    except Exception as exc:
        logger.warning("旧站包装定时同步跳过/失败: %s", exc)
    finally:
        db.close()


def scheduled_sync():
    """SRM 同步（原 async，改为同步以便进线程池）。"""
    cfg = load_config()
    if not cfg.get("auto_sync_enabled", True):
        return
    db = SessionLocal()
    try:
        import asyncio

        asyncio.run(sync_srm_orders(db))
    except Exception:
        logger.exception("定时同步失败")
    finally:
        db.close()


def scheduled_warehouse_sync():
    cfg = load_config()
    if not cfg.get("warehouse_auto_sync_enabled", False):
        return
    db = SessionLocal()
    try:
        sync_warehouse_materials(db)
        db.commit()
    except Exception:
        logger.exception("仓库共享盘同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_aoi_sync():
    cfg = load_config()
    aoi = cfg.get("aoi") or {}
    if not aoi.get("auto_sync_enabled", False):
        return
    db = SessionLocal()
    try:
        from aoi_sync import sync_aoi_from_share
        from laser_service import rematch_aoi_to_laser

        sync_aoi_from_share(db, force_all=False)
        rematch_aoi_to_laser(db)
        db.commit()
    except Exception:
        logger.exception("AOI 定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_pre_oven_aoi_sync():
    cfg = load_config()
    pre = cfg.get("pre_oven_aoi") or {}
    if not pre.get("auto_sync_enabled", False):
        return
    db = SessionLocal()
    try:
        from pre_oven_aoi_sync import sync_pre_oven_aoi_from_share

        sync_pre_oven_aoi_from_share(db, force_all=False)
        db.commit()
    except Exception:
        logger.exception("炉前 AOI 定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_ict_sync():
    cfg = load_config()
    ict = cfg.get("ict") or {}
    if not ict.get("auto_sync_enabled", False):
        return
    from ict_sync import mark_ict_sync_ran, should_run_ict_sync

    ok, reason = should_run_ict_sync(ict)
    if not ok:
        logger.info("ICT 定时同步跳过：%s", reason)
        return
    logger.info("ICT 定时同步开始：%s", reason)
    db = SessionLocal()
    try:
        from ict_sync import rematch_ict_to_laser, sync_ict_from_shares

        sync_ict_from_shares(db, force_all=False)
        rematch_ict_to_laser(db)
        db.commit()
        mark_ict_sync_ran()
    except Exception:
        logger.exception("ICT 定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_ate_sync():
    cfg = load_config()
    ate = cfg.get("ate") or {}
    if not ate.get("auto_sync_enabled", False):
        return
    logger.info("ATE 定时同步开始")
    db = SessionLocal()
    try:
        from ate_sync import sync_ate_from_shares

        sync_ate_from_shares(db, force_all=False)
        db.commit()
    except Exception:
        logger.exception("ATE 定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_enjiu_ats_sync():
    """恩玖 ATS：与菲利斯同时间窗，调度错开约 2 分钟。"""
    cfg = load_config()
    ats = cfg.get("enjiu_ats") or {}
    if not ats.get("auto_sync_enabled", False):
        return
    from enjiu_ats_sync import (
        mark_enjiu_ats_sync_ran,
        should_run_enjiu_ats_sync,
        sync_enjiu_ats_from_shares,
    )
    from ict_sync import rematch_ict_to_laser

    ok, reason = should_run_enjiu_ats_sync()
    if not ok:
        logger.info("恩玖 ATS 定时同步跳过：%s", reason)
        return
    logger.info("恩玖 ATS 定时同步开始：%s", reason)
    db = SessionLocal()
    try:
        sync_enjiu_ats_from_shares(db, force_all=False)
        rematch_ict_to_laser(db)
        db.commit()
        mark_enjiu_ats_sync_ran()
    except Exception:
        logger.exception("恩玖 ATS 定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_qa_monthly_sync():
    cfg = load_config()
    qa = cfg.get("qa_monthly") or {}
    if not qa.get("auto_sync_enabled", False):
        return
    logger.info("品质月报定时同步开始")
    db = SessionLocal()
    try:
        from qa_monthly_sync import sync_qa_monthly_from_share

        summary = sync_qa_monthly_from_share(db, trigger="scheduler")
        db.commit()
        logger.info(
            "品质月报定时同步完成：scanned=%s parsed=%s skipped=%s errors=%s",
            summary.get("scanned"),
            summary.get("parsed"),
            summary.get("skipped"),
            summary.get("errors"),
        )
    except Exception:
        logger.exception("品质月报定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_kuguanwang_daily_sync():
    """库管王日链路：启用 BOM → 销售增量(最新开单日) → 未绑行回绑。默认 07:00。

    min_doc_date 配置仅作首次起点；本地已有库管王单后按 max(doc_date) 增量，不再每天从首次日期全量重扫。
    """
    cfg = load_config()
    bom_cfg = cfg.get("kuguanwang_bom") or {}
    sales_cfg = cfg.get("kuguanwang_sales") or {}
    bom_on = bool(bom_cfg.get("auto_sync_enabled", False))
    sales_on = bool(sales_cfg.get("auto_sync_enabled", False))
    if not bom_on and not sales_on:
        return

    from kuguanwang_client import KuguanwangClient
    from kuguanwang_master_sync import sync_boms
    from kuguanwang_sales_sync import (
        backfill_bom_customers_from_sales,
        backfill_so_customer_codes,
        rebind_unbound_sales_lines,
        resolve_sales_sync_min_doc_date,
        sync_sales_orders,
    )

    bootstrap_min = (sales_cfg.get("min_doc_date") or "2026-11-23").strip()[:10]
    # 回绑仍用首次起点，避免「BOM 后到」的旧未绑行被增量窗口漏掉
    rebind_min = bootstrap_min
    summary: dict = {"bootstrap_min": bootstrap_min}
    db = SessionLocal()
    client = KuguanwangClient(timeout=180)
    try:
        if bom_on:
            bom_result = sync_boms(
                db,
                client,
                page_size=max(20, int(bom_cfg.get("page_size") or 100)),
                max_pages=int(bom_cfg.get("max_pages") or 0),
                with_details=bool(bom_cfg.get("with_details", True)),
                commit_every=max(5, int(bom_cfg.get("commit_every") or 10)),
            )
            db.commit()
            summary["boms"] = bom_result
            logger.info("库管王 BOM 同步完成: %s", bom_result)

        if sales_on:
            floor = resolve_sales_sync_min_doc_date(
                db,
                bootstrap_min,
                incremental=bool(sales_cfg.get("incremental", True)),
            )
            min_doc_date = floor["min_doc_date"]
            summary["sales_floor"] = floor
            logger.info(
                "库管王销售增量起点 mode=%s min_doc_date=%s local_max=%s",
                floor.get("mode"),
                min_doc_date,
                floor.get("local_max_doc_date") or "-",
            )
            sales_result = sync_sales_orders(
                db,
                client,
                page_size=max(10, int(sales_cfg.get("page_size") or 50)),
                with_details=bool(sales_cfg.get("with_details", True)),
                min_doc_date=min_doc_date,
            )
            bf = backfill_bom_customers_from_sales(db)
            cc = backfill_so_customer_codes(db)
            db.commit()
            sales_result["bom_backfill"] = bf
            sales_result["customer_code_backfill"] = cc
            sales_result["sync_mode"] = floor.get("mode")
            summary["sales"] = sales_result
            logger.info("库管王销售订单同步完成: %s", sales_result)

        # BOM 或销售任一跑过都回绑，消化「BOM 后到」的未绑行
        rebind = rebind_unbound_sales_lines(db, min_doc_date=rebind_min)
        db.commit()
        summary["rebind"] = rebind
        logger.info("库管王日链路完成: %s", summary)
    except Exception:
        db.rollback()
        logger.exception("库管王日链路同步失败")
    finally:
        db.close()
        client.close()


def scheduled_kuguanwang_sales_sync():
    """兼容旧入口：转日链路。"""
    scheduled_kuguanwang_daily_sync()


def scheduled_barcode_print_sync():
    cfg = load_config()
    bp = cfg.get("barcode_print") or {}
    if not bp.get("auto_sync_enabled", False):
        return
    # 现场约定：每天定点增量，只补当天打印、不覆盖已有，急用走手工录入
    skip_existing = bool(bp.get("skip_existing", True))
    only_today = bool(bp.get("only_today", True))
    logger.info(
        "条码打印登记定时同步开始（skip_existing=%s only_today=%s）",
        skip_existing,
        only_today,
    )
    db = SessionLocal()
    try:
        from barcode_print_service import sync_barcode_print_from_share

        root = (bp.get("root_path") or "").strip() or None
        summary = sync_barcode_print_from_share(
            db,
            root=root,
            skip_existing=skip_existing,
            only_today=only_today,
        )
        db.commit()
        logger.info(
            "条码打印登记定时同步完成：day=%s files=%s upserted=%s skipped=%s ranges=%s errors=%s",
            summary.get("only_printed_date"),
            summary.get("files"),
            summary.get("upserted"),
            summary.get("skipped"),
            summary.get("ranges"),
            summary.get("errors"),
        )
    except Exception:
        logger.exception("条码打印登记定时同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_tts_laser_sync():
    cfg = load_config()
    tts = cfg.get("tts") or {}
    if not tts.get("auto_sync_enabled", False):
        return
    db = SessionLocal()
    try:
        from tts_laser_sync import sync_laser_from_tts

        sync_laser_from_tts(db, rematch=True, created_by="tts-scheduler")
        db.commit()
    except Exception:
        logger.exception("TTS 镭雕同步失败")
        db.rollback()
    finally:
        db.close()


def scheduled_device_data_retention():
    """夜间清理设备冷数据：sync 去重文件 + 板测冷热归档 + ANALYZE。"""
    db = SessionLocal()
    try:
        from device_board_archive import analyze_device_tables, archive_cold_board_results
        from device_data_retention import purge_old_sync_files

        purge_old_sync_files(db)
        archive_cold_board_results(db)
        analyze_device_tables(db)
    except Exception:
        logger.exception("设备数据保留清理失败")
        db.rollback()
    finally:
        db.close()


def _sync_warmup_next_run():
    """启动后延迟首轮 SMB/重同步，避免刚起来就被 ICT/AOI 拖死或锁库。"""
    from datetime import datetime, timedelta

    sec = int(os.environ.get("EMS_SYNC_WARMUP_SEC", "120") or "120")
    sec = max(0, min(sec, 3600))
    return datetime.now() + timedelta(seconds=sec)


def reload_scheduler() -> None:
    """按当前配置启动、更新或关闭定时同步任务。"""
    if _env_truthy("EMS_DEV_MODE") or not sync_allowed_in_this_process():
        if scheduler.running:
            for job in list(scheduler.get_jobs()):
                scheduler.remove_job(job.id)
            logger.info(
                "已跳过定时同步（EMS_DEV_MODE=%s EMS_SYNC_WORKER=%s EMS_SYNC_IN_API=%s）",
                os.environ.get("EMS_DEV_MODE", ""),
                os.environ.get("EMS_SYNC_WORKER", ""),
                os.environ.get("EMS_SYNC_IN_API", ""),
            )
        else:
            logger.info("本进程不跑定时同步（生产请用 scripts/run_sync_worker.py）")
        return

    cfg = load_config()
    warmup_at = _sync_warmup_next_run()
    logger.info("定时同步首轮将不早于 %s 执行（EMS_SYNC_WARMUP_SEC）", warmup_at.strftime("%H:%M:%S"))

    if cfg.get("auto_sync_enabled", True):
        hour = int(cfg.get("sync_daily_hour", 9))
        minute = int(cfg.get("sync_daily_minute", 0))
        scheduler.add_job(
            _wrap_job("srm", scheduled_sync),
            CronTrigger(hour=hour, minute=minute, timezone="Asia/Shanghai"),
            id=SRM_JOB_ID,
            replace_existing=True,
        )
        logger.info("SRM 定时同步已重载，每天 %02d:%02d（Asia/Shanghai）", hour, minute)
    elif scheduler.get_job(SRM_JOB_ID):
        scheduler.remove_job(SRM_JOB_ID)
        logger.info("SRM 定时同步已关闭")

    if cfg.get("warehouse_auto_sync_enabled", False):
        wh_interval = cfg.get("warehouse_sync_interval_minutes", 120)
        scheduler.add_job(
            _wrap_job("warehouse", scheduled_warehouse_sync),
            "interval",
            minutes=wh_interval,
            id=WAREHOUSE_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("仓库共享盘定时同步已重载，间隔 %s 分钟", wh_interval)
    elif scheduler.get_job(WAREHOUSE_JOB_ID):
        scheduler.remove_job(WAREHOUSE_JOB_ID)
        logger.info("仓库共享盘定时同步已关闭")

    aoi = cfg.get("aoi") or {}
    if aoi.get("auto_sync_enabled", False):
        aoi_interval = int(aoi.get("sync_interval_minutes") or 15)
        scheduler.add_job(
            _wrap_job("aoi", scheduled_aoi_sync),
            "interval",
            minutes=max(5, aoi_interval),
            id=AOI_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("AOI 定时同步已重载，间隔 %s 分钟", aoi_interval)
    elif scheduler.get_job(AOI_JOB_ID):
        scheduler.remove_job(AOI_JOB_ID)
        logger.info("AOI 定时同步已关闭")

    pre_oven = cfg.get("pre_oven_aoi") or {}
    if pre_oven.get("auto_sync_enabled", False):
        pre_interval = int(pre_oven.get("sync_interval_minutes") or 5)
        scheduler.add_job(
            _wrap_job("pre_oven_aoi", scheduled_pre_oven_aoi_sync),
            "interval",
            minutes=max(1, pre_interval),
            id=PRE_OVEN_AOI_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("炉前 AOI 定时同步已重载，间隔 %s 分钟", pre_interval)
    elif scheduler.get_job(PRE_OVEN_AOI_JOB_ID):
        scheduler.remove_job(PRE_OVEN_AOI_JOB_ID)
        logger.info("炉前 AOI 定时同步已关闭")

    ict = cfg.get("ict") or {}
    if ict.get("auto_sync_enabled", False):
        ict_interval = max(1, int(ict.get("sync_interval_minutes") or 10))
        scheduler.add_job(
            _wrap_job("ict", scheduled_ict_sync),
            "interval",
            minutes=ict_interval,
            id=ICT_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info(
            "ICT 定时同步已重载，间隔 %s 分钟（含时间窗/午休降频）",
            ict_interval,
        )
    elif scheduler.get_job(ICT_JOB_ID):
        scheduler.remove_job(ICT_JOB_ID)
        logger.info("ICT 定时同步已关闭")

    ate = cfg.get("ate") or {}
    if ate.get("auto_sync_enabled", False):
        ate_interval = max(1, int(ate.get("sync_interval_minutes") or 10))
        scheduler.add_job(
            _wrap_job("ate", scheduled_ate_sync),
            "interval",
            minutes=ate_interval,
            id=ATE_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("ATE 定时同步已重载，间隔 %s 分钟", ate_interval)
    elif scheduler.get_job(ATE_JOB_ID):
        scheduler.remove_job(ATE_JOB_ID)
        logger.info("ATE 定时同步已关闭")

    ats = cfg.get("enjiu_ats") or {}
    if ats.get("auto_sync_enabled", False):
        from datetime import timedelta

        ict_interval = max(1, int((cfg.get("ict") or {}).get("sync_interval_minutes") or 10))
        ats_start = warmup_at + timedelta(seconds=ENJIU_ATS_OFFSET_SEC)
        scheduler.add_job(
            _wrap_job("enjiu_ats", scheduled_enjiu_ats_sync),
            "interval",
            minutes=ict_interval,
            id=ENJIU_ATS_JOB_ID,
            replace_existing=True,
            next_run_time=ats_start,
        )
        logger.info(
            "恩玖 ATS 定时同步已重载，间隔 %s 分钟，相对 ICT 错开 %ss",
            ict_interval,
            ENJIU_ATS_OFFSET_SEC,
        )
    elif scheduler.get_job(ENJIU_ATS_JOB_ID):
        scheduler.remove_job(ENJIU_ATS_JOB_ID)
        logger.info("恩玖 ATS 定时同步已关闭")

    w123 = cfg.get("wang123_legacy") or {}
    if w123.get("auto_sync_enabled", False):
        w_interval = max(15, int(w123.get("sync_interval_minutes") or 30))
        scheduler.add_job(
            _wrap_job("wang123", scheduled_wang123_legacy_sync),
            "interval",
            minutes=w_interval,
            id=WANG123_LEGACY_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("旧站包装定时同步已重载，间隔 %s 分钟（需有效登录 token）", w_interval)
    elif scheduler.get_job(WANG123_LEGACY_JOB_ID):
        scheduler.remove_job(WANG123_LEGACY_JOB_ID)
        logger.info("旧站包装定时同步已关闭")

    tts = cfg.get("tts") or {}
    if tts.get("auto_sync_enabled", False):
        tts_interval = int(tts.get("sync_interval_minutes") or 60)
        scheduler.add_job(
            _wrap_job("tts_laser", scheduled_tts_laser_sync),
            "interval",
            minutes=max(15, tts_interval),
            id=TTS_LASER_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("TTS 镭雕定时同步已重载，间隔 %s 分钟", max(15, tts_interval))
    elif scheduler.get_job(TTS_LASER_JOB_ID):
        scheduler.remove_job(TTS_LASER_JOB_ID)
        logger.info("TTS 镭雕定时同步已关闭")

    bp = cfg.get("barcode_print") or {}
    if bp.get("auto_sync_enabled", False):
        bp_hour = int(bp.get("sync_daily_hour", 22))
        bp_minute = int(bp.get("sync_daily_minute", 0))
        scheduler.add_job(
            _wrap_job("barcode_print", scheduled_barcode_print_sync),
            CronTrigger(hour=bp_hour, minute=bp_minute, timezone="Asia/Shanghai"),
            id=BARCODE_PRINT_JOB_ID,
            replace_existing=True,
        )
        logger.info(
            "条码打印登记定时同步已重载，每天 %02d:%02d（Asia/Shanghai，增量仅当天+跳过已有）",
            bp_hour,
            bp_minute,
        )
    elif scheduler.get_job(BARCODE_PRINT_JOB_ID):
        scheduler.remove_job(BARCODE_PRINT_JOB_ID)
        logger.info("条码打印登记定时同步已关闭")

    # 与 srm_config.json qa_monthly.auto_sync_enabled 对齐：开启才注册，关闭则卸掉
    qa = cfg.get("qa_monthly") or {}
    if qa.get("auto_sync_enabled", False):
        qa_interval = max(1, int(qa.get("sync_interval_minutes") or 5))
        scheduler.add_job(
            _wrap_job("qa_monthly", scheduled_qa_monthly_sync),
            "interval",
            minutes=qa_interval,
            id=QA_MONTHLY_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info("品质月报定时同步已重载，间隔 %s 分钟", qa_interval)
    elif scheduler.get_job(QA_MONTHLY_JOB_ID):
        scheduler.remove_job(QA_MONTHLY_JOB_ID)
        logger.info("品质月报定时同步已关闭")

    kgw_sales = cfg.get("kuguanwang_sales") or {}
    kgw_bom = cfg.get("kuguanwang_bom") or {}
    kgw_daily_on = bool(kgw_sales.get("auto_sync_enabled", False) or kgw_bom.get("auto_sync_enabled", False))
    if kgw_daily_on:
        kgw_hour = int(kgw_sales.get("sync_daily_hour", 7))
        kgw_minute = int(kgw_sales.get("sync_daily_minute", 0))
        scheduler.add_job(
            _wrap_job("kuguanwang_daily", scheduled_kuguanwang_daily_sync),
            CronTrigger(hour=kgw_hour, minute=kgw_minute, timezone="Asia/Shanghai"),
            id=KUGUANWANG_DAILY_JOB_ID,
            replace_existing=True,
        )
        # 卸掉旧销售单任务 id，避免与日链路叠跑
        if scheduler.get_job(KUGUANWANG_SALES_JOB_ID):
            scheduler.remove_job(KUGUANWANG_SALES_JOB_ID)
        logger.info(
            "库管王日链路已重载，每天 %02d:%02d（BOM→销售增量→回绑，bootstrap=%s incremental=%s bom=%s sales=%s）",
            kgw_hour,
            kgw_minute,
            (kgw_sales.get("min_doc_date") or "2026-11-23"),
            bool(kgw_sales.get("incremental", True)),
            bool(kgw_bom.get("auto_sync_enabled", False)),
            bool(kgw_sales.get("auto_sync_enabled", False)),
        )
    else:
        for jid in (KUGUANWANG_DAILY_JOB_ID, KUGUANWANG_SALES_JOB_ID):
            if scheduler.get_job(jid):
                scheduler.remove_job(jid)
        logger.info("库管王日链路定时同步已关闭")

    scheduler.add_job(
        _wrap_job("device_retention", scheduled_device_data_retention),
        CronTrigger(hour=3, minute=20, timezone="Asia/Shanghai"),
        id=DEVICE_RETENTION_JOB_ID,
        replace_existing=True,
    )
    logger.info("设备数据保留清理已重载，每天 03:20（Asia/Shanghai）")

    # PMC 指挥台自动处理：开关在 app_settings，任务内自检 enabled
    try:
        from pmc_auto_service import get_auto_settings, scheduled_pmc_auto_tick

        db_auto = SessionLocal()
        try:
            auto_cfg = get_auto_settings(db_auto)
        finally:
            db_auto.close()
        auto_minutes = max(1, min(60, int(auto_cfg.get("tick_minutes") or 3)))
        scheduler.add_job(
            _wrap_job("pmc_auto", scheduled_pmc_auto_tick),
            "interval",
            minutes=auto_minutes,
            id=PMC_AUTO_JOB_ID,
            replace_existing=True,
            next_run_time=warmup_at,
        )
        logger.info(
            "PMC自动处理已重载，间隔 %s 分钟（enabled=%s）",
            auto_minutes,
            bool(auto_cfg.get("enabled")),
        )
    except Exception:
        logger.exception("PMC自动处理任务注册失败")

    if not scheduler.running:
        scheduler.start()


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
