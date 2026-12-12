"""排位赛总开关:关闭即结束排位赛。

关闭期间:钩子不处理游戏结束与房间消息(不同步、不提醒、不中断),同步不做额度检查,入群不检查,面板补禁拒绝,
不发刷新 @全体,不自动切换本周游戏,「/排位」回复「排位赛已结束」;id 映射照常学习。

关闭的时段记在运行状态里(``closed_since`` / ``closed_windows``),缓存按这些时段过滤:关闭期间结束的
对局不计入排位赛,重启后也一样;重新开启也不补算,所以不会因为关闭期间打的局补禁言。面板与 API 的数据
停在关闭那一刻。
"""

from __future__ import annotations

import math
import time
from datetime import datetime

from . import config
from .store.runtime import RUNTIME


def is_open(cfg: dict | None = None) -> bool:
    return bool((cfg or config.get())['ranked_enabled'])


def in_progress(cfg: dict | None = None, now: float | None = None) -> bool:
    """排位赛正在进行:总开关开着,且已过开始时间(没设开始时间算已开始)。房间管控与刷新 @全体 只在这时做。"""
    cfg = cfg or config.get()
    return is_open(cfg) and config.start_ts(cfg) <= (time.time() if now is None else now)


def reconcile(cfg: dict | None = None, now: float | None = None) -> bool:
    """让关闭时段与开关一致(也覆盖插件没运行时改了配置的情况);有变化返回 True,需要重建缓存。"""
    now = time.time() if now is None else float(now)
    if not is_open(cfg):
        if RUNTIME.closed_since is None:
            RUNTIME.touch(closed_since=now)
            return True
        return False
    if RUNTIME.closed_since is not None:
        RUNTIME.touch(closed_windows=RUNTIME.closed_windows + [[RUNTIME.closed_since, now]], closed_since=None)
        return True
    return False


def ended_text() -> str:
    """「排位赛已结束」与结束时间(关闭的时刻,服务器本地时间)。"""
    ts = RUNTIME.closed_since
    return f'排位赛已结束，结束时间：{datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")}' if ts else '排位赛已结束'


def windows() -> tuple:
    """不计入排位赛的时段 ((起, 止), ...);关闭中的那一段止于无穷。"""
    out = [(a, b) for a, b in RUNTIME.closed_windows]
    if RUNTIME.closed_since is not None:
        out.append((RUNTIME.closed_since, math.inf))
    return tuple(out)
