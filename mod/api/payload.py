"""API 返回数据(GET / 的全部内容)组装,全部来自内存缓存,不碰任何数据库。

openid 一律是 LGTBot 机器人视角(= lgtbot.db 与 LGTBot 主框架用户库里的 id),对局数据、玩家昵称表、
群名表三者口径一致,可以直接互相关联。对局只含计入排位赛的(含非本周游戏);比赛游戏与开始时间取建这份
缓存时的配置,和对局数据始终对得上;本周游戏只影响额度,取当前配置。序列化结果按缓存版本号记住,重复请求零开销。
"""

from __future__ import annotations

import json
from datetime import datetime

from .. import config, ranking
from ..quota import period as period_mod
from ..store import cache as cache_mod
from ..store import names as names_mod

_memo: tuple[tuple, bytes] | None = None


def _updated_at() -> str:
    c = cache_mod.current()
    if not c.built_at:
        return ''
    return period_mod.now_dt(c.built_at).isoformat(timespec='seconds')


def match_obj(m: cache_mod.Match) -> dict:
    return {
        'match_id': m.id,
        'end_time': m.finish_time,
        'end_ts': int(m.ts),
        'group_openid': m.group,
        'game': m.game,
        'multiple': m.multiple,
        'players': [{'openid': p.uid, 'score': p.score, 'rank': p.rank}
                    for p in sorted(m.players, key=lambda p: p.rank)],
    }


def build() -> dict:
    c = cache_mod.current()
    n = names_mod.current()
    groups = ranking.resolved()
    uids = set(c.players)
    for gid in groups:
        uids |= n.members.get(gid, set())
    return {
        'updated_at': _updated_at(),
        'start_time': datetime.fromtimestamp(c.start_ts).strftime('%Y-%m-%d %H:%M:%S') if c.start_ts else None,
        'start_ts': int(c.start_ts) if c.start_ts else None,
        'games': list(c.games),
        'weekly_games': list(config.get()['weekly_games']),
        'players': {uid: n.players.get(uid, '') for uid in sorted(uids)},
        'groups': {gid: n.groups.get(gid, '') for gid in groups},
        'count': len(c.ranked),
        'matches': [match_obj(m) for m in c.ranked],
    }


def dumps(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def cached() -> bytes:
    """序列化结果按 (缓存版本, 昵称版本, 排位群, 本周游戏) 记住。"""
    global _memo
    key = (cache_mod.current().version, names_mod.current().version, tuple(ranking.resolved()), tuple(config.get()['weekly_games']))
    if _memo is not None and _memo[0] == key:
        return _memo[1]
    body = dumps(build())
    _memo = (key, body)
    return body
