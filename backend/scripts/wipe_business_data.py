# -*- coding: utf-8 -*-
"""硬删业务/主数据，仅保留账号与权限相关表。"""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

KEEP_TABLES = frozenset(
    {
        "users",
        "org_roles",
        "org_positions",
        "org_departments",
    }
)

# 启动种子会重建空仓库/单号规则；此处一并清空，重启后再种空壳
SEED_AFTER_WIPE = True


def wipe_sqlite(db_path: Path) -> dict:
    if not db_path.exists():
        return {"path": str(db_path), "skipped": True, "reason": "missing"}

    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    insp = inspect(engine)
    tables = sorted(insp.get_table_names())
    deleted: list[str] = []
    kept: list[str] = []
    errors: list[str] = []

    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        for t in tables:
            if t in KEEP_TABLES:
                kept.append(t)
                continue
            if t.startswith("sqlite_"):
                continue
            try:
                n = conn.execute(text(f"SELECT COUNT(1) FROM [{t}]")).scalar() or 0
                conn.execute(text(f"DELETE FROM [{t}]"))
                deleted.append(f"{t}:{n}")
            except Exception as e:
                errors.append(f"{t}:{e}")
        # 自增序列：仅保留 keep 表
        if "sqlite_sequence" in tables:
            keep_list = ",".join(f"'{x}'" for x in sorted(KEEP_TABLES))
            conn.execute(text(f"DELETE FROM sqlite_sequence WHERE name NOT IN ({keep_list})"))
        conn.execute(text("PRAGMA foreign_keys=ON"))

    # 回收空间
    with engine.connect() as conn:
        conn.execute(text("VACUUM"))
        conn.commit()

    # 校验残留
    residual = []
    with engine.connect() as conn:
        for t in tables:
            if t in KEEP_TABLES or t.startswith("sqlite_"):
                continue
            try:
                n = conn.execute(text(f"SELECT COUNT(1) FROM [{t}]")).scalar() or 0
                if n:
                    residual.append(f"{t}:{n}")
            except Exception:
                pass
        keep_counts = {
            t: conn.execute(text(f"SELECT COUNT(1) FROM [{t}]")).scalar() for t in sorted(KEEP_TABLES) if t in tables
        }

    engine.dispose()
    return {
        "path": str(db_path),
        "deleted_tables": len(deleted),
        "deleted_detail_sample": deleted[:20],
        "kept": keep_counts,
        "residual": residual,
        "errors": errors,
        "size_after": db_path.stat().st_size if db_path.exists() else 0,
    }


def main() -> None:
    backend = Path(__file__).resolve().parents[1]
    root = backend.parent
    db_name = os.environ.get("EMS_DB", "ems.db")
    main_db = Path(db_name)
    if not main_db.is_absolute():
        main_db = backend / main_db

    targets = [main_db]
    # 其它可能存在的库一并清空（不允许残留旧业务数据）
    for p in [
        backend / "ems.dev.db",
        backend / "ems.db",
        root / "_backups",
    ]:
        if p.is_dir():
            targets.extend(sorted(p.glob("*.db")))
        elif p.suffix == ".db" and p not in targets:
            targets.append(p)

    # 去重
    seen = set()
    uniq = []
    for t in targets:
        key = str(t.resolve()) if t.exists() else str(t)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(t)

    results = []
    backup_deleted: list[str] = []
    for db_path in uniq:
        if not db_path.exists():
            continue
        # 备份库整文件删除，避免旧数据副本残留
        if "_backups" in str(db_path).replace("\\", "/"):
            print("DELETE_BACKUP_FILE", db_path)
            db_path.unlink(missing_ok=True)
            backup_deleted.append(str(db_path))
            continue
        print("WIPING", db_path)
        results.append(wipe_sqlite(db_path))

    if SEED_AFTER_WIPE and main_db.exists():
        os.chdir(backend)
        from database import SessionLocal
        from master_data_service import ensure_master_defaults

        db = SessionLocal()
        try:
            seeded = ensure_master_defaults(db)
            db.commit()
            print("SEED_DEFAULTS", seeded)
        finally:
            db.close()

    print("=== WIPE DONE ===")
    print("backup_deleted", backup_deleted)
    for r in results:
        print(r)


if __name__ == "__main__":
    main()
