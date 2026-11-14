"""「统计」标签:对局总量、各排位群 / 各游戏分布、近 14 天每日对局、API 调用与运行计数、最近对局。"""

from __future__ import annotations

from datetime import timedelta

from ... import config, ranking
from ...quota import period as period_mod
from ...store import cache as cache_mod
from ...store import names as names_mod
from ...store.stats import STATS
from .common import iso, player_info

_DAYS = 14
_RECENT = 30


def data() -> dict:
    cfg = config.get()
    c = cache_mod.current()
    n = names_mod.current()
    p = period_mod.current(cfg)
    day_start, day_end = period_mod.day_range(cfg)
    today_matches = cache_mod.matches_between(c, day_start, day_end)
    period_matches = cache_mod.matches_between(c, p.start_ts, p.end_ts)

    group_rows = []
    for gid in ranking.resolved(cfg):
        group_rows.append({
            'a_gid': gid, 'name': n.groups.get(gid, ''),
            'total': c.group_counts.get(gid, 0),
            'today': sum(1 for m in today_matches if m.group == gid),
            'period': sum(1 for m in period_matches if m.group == gid),
        })

    now = period_mod.now_dt(cfg)
    daily = []
    for back in range(_DAYS - 1, -1, -1):
        d = (now - timedelta(days=back)).date()
        s, e = period_mod.day_range(cfg, period_mod._at(d, 12, period_mod.get_tz(cfg)).timestamp())
        daily.append({'date': d.strftime('%m-%d'), 'count': len(cache_mod.matches_between(c, s, e))})

    recent = []
    for m in reversed(c.matches[-_RECENT:]):
        recent.append({
            'match_id': m.id, 'time': m.finish_time, 'game': m.game,
            'group': n.groups.get(m.group, '') or m.group[:8],
            'players': [dict(player_info(x.uid, cfg), score=x.score, rank=x.rank)
                        for x in sorted(m.players, key=lambda x: x.rank)],
        })

    counters = dict(STATS.counters)
    return {
        'totals': {
            'matches': len(c.matches), 'players': len(c.players),
            'today': len(today_matches), 'period': len(period_matches),
            'all_rows': c.total_rows, 'max_id': c.max_id,
        },
        'api': {
            'total': counters.get('api_calls', 0), 'today': STATS.api_today(),
            'by_path': sorted(STATS.api_by_path.items(), key=lambda kv: -kv[1]),
            'by_day': sorted(STATS.api_by_day.items())[-_DAYS:],
        },
        'counters': counters,
        'since': iso(STATS.since, cfg),
        'groups': group_rows,
        'games': [{'game': g, 'count': k} for g, k in c.game_counts.most_common(30)],
        'daily': daily,
        'recent': recent,
    }
