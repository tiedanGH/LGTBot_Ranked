"""本周游戏自动切换:每个周阶段开始的 0 点把下周游戏换成本周游戏、清空下周游戏,并在全部排位群发切换公告。

周阶段从排位赛开始那天算起(只看日期,几点开始都算上开始那天):开始当天再加 7 天为第一阶段,之后每 7 天一个阶段。
例如周六开始,第一次切换在下周六 24 点(周日 0 点),之后每周日 0 点切换。下周游戏为空时本周游戏同样换成空
(排位群暂时可开全部比赛游戏),公告说明赛事管理员尚未配置本周游戏。公告是本插件机器人的主动消息,不 @全体,
要求该群开了主动消息(不要求群管理员);消息下方附排位赛官网按钮。

切换进度(开始日期 + 最近一次切换的日期)记在运行状态里,改配置之前先落盘,重启 / 热重载不会重复切换;
首次运行或开始日期变了只记下当前进度、不切换,不会冲掉正在用的本周游戏。插件停机错过切换时刻,启动后补做一次。
排位赛关闭期间不切换;没设开始时间时不自动切换。赛事管理员用「/下周游戏」覆盖录入下周游戏(commands.py)。
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date, datetime, timedelta

from .. import config, framework, season
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import atall, enforcer
from . import period as period_mod

STAGE_DAYS = 7
POLL = 20.0
_WEEKDAYS = '一二三四五六日'
_SPLIT_RE = re.compile(r'[,，、;；\r\n]+')


def start_date(cfg: dict) -> date | None:
    """排位赛开始那天;没设开始时间返回 None。"""
    dt = config.parse_start(cfg['ranked_start'])
    return dt.date() if dt else None


def switch_at(start: date, k: int) -> datetime:
    """第 k 次切换(k ≥ 1)的时刻:开始日期之后第 7k + 1 天的 0 点。"""
    return period_mod.midnight(start + timedelta(days=STAGE_DAYS * k + 1))


def last_switch(start: date, now_ts: float | None = None) -> datetime | None:
    """最近一次已经到点的切换时刻;还没到第一次切换返回 None。"""
    k = ((period_mod.now_dt(now_ts).date() - start).days - 1) // STAGE_DAYS
    return switch_at(start, k) if k >= 1 else None


def next_switch(start: date, now_ts: float | None = None) -> datetime:
    """下一次切换时刻(排位赛开始之前为第一次切换)。"""
    k = ((period_mod.now_dt(now_ts).date() - start).days - 1) // STAGE_DAYS + 1
    return switch_at(start, max(k, 1))


def fmt_day(d: date) -> str:
    return f'{d.month}月{d.day}日（周{_WEEKDAYS[d.weekday()]}）'


def fmt_switch(dt: datetime) -> str:
    """切换时刻都在 0 点,写成「12月13日（周日）00:00」。"""
    return f'{fmt_day(dt.date())}00:00'


def when(cfg: dict, now_ts: float | None = None) -> str:
    """下次自动切换的说明(赛事管理员指令与面板共用)。"""
    start = start_date(cfg)
    if start is None:
        return '未设置排位赛开始时间，暂不会自动切换'
    text = f'将于 {fmt_switch(next_switch(start, now_ts))} 自动切换为本周游戏'
    return text if season.is_open(cfg) else f'{text}（排位赛关闭期间不切换）'


def resolve_games(text: str, cfg: dict) -> tuple[list[str], int]:
    """指令参数 → 比赛游戏清单里的写法(忽略大小写、去重);返回 (游戏, 不在比赛游戏清单里的个数)。

    顿号、逗号、分号、换行或空白分隔;一段正好是一个比赛游戏时不再按空白拆开(游戏名里可能有空格)。
    """
    known = {config.game_key(g): g for g in cfg['ranking_games']}
    names, unknown = [], 0
    for part in _SPLIT_RE.split(text or ''):
        for token in [part] if config.game_key(part) in known else part.split():
            name = known.get(config.game_key(token))
            if name is None:
                unknown += 1
            elif name not in names:
                names.append(name)
    return names, unknown


def status_text(cfg: dict, now_ts: float | None = None) -> str:
    """「/下周游戏」不带参数时的回复:本周 / 下周游戏与下次切换时间。"""
    weekly = '、'.join(cfg['weekly_games']) or '未设置（全部比赛游戏都计入排位赛）'
    upcoming = '、'.join(cfg['next_weekly_games']) or '未录入'
    return '\n'.join(['📋 **本周游戏**', '', f'本周游戏：{weekly}', f'下周游戏：{upcoming}', f'{when(cfg, now_ts)}。', '录入下周游戏：/下周游戏 游戏1 游戏2（空格或顿号分隔，再次录入会覆盖）'])


def recorded_text(cfg: dict, now_ts: float | None = None) -> str:
    return '\n'.join(['✅ **下周游戏已录入**', '', f'下周游戏：{"、".join(cfg["next_weekly_games"])}', f'{when(cfg, now_ts)}；切换前再次录入会覆盖。'])


def notice(cfg: dict, games: list, at: datetime) -> str:
    """切换公告;``at`` 是这次切换的时刻(新一周第一天的 0 点)。"""
    first = at.date()
    last = first + timedelta(days=STAGE_DAYS - 1)
    if games:
        body = f'本周（{first.month}月{first.day}日至{last.month}月{last.day}日）排位赛游戏：{"、".join(games)}。'
    else:
        body = f'赛事管理员尚未配置本周游戏，请等待后续公告。在此之前可开全部比赛游戏：{"、".join(cfg["ranking_games"]) or "未设置"}。'
    nxt = period_mod.midnight(first + timedelta(days=STAGE_DAYS))
    return '\n'.join(['📢 **本周游戏切换公告**', '', body, f'下次切换：{fmt_switch(nxt)}'])


def due(cfg: dict, now_ts: float | None = None) -> str:
    """该做的那次切换的标识(切换日期,如「2026-12-13」);不该切换返回空。

    首次运行或开始日期变了:只把当前进度记成已切换、不切换。
    """
    start = start_date(cfg)
    if start is None or not season.is_open(cfg):
        return ''
    at = last_switch(start, now_ts)
    key = at.strftime('%Y-%m-%d') if at else ''
    rec = RUNTIME.week_switch or {}
    if rec.get('start') != start.isoformat():
        RUNTIME.touch(week_switch={'start': start.isoformat(), 'key': key})
        return ''
    return key if key > str(rec.get('key') or '') else ''


async def switch(key: str, cfg: dict | None = None) -> dict:
    """做 ``key`` 这一次切换并发公告;返回 {LGTBot 视角群 id: {ok, msg}}。"""
    cfg = cfg or config.get()
    start = start_date(cfg)
    games = list(cfg['next_weekly_games'])
    record = {'start': start.isoformat() if start else '', 'key': key, 'ts': time.time(), 'games': games, 'results': {}}
    RUNTIME.touch(week_switch=record)
    # 先落盘再改配置:中途重启也不会再切一次(再切会把本周游戏换成已经清空的下周游戏)
    RUNTIME.save(force=True)
    ok, errors, new = config.save({'weekly_games': games, 'next_weekly_games': []})
    if not ok:
        framework.report(f'本周游戏自动切换失败：{errors}')
        return {}
    framework.log.info(f'[本周游戏] {key} 已切换：{"、".join(games) or "下周游戏未录入，本周游戏清空"}')
    results = await atall.broadcast(new, notice(new, games, period_mod.midnight(date.fromisoformat(key))), buttons=enforcer.site_buttons(new))
    for a_gid, r in results.items():
        if r['ok']:
            STATS.incr('week_notices')
        else:
            framework.log.warning(f'[本周游戏] 群 {a_gid} 没有发出切换公告：{r["msg"]}')
    RUNTIME.touch(week_switch=dict(record, results=results))
    return results


async def loop() -> None:
    while True:
        await asyncio.sleep(POLL)
        try:
            cfg = config.get()
            key = due(cfg)
            if key:
                await switch(key, cfg)
        except Exception as e:
            framework.log.warning(f'[本周游戏] 检查 / 切换出错: {e}')
