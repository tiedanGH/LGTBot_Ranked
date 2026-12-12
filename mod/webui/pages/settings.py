"""「配置」标签:可视化编辑 config.yaml,并列出主框架机器人、最近看到的机器人 / 群与排位群玩过的游戏,点一下即可填入。

「最近看到的群」同时给出两个视角的 id:本插件机器人收到的 group_openid,以及 union_group_openid
(= LGTBot 机器人视角,排位群应当填这个),群名从 LGTBot 机器人的主框架库里查。
"""

from __future__ import annotations

import os

from ... import config, framework, paths
from ...quota import weekly as weekly_mod
from ...store import cache as cache_mod
from ...store import names as names_mod
from ...store.idmap import IDMAP
from .common import iso


def _group_names(appid: str, gids: list[str]) -> dict:
    """直接查某个机器人主框架库里的群名(只在打开配置页时查一次,量很小)。"""
    if not appid or not gids:
        return {}
    src = None
    try:
        src = names_mod._Source(appid)
        if not src.kind:
            return {}
        ph = ','.join('?' * len(gids))
        rows = src.query(f'SELECT group_id, group_name FROM groups_users WHERE group_id IN ({ph})', gids)
        return {str(r.get('group_id')): str(r.get('group_name') or '') for r in rows if r.get('group_name')}
    except Exception as e:
        framework.log.debug(f'查询群名失败: {e}')
        return {}
    finally:
        if src is not None:
            src.close()


def data() -> dict:
    cfg = config.get()
    seen_bots = []
    for appid, bots in IDMAP.seen_bots.items():
        for openid, info in bots.items():
            seen_bots.append({'appid': appid, 'openid': openid, 'name': info.get('name', ''),
                              'last': iso(info.get('last')), 'groups': len(info.get('groups') or [])})
    seen_bots.sort(key=lambda r: r['last'], reverse=True)

    seen_groups = []
    for appid, groups in IDMAP.seen_groups.items():
        unions = [g.get('union') for g in groups.values() if g.get('union')]
        a_names = _group_names(cfg['lgtbot_appid'], unions)
        b_names = _group_names(appid, list(groups))
        for b_gid, info in groups.items():
            union = info.get('union', '')
            seen_groups.append({'appid': appid, 'b_gid': b_gid, 'union': union,
                                'name': a_names.get(union) or b_names.get(b_gid, ''),
                                'last': iso(info.get('last')),
                                'configured': bool(union and union in cfg['ranking_groups'])})
    seen_groups.sort(key=lambda r: r['last'], reverse=True)

    # 排位群文本框里每行后面带上群名备注(保存时 # 之后会被忽略),方便核对填的是哪个群
    labels = dict(names_mod.current().groups)
    for g in seen_groups:
        if g['union'] and g['name']:
            labels.setdefault(g['union'], g['name'])
    keys, weekly = config.game_keys(cfg), config.weekly_keys(cfg)
    seen_games = [{'game': g, 'count': n, 'configured': config.game_key(g) in keys, 'weekly': config.game_key(g) in weekly} for g, n in cache_mod.current().seen_games.most_common(100)]
    players = names_mod.current().players
    db_path = paths.resolve(cfg['lgtbot_db_path'])
    return {
        'group_labels': {gid: labels[gid] for gid in cfg['ranking_groups'] if labels.get(gid)},
        'user_labels': {uid: players[uid] for uid in cfg['event_admins'] if players.get(uid)},     # 赛事管理员每行后面带昵称备注
        'next_switch': weekly_mod.when(cfg),
        'values': cfg,
        'schema': config.schema(),
        'warnings': config.warnings(),
        'bots': framework.bots(),
        'seen_bots': seen_bots[:30],
        'seen_groups': seen_groups[:100],
        'seen_games': seen_games,
        'db': {'resolved': db_path, 'exists': os.path.isfile(db_path)},
        'lgtapi_default': f'http://127.0.0.1:{framework.server_port()}',
        'framework_root': paths.FRAMEWORK_ROOT,
    }
