"""每天最后一个刷新时刻在全部排位群 @全体成员,提醒排位额度已刷新。

只取配置里最晚的那个刷新时刻(每群每天一次)。由本插件机器人自己发主动消息:官方 markdown 标签
``<qqbot-at-everyone />``,要求机器人是该群管理员 / 群主且该群开了主动消息权限,发之前先查
``get_group_bot_state``,不满足的群记下原因不发;消息下方附排位赛官网按钮。后台任务每隔一会儿检查一次,刷新时刻之后 ``GRACE`` 秒内
都会补发(插件刚好在热重载也不漏);批次标识(刷新时刻)记在运行状态里,同一批次只发一次,重启也不重发。
排位赛关闭或还没到开始时间时不发。
向全部排位群群发主动消息的 ``broadcast`` 与本周游戏切换公告(``quota/weekly.py``,不 @全体)共用。
"""

from __future__ import annotations

import asyncio
import time

from .. import config, framework, ranking, season
from ..store.idmap import IDMAP
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import enforcer
from . import period as period_mod

AT_EVERYONE = '<qqbot-at-everyone />'
MSG_TYPE_MARKDOWN = 2       # @全体 的标签只在 markdown 消息里生效
GRACE = 600.0               # 刷新时刻过了这么久(插件没在运行)就不再补发
POLL = 20.0


def due(cfg: dict, now_ts: float | None = None) -> str:
    """该发的那一批的标识(最后一个刷新时刻,如「2026-12-06 18:00」);不该发返回空。"""
    now_ts = time.time() if now_ts is None else now_ts
    if not cfg['at_all_enabled'] or not season.in_progress(cfg, now_ts):
        return ''
    at = period_mod.last_point(cfg, now_ts)
    if not 0 <= now_ts - at.timestamp() < GRACE:
        return ''
    key = at.strftime('%Y-%m-%d %H:%M')
    return '' if RUNTIME.at_all.get('key') == key else key


def content(cfg: dict, now_ts: float | None = None) -> str:
    p = period_mod.current(cfg, now_ts)
    return f'📣 **排位赛额度已刷新**\n\n本时段每人可参加 {int(cfg["period_limit"])} 局排位赛，下次刷新：{period_mod.fmt_clock(p.end, now_ts)}。'


async def _send_one(bot, b_gid: str, text: str, buttons: list | None = None, *, at_all: bool = True) -> tuple[bool, str]:
    """发一条主动消息:先查机器人群状态(要开主动消息;@全体 还要求机器人是群管理员 / 群主)。"""
    getter = getattr(bot.sender, 'get_group_bot_state', None)
    if getter is not None:
        try:
            state, err = await getter(b_gid, return_error=True)
        except Exception as e:
            state, err = None, {'message': str(e)}
        if not isinstance(state, dict):
            return False, f'查询机器人群状态失败 {enforcer.err_text(err)}'
        if at_all and str(state.get('member_role') or '') not in ('admin', 'owner'):
            return False, '本插件机器人不是群管理员'
        if not state.get('allow_proactive_msg'):
            return False, '该群没有开启主动消息'
    try:
        if at_all:
            ret = await bot.sender.send_to_group(b_gid, f'{AT_EVERYONE}\n{text}', msg_type=MSG_TYPE_MARKDOWN, buttons=buttons)
        else:
            ret = await bot.sender.send_to_group(b_gid, text, buttons=buttons)
    except Exception as e:
        return False, f'发送失败：{e}'
    ok = ret[0] if isinstance(ret, tuple) else bool(ret)
    data = ret[1] if isinstance(ret, tuple) and len(ret) > 1 else None
    return (True, '') if ok else (False, f'QQ 拒绝了这条消息 {enforcer.err_text(data)}')


async def broadcast(cfg: dict, text: str, *, at_all: bool = False, buttons: list | None = None) -> dict:
    """向全部排位群发主动消息;返回 {LGTBot 视角群 id: {ok, msg}}。"""
    appid = enforcer.listener_appid()
    bot = framework.get_bot(appid)
    results: dict[str, dict] = {}
    for a_gid in ranking.resolved(cfg):
        b_gid = IDMAP.group_of(appid, a_gid) if bot is not None else ''
        if bot is None:
            ok, msg = False, '找不到本插件机器人'
        elif not b_gid:
            ok, msg = False, '未建立群映射'
        else:
            ok, msg = await _send_one(bot, b_gid, text, buttons, at_all=at_all)
        results[a_gid] = {'ok': ok, 'msg': msg}
    return results


async def send_all(key: str, cfg: dict | None = None) -> dict:
    """向全部排位群发这一批的 @全体;返回 {LGTBot 视角群 id: {ok, msg}}。"""
    cfg = cfg or config.get()
    RUNTIME.touch(at_all={'key': key, 'ts': time.time(), 'results': {}})     # 先占住批次,发送途中不会再触发
    results = await broadcast(cfg, content(cfg), at_all=True, buttons=enforcer.site_buttons(cfg))
    for a_gid, r in results.items():
        if r['ok']:
            STATS.incr('at_all_sent')
        else:
            framework.log.warning(f'[刷新提醒] 群 {a_gid} 没有发出 @全体：{r["msg"]}')
    RUNTIME.touch(at_all={'key': key, 'ts': time.time(), 'results': results})
    framework.log.info(f'[刷新提醒] {key} @全体：{sum(r["ok"] for r in results.values())}/{len(results)} 个排位群已发送')
    return results


async def loop() -> None:
    while True:
        await asyncio.sleep(POLL)
        try:
            cfg = config.get()
            key = due(cfg)
            if key:
                await send_all(key, cfg)
        except Exception as e:
            framework.log.warning(f'[刷新提醒] 检查 / 发送 @全体出错: {e}')
