"""刷新时段计算。

每天在配置的整点刷新(默认 6 点、18 点),时段 = [上一个刷新时刻, 下一个刷新时刻)。刷新时刻与「今日」
一律按服务器本地时间计算 —— lgtbot.db 的结束时间也是引擎写入时的服务器本地时间,两边始终同一时区。

禁言到期时间用 RFC3339 带时区偏移的绝对时刻(官方 restrict_chat_setting 接口的 mute_expire_at),
每次禁言前按当下重新计算,严格卡在下一个刷新时刻,不受「禁言多少分钟」取整误差影响。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta


@dataclass(frozen=True, slots=True)
class Period:
    start: datetime
    end: datetime

    @property
    def start_ts(self) -> float:
        return self.start.timestamp()

    @property
    def end_ts(self) -> float:
        return self.end.timestamp()

    @property
    def key(self) -> str:
        return self.start.strftime('%Y-%m-%d %H:%M')


def _at(d: date, hour: int) -> datetime:
    # 先构造本地的「墙上时间」再 astimezone(),夏令时切换当天也能拿到正确的偏移
    return datetime(d.year, d.month, d.day, hour).astimezone()


def now_dt(now_ts: float | None = None) -> datetime:
    """带本地时区偏移的当前时刻(或指定时间戳对应的本地时刻)。"""
    return datetime.fromtimestamp(time.time() if now_ts is None else now_ts).astimezone()


def current(cfg: dict, now_ts: float | None = None) -> Period:
    now = now_dt(now_ts)
    hours = sorted({int(h) for h in (cfg.get('refresh_hours') or [6, 18])})
    points = [_at(now.date() + timedelta(days=off), h) for off in (-1, 0, 1) for h in hours]
    start = max(p for p in points if p <= now)
    end = min(p for p in points if p > now)
    return Period(start, end)


def last_point(cfg: dict, now_ts: float | None = None) -> datetime:
    """当天最后一个刷新时刻(配置里最晚的那个整点)。"""
    hour = max(int(h) for h in (cfg.get('refresh_hours') or [6, 18]))
    return _at(now_dt(now_ts).date(), hour)


def midnight(d: date) -> datetime:
    """某一天 0 点(带本地时区偏移)。"""
    return _at(d, 0)


def day_range_of(d: date) -> tuple[float, float]:
    """某一天的 [0 点, 次日 0 点) 时间戳。"""
    return _at(d, 0).timestamp(), _at(d + timedelta(days=1), 0).timestamp()


def day_range(now_ts: float | None = None) -> tuple[float, float]:
    """「今日」的 [0 点, 次日 0 点) 时间戳。"""
    return day_range_of(now_dt(now_ts).date())


def rfc3339(dt: datetime) -> str:
    return dt.isoformat(timespec='seconds')


def fmt_clock(dt: datetime, now_ts: float | None = None) -> str:
    """给玩家看的时刻:当天写 HH:MM,次日写「明天 HH:MM」,再远写月日。"""
    now = now_dt(now_ts)
    local = dt.astimezone(now.tzinfo)
    days = (local.date() - now.date()).days
    if days == 0:
        return local.strftime('%H:%M')
    if days == 1:
        return '明天 ' + local.strftime('%H:%M')
    return f'{local.month}月{local.day}日 ' + local.strftime('%H:%M')
