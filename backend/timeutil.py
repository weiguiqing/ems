"""统一业务时钟：产线操作时间一律记 Asia/Shanghai 墙钟（naive）。

规则（与 .cursor/rules/beijing-wall-clock.mdc 一致）：
- 扫码 / 绑料 / 过站 / 维修开闭 / 条码打印登记 / 装箱扫码等「给人看的操作时间」
  必须用 now_shanghai()，写入 DateTime 列后原样展示，不再做时区换算。
- 禁止对上述字段使用 datetime.utcnow()；带 tzinfo 的值写入前须先 .replace(tzinfo=None)
  （且必须是上海墙钟，不能是 UTC aware）。
- AOI 机台 tested_at、内部 synced_at/processed_at 不在此强制范围内。
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

TZ_SHANGHAI = ZoneInfo("Asia/Shanghai")


def now_shanghai() -> datetime:
    """当前北京时间（不带 tzinfo，写入 DateTime 列）。"""
    return datetime.now(TZ_SHANGHAI).replace(tzinfo=None)


def ensure_naive_shanghai(dt: datetime | None) -> datetime | None:
    """把 aware/naive 规范成上海墙钟 naive；None 原样返回。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(TZ_SHANGHAI).replace(tzinfo=None)
