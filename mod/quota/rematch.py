"""双人对局的同对手连战提醒:同一对玩家当天第 2 局起,在游戏结束消息下 @ 两人提醒今日已对战几场。

只看双人对局(对局里正好记了两名玩家);按服务器本地时间的自然日统计(0 点起),与额度的刷新时刻无关。
只数消耗额度的排位对局(``enforcer.quota_filter``:设了本周游戏时只数本周游戏),全部排位群合计。
官方排位统计里同一对手当天第 ``DECAY_FROM`` 局起分数开始递减,提醒里说明这一点,并附排位赛官网按钮。
同步在额度检查之后调用;停机补检的对局没有游戏结束消息可回复,不提醒。
"""

from __future__ import annotations

from .. import config, framework
from ..store import cache as cache_mod
from ..store.stats import STATS
from . import enforcer
from . import period as period_mod

REMIND_FROM = 2     # 当天同一对手的第几局起提醒
DECAY_FROM = 3      # 官方排位统计里第几局起分数开始递减(只用于提醒文案)


def pair_of(m) -> frozenset | None:
    """双人对局的两名玩家;不是双人对局返回 None。"""
    uids = frozenset(p.uid for p in m.players)
    return uids if len(m.players) == 2 and len(uids) == 2 else None


def times_today(c, m, keep) -> int:
    """这一局是这两人当天(这局结束那天的 0 点起)的第几局双人对局。"""
    pair = pair_of(m)
    day_start, day_end = period_mod.day_range(m.ts)
    return sum(1 for x in cache_mod.iter_since(c, day_start) if x.ts < day_end and x.id <= m.id and keep(x) and pair_of(x) == pair)


def notice(appid: str, m, n: int) -> str:
    return '\n'.join(['⚔️ **同对手连战提醒**', '', f'{enforcer.mentions(appid, [p.uid for p in m.players])} 今日双方已对战 {n} 场，第 {DECAY_FROM} 把后排位赛分数会开始递减。'])


async def remind(new_matches: list, targets: dict, appid: str) -> int:
    """对本次同步新增、有游戏结束消息可回复的双人排位对局发连战提醒;返回发了几条。"""
    if not targets:
        return 0
    cfg = config.get()
    keep = enforcer.quota_filter(cfg)
    c = cache_mod.current()
    due = []
    for m in new_matches:
        target = targets.get(m.id)
        if target is None or pair_of(m) is None or not keep(m):
            continue
        n = times_today(c, m, keep)
        if n >= REMIND_FROM:
            due.append((m, target, n))
    if not due:
        return 0
    appid = enforcer.listener_appid(appid)
    bot = framework.get_bot(appid)
    if bot is None:
        framework.log.warning(f'[连战提醒] 找不到本插件机器人（appid={appid or "未知"}），本次不发提醒')
        return 0
    buttons = enforcer.site_buttons(cfg)
    for m, target, n in due:
        STATS.incr('rematch_notices')
        framework.log.info(f'[连战提醒] 对局 #{m.id}：{"、".join(enforcer.display_name(p.uid) for p in m.players)} 今日第 {n} 场')
        await enforcer.send_group(bot, target.b_gid, notice(appid, m, n), msg_id=target.message_id, buttons=buttons)
    return len(due)
