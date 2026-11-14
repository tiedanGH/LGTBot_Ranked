"""API 返回数据组装,全部来自内存缓存,不碰任何数据库。

openid 一律是 LGTBot 机器人视角(= lgtbot.db 与 LGTBot 主框架用户库里的 id),对局数据、玩家昵称表、
群名表三者口径一致,可以直接互相关联。无过滤参数时的序列化结果按缓存版本号记住,重复请求零开销。
"""

from __future__ import annotations

import json
from datetime import datetime

from .. import config, ranking
from ..quota import period as period_mod
from ..store import cache as cache_mod
from ..store import names as names_mod

_memo: dict[str, tuple[tuple, bytes]] = {}


def _updated_at() -> str:
    c = cache_mod.current()
    if not c.built_at:
        return ''
    cfg = config.get()
    return period_mod.now_dt(cfg, c.built_at).isoformat(timespec='seconds')


def names_payload() -> dict:
    c = cache_mod.current()
    n = names_mod.current()
    groups = ranking.resolved()
    uids = set(c.players)
    for gid in groups:
        uids |= n.members.get(gid, set())
    return {
        'updated_at': _updated_at(),
        'players': {uid: n.players.get(uid, '') for uid in sorted(uids)},
        'groups': {gid: n.groups.get(gid, '') for gid in groups},
    }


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


def matches_payload(group: str = '', since_id: int = 0, limit: int = 0) -> dict:
    c = cache_mod.current()
    items = c.matches
    if group:
        items = [m for m in items if m.group == group]
    if since_id:
        items = [m for m in items if m.id > since_id]
    if limit and limit > 0:
        items = items[-limit:]
    return {'updated_at': _updated_at(), 'count': len(items), 'matches': [match_obj(m) for m in items]}


def all_payload() -> dict:
    out = names_payload()
    out.update(matches_payload())
    return out


def dumps(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def cached(name: str, builder) -> bytes:
    """无参数请求的序列化结果按 (缓存版本, 昵称版本, 排位群) 记住。"""
    key = (cache_mod.current().version, names_mod.current().version, tuple(ranking.resolved()))
    hit = _memo.get(name)
    if hit and hit[0] == key:
        return hit[1]
    body = dumps(builder())
    _memo[name] = (key, body)
    return body


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')
