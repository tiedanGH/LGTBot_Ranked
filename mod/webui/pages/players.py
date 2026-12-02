"""「玩家」标签:排位群全部玩家的头像、昵称与当前额度。

玩家集合 = 在排位群打过排位的人 ∪ LGTBot 主框架库里记录到的排位群成员(后者没有对局,额度满格)。
"""

from __future__ import annotations

from ... import config, ranking
from ...quota import enforcer
from ...quota import period as period_mod
from ...quota.records import RECORDS, STATUS_TEXT
from ...store import cache as cache_mod
from ...store import names as names_mod
from .common import iso, listener_ids, player_info


def data() -> dict:
    cfg = config.get()
    c = cache_mod.current()
    n = names_mod.current()
    p = period_mod.current(cfg)
    RECORDS.ensure_period(p.key)
    day_start, day_end = period_mod.day_range()
    in_period = cache_mod.counts_between(c, p.start_ts, p.end_ts, enforcer.quota_filter(cfg))   # 额度用量:只算本周游戏
    today = cache_mod.counts_between(c, day_start, day_end)
    limit = int(cfg['period_limit'])
    uids = set(c.players)
    for gid in ranking.resolved(cfg):
        uids |= n.members.get(gid, set())
    rows = []
    for uid in uids:
        agg = c.players.get(uid)
        total = agg.total if agg else 0
        used = in_period.get(uid, 0)
        rec = RECORDS.capped.get(uid)
        statuses = [STATUS_TEXT.get(g.get('status', ''), g.get('status', ''))
                    for g in ((rec or {}).get('groups') or {}).values()]
        info = player_info(uid, cfg)
        info.update({
            'total': total,
            'firsts': agg.firsts if agg else 0,
            'rate': round(agg.firsts * 100.0 / total, 1) if total else 0.0,
            'overall': c.overall.get(uid, 0),
            'period': used,
            'today': today.get(uid, 0),
            'remaining': max(0, limit - used),
            'last': iso(agg.last_ts) if agg and agg.last_ts else '',
            'capped': used >= limit,
            'mute': '、'.join(sorted(set(statuses))),
            'mapped': bool(listener_ids(uid)),
        })
        rows.append(info)
    rows.sort(key=lambda r: (-r['period'], -r['total'], r['label']))
    return {'rows': rows, 'limit': limit, 'until': period_mod.fmt_clock(p.end),
            'period': {'start': iso(p.start_ts), 'end': iso(p.end_ts)}}
