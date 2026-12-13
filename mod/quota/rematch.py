"""双人对局的同对手连战提醒:同一对玩家当天在同一个游戏里第 2 局起,在游戏结束消息下 @ 两人提醒今日在这个游戏里已对战几场。

只看双人对局:库里正好记了两名玩家,且游戏结束消息里没有电脑。引擎只记真人,两名真人加电脑的多人对局在库里也是
两名玩家,这类对局按游戏结束消息记进运行状态(``multi_matches``),不提醒也不计数;停机期间结束的对局没有消息,按库里的人数算。
按游戏分开计数,按服务器本地时间的自然日统计(0 点起),与额度的刷新时刻无关。
只数消耗额度的排位对局(``enforcer.quota_filter``:设了本周游戏时只数本周游戏),全部排位群合计。
官方排位统计里同一对手当天第 ``DECAY_FROM`` 局起(含这一局)分数递减,所以前一局结束时就提醒,并附排位赛官网按钮。
同步在额度检查之后调用;停机补检的对局没有游戏结束消息可回复,不提醒。
"""

from __future__ import annotations

from .. import config, framework
from ..store import cache as cache_mod
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import enforcer
from . import period as period_mod

DECAY_FROM = 3                  # 官方排位统计里第几局起(含这一局)分数递减
REMIND_FROM = DECAY_FROM - 1    # 当天同一对手在同一个游戏里的第几局起提醒:递减前一局结束时
KEEP_MULTI = 500    # 有电脑参与的对局只记最近这么多局(计数只看当天)


def pair_of(m, multi=frozenset()) -> frozenset | None:
    """双人对局的两名玩家;不是双人对局(库里不是两名玩家,或有电脑参与)返回 None。"""
    uids = frozenset(p.uid for p in m.players)
    return uids if len(m.players) == 2 and len(uids) == 2 and m.id not in multi else None


def times_today(c, m, keep, multi=frozenset()) -> int:
    """这一局是这两人当天(这局结束那天的 0 点起)在这个游戏里的第几局双人对局。"""
    pair, game = pair_of(m, multi), config.game_key(m.game)
    if pair is None:
        return 0
    day_start, day_end = period_mod.day_range(m.ts)
    return sum(1 for x in cache_mod.iter_since(c, day_start) if x.ts < day_end and x.id <= m.id and keep(x) and config.game_key(x.game) == game and pair_of(x, multi) == pair)


def note_multi(c, targets: dict) -> set:
    """游戏结束消息里的玩家比库里多(有电脑参与)的双人对局记下来;返回全部记下的对局 id。"""
    known = set(RUNTIME.multi_matches)
    added = sorted(mid for mid, t in targets.items() if mid not in known and (m := c.by_id.get(mid)) is not None and len(m.players) == 2 < len(t.parsed.scores))
    if added:
        RUNTIME.touch(multi_matches=(RUNTIME.multi_matches + added)[-KEEP_MULTI:])
    return set(RUNTIME.multi_matches)


def notice(appid: str, m, n: int) -> str:
    return '\n'.join(['⚔️ **同对手连战提醒**', '', f'{enforcer.mentions(appid, [p.uid for p in m.players])} 今日双方在「{m.game}」已对战 {n} 场，从第 {DECAY_FROM} 把开始排位赛分数会递减。'])


async def remind(new_matches: list, targets: dict, appid: str) -> int:
    """对本次同步新增、有游戏结束消息可回复的双人排位对局发连战提醒;返回发了几条。"""
    if not targets:
        return 0
    cfg = config.get()
    keep = enforcer.quota_filter(cfg)
    c = cache_mod.current()
    multi = note_multi(c, targets)
    due = []
    for m in new_matches:
        target = targets.get(m.id)
        if target is None or pair_of(m, multi) is None or not keep(m):
            continue
        n = times_today(c, m, keep, multi)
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
        framework.log.info(f'[连战提醒] 对局 #{m.id}：{"、".join(enforcer.display_name(p.uid) for p in m.players)} 今日「{m.game}」第 {n} 场')
        await enforcer.send_group(bot, target.b_gid, notice(appid, m, n), msg_id=target.message_id, buttons=buttons)
    return len(due)
