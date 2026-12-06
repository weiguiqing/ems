import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# ---------------------------------------------------------------------------
# 连接串优先级：
#   1) DATABASE_URL（生产 Postgres 或任意 SQLAlchemy URL）
#   2) EMS_DB（SQLite 文件名/路径，开发默认 ems.dev.db / 生产回滚用 ems.db）
# ---------------------------------------------------------------------------
# AOI ingest 等独立进程若未继承 shell 环境，自动读 .env.postgres，避免落到空 SQLite。
if not (os.environ.get("DATABASE_URL") or "").strip():
    _pg_env = Path(__file__).resolve().parent / ".env.postgres"
    if _pg_env.is_file() and not (os.environ.get("EMS_USE_SQLITE") or "").strip():
        try:
            for _line in _pg_env.read_text(encoding="utf-8").splitlines():
                _line = _line.strip()
                if not _line or _line.startswith("#") or "=" not in _line:
                    continue
                _k, _v = _line.split("=", 1)
                _k, _v = _k.strip(), _v.strip().strip('"').strip("'")
                if _k and not (os.environ.get(_k) or "").strip():
                    os.environ[_k] = _v
        except OSError:
            pass

_EXPLICIT_URL = (os.environ.get("DATABASE_URL") or "").strip()
_DB_PATH = Path(os.environ.get("EMS_DB", "ems.db")).expanduser()
if not _DB_PATH.is_absolute():
    _DB_PATH = Path(__file__).resolve().parent / _DB_PATH

if _EXPLICIT_URL:
    DATABASE_URL = _EXPLICIT_URL
else:
    DATABASE_URL = f"sqlite:///{_DB_PATH}"

_IS_SQLITE = DATABASE_URL.startswith("sqlite")

_engine_kwargs: dict = {"pool_pre_ping": True}
if _IS_SQLITE:
    # SQLite 单文件写锁：池过大只会堆死等待；短超时尽快失败暴露问题
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 60}
    _engine_kwargs["pool_size"] = int(os.environ.get("EMS_DB_POOL_SIZE", "5"))
    _engine_kwargs["max_overflow"] = int(os.environ.get("EMS_DB_MAX_OVERFLOW", "5"))
    _engine_kwargs["pool_timeout"] = int(os.environ.get("EMS_DB_POOL_TIMEOUT", "30"))
else:
    # Postgres：按「每进程」计池。预算：workers×(size+overflow) < max_connections - 余量
    # 默认 API×3+AOI×2+sync×1=6 → 6×(8+7)=90；配合 max_connections≥200
    _engine_kwargs["pool_size"] = int(os.environ.get("EMS_DB_POOL_SIZE", "8"))
    _engine_kwargs["max_overflow"] = int(os.environ.get("EMS_DB_MAX_OVERFLOW", "7"))
    _engine_kwargs["pool_timeout"] = int(os.environ.get("EMS_DB_POOL_TIMEOUT", "20"))
    _engine_kwargs["pool_recycle"] = int(os.environ.get("EMS_DB_POOL_RECYCLE", "1800"))
    # 归还连接时回滚，避免 idle in transaction 占槽
    _engine_kwargs["pool_reset_on_return"] = "rollback"

engine = create_engine(DATABASE_URL, **_engine_kwargs)


if _IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _sqlite_on_connect(dbapi_conn, _connection_record):
        """WAL + busy_timeout，降低 ICT/AOI 与仓库导入互锁（仅 SQLite）。"""
        cur = dbapi_conn.cursor()
        try:
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA busy_timeout=60000")
            cur.execute("PRAGMA temp_store=MEMORY")
        finally:
            cur.close()

    with engine.connect() as _conn:
        _conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        _conn.exec_driver_sql("PRAGMA synchronous=NORMAL")
        _conn.exec_driver_sql("PRAGMA busy_timeout=60000")
        _conn.commit()

else:

    @event.listens_for(engine, "connect")
    def _pg_on_connect(dbapi_conn, _connection_record):
        """限制单语句/空闲事务时长，防止重查询拖死连接池。"""
        cur = dbapi_conn.cursor()
        try:
            cur.execute("SET statement_timeout TO '60s'")
            cur.execute("SET idle_in_transaction_session_timeout TO '25s'")
        finally:
            cur.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_rev_lock = threading.Lock()
_data_rev = int(time.time())
_rev_suppress = threading.local()


def get_data_revision() -> int:
    return _data_rev


def bump_data_revision() -> int:
    global _data_rev
    with _rev_lock:
        _data_rev += 1
        return _data_rev


@contextmanager
def suppress_data_revision():
    """AOI 等高频后台入库时跳过全局 rev，避免全站页面跟着刷。"""
    prev = int(getattr(_rev_suppress, "depth", 0) or 0)
    _rev_suppress.depth = prev + 1
    try:
        yield
    finally:
        _rev_suppress.depth = prev


def _rev_suppressed() -> bool:
    return int(getattr(_rev_suppress, "depth", 0) or 0) > 0


@event.listens_for(Session, "after_commit")
def _bump_rev_after_commit(_session) -> None:
    if _rev_suppressed():
        return
    bump_data_revision()


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        # 读接口常不 commit：显式 rollback 结束事务，立刻还池
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


def db_engine_label() -> str:
    """日志/启动脚本用：一眼看出当前连的是哪类库。"""
    if _IS_SQLITE:
        return f"sqlite:{_DB_PATH.name}"
    # 脱敏：不打印密码
    try:
        from sqlalchemy.engine import make_url

        u = make_url(DATABASE_URL)
        return f"{u.drivername}://{u.host}:{u.port}/{u.database}"
    except Exception:
        return "postgresql"
