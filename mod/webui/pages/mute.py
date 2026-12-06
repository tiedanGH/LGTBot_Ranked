"""「禁言管理」标签:额度设置摘要、本时段达上限玩家(开局中断次数、各群禁言结果)、中断与禁言日志。"""

from __future__ import annotations

from ... import config, lgtapi
from ...quota import period as period_mod
from ...quota.records import RECORDS, SENTENCE_AT, STATUS_TEXT
from ...store import cache as cache_mod
from .common import group_name, iso, player_info

_LOG_LIMIT = 200
_SOURCE_TEXT = {'gameover': '对局结束', 'catchup': '补检', 'join': '入群', 'manual': '手动', 'start': '开局中断'}


def data() -> dict:
    cfg = config.get()
    p = period_mod.current(cfg)
    RECORDS.ensure_period(p.key)
    counts = cache_mod.counts_between(cache_mod.current(), p.start_ts, p.end_ts)
    capped = []
    for uid, entry in RECORDS.capped.items():
        info = player_info(uid, cfg)
        groups = []
        for a_gid, g in (entry.get('groups') or {}).items():
            groups.append({'a_gid': a_gid, 'name': group_name(a_gid), 'status': g.get('status', ''),
                           'status_text': STATUS_TEXT.get(g.get('status', ''), g.get('status', '')),
                           'until': g.get('until', ''), 'msg': g.get('msg', ''), 'time': iso(g.get('at'))})
        info.update({'count': counts.get(uid, entry.get('count', 0)), 'time': iso(entry.get('at')),
                     'source': _SOURCE_TEXT.get(entry.get('source', ''), entry.get('source', '')),
                     'match_id': entry.get('match_id'), 'groups': groups,
                     'interrupts': RECORDS.interrupts(uid), 'sentenced': RECORDS.is_sentenced(uid)})
        capped.append(info)
    capped.sort(key=lambda r: r['time'], reverse=True)
    log = []
    for e in reversed(RECORDS.log[-_LOG_LIMIT:]):
        info = player_info(e.get('uid', ''), cfg)
        log.append({'time': iso(e.get('ts')), 'player': info['label'], 'openid': info['openid'],
                    'group': group_name(e.get('a_gid', '')) or e.get('a_gid', ''),
                    'status': e.get('status', ''), 'status_text': STATUS_TEXT.get(e.get('status', ''), e.get('status', '')),
                    'until': e.get('until', ''), 'msg': e.get('msg', ''),
                    'source': _SOURCE_TEXT.get(e.get('source', ''), e.get('source', ''))})
    over = sum(1 for n in counts.values() if n >= int(cfg['period_limit']))
    return {
        'settings': {'limit': cfg['period_limit'], 'hours': cfg['refresh_hours'],
                     'mute_enabled': cfg['mute_enabled'], 'interrupt': lgtapi.configured(cfg), 'sentence_at': SENTENCE_AT},
        'period': {'key': p.key, 'start': iso(p.start_ts), 'end': iso(p.end_ts),
                   'until': period_mod.fmt_clock(p.end), 'end_ts': p.end_ts},
        'over_limit': over,
        'capped': capped,
        'log': log,
    }
