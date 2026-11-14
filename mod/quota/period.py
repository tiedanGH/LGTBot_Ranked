"""刷新时段计算。

每天在配置的整点刷新(默认 6 点、18 点),时段 = [上一个刷新时刻, 下一个刷新时刻)。时区按配置
(默认 Asia/Shanghai):服务器在别的时区时,刷新仍按玩家所在的北京时间。lgtbot.db 的结束时间是
服务器本地时间,换算成时间戳后与时段边界比较,两边时区不同也不会错位。

禁言到期时间用 RFC3339 带时区偏移的绝对时刻(官方 restrict_chat_setting 接口的 mute_expire_at),
每次禁言前按当下重新计算,严格卡在下一个刷新时刻,不受「禁言多少分钟」取整误差影响。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo

_FALLBACK_TZ = timezone(timedelta(hours=8), 'UTC+08:00')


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


def get_tz(cfg: dict) -> tzinfo | None:
    """配置的时区;``local`` 返回 None(按服务器本地时区,含夏令时规则)。"""
    name = str(cfg.get('timezone') or 'local')
    if name.lower() == 'local':
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return _FALLBACK_TZ


def _at(d: date, hour: int, tz: tzinfo | None) -> datetime:
    naive = datetime(d.year, d.month, d.day, hour)
    return naive.astimezone() if tz is None else naive.replace(tzinfo=tz)


def now_dt(cfg: dict, now_ts: float | None = None) -> datetime:
    tz = get_tz(cfg)
    ts = time.time() if now_ts is None else now_ts
    return datetime.fromtimestamp(ts).astimezone() if tz is None else datetime.fromtimestamp(ts, tz)


def current(cfg: dict, now_ts: float | None = None) -> Period:
    tz = get_tz(cfg)
    now = now_dt(cfg, now_ts)
    hours = sorted({int(h) for h in (cfg.get('refresh_hours') or [6, 18])})
    points = [_at(now.date() + timedelta(days=off), h, tz) for off in (-1, 0, 1) for h in hours]
    start = max(p for p in points if p <= now)
    end = min(p for p in points if p > now)
    return Period(start, end)


def day_range(cfg: dict, now_ts: float | None = None) -> tuple[float, float]:
    """「今日」的 [0 点, 次日 0 点) 时间戳,按配置时区。"""
    tz = get_tz(cfg)
    today = now_dt(cfg, now_ts).date()
    return _at(today, 0, tz).timestamp(), _at(today + timedelta(days=1), 0, tz).timestamp()


def rfc3339(dt: datetime) -> str:
    return dt.isoformat(timespec='seconds')


def fmt_clock(dt: datetime, cfg: dict, now_ts: float | None = None) -> str:
    """给玩家看的时刻:当天写 HH:MM,次日写「明天 HH:MM」,再远写月日。"""
    now = now_dt(cfg, now_ts)
    local = dt.astimezone(now.tzinfo)
    days = (local.date() - now.date()).days
    if days == 0:
        return local.strftime('%H:%M')
    if days == 1:
        return '明天 ' + local.strftime('%H:%M')
    return f'{local.month}月{local.day}日 ' + local.strftime('%H:%M')
