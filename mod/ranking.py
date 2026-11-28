"""排位群集合与群映射补全。

配置里应当填 LGTBot 机器人视角的群 openid(= lgtbot.db 的 group_id = 本插件机器人收到的
union_group_openid)。万一误填成了本插件机器人视角的群 openid,只要该群的映射已经学到,这里就按映射
换算回 LGTBot 视角,数据照常能对上。

群映射平时从消息事件的 union_group_openid 学到;群里还没人说话时,可以用 ``fill_group_mapping``
主动查群资料接口补全(框架文档说明 ``get_group_info()`` 的响应带跨应用群 OpenID)。
"""

from __future__ import annotations

import asyncio

from . import config, framework
from .store.idmap import IDMAP

_INFO_INTERVAL = 2.1      # 群资料接口 30 QPM
_MAX_INFO_CALLS = 40      # 单次补全最多查这么多个群,机器人在很多群里时分几次点


def resolved(cfg: dict | None = None) -> list[str]:
    cfg = cfg or config.get()
    out: list[str] = []
    for gid in cfg.get('ranking_groups') or []:
        a_gid = gid
        for appid in IDMAP.appids():
            union = IDMAP.union_of_group(appid, gid)
            if union:
                a_gid = union
                break
        if a_gid not in out:
            out.append(a_gid)
    return out


def contains(a_gid: str, b_gid: str = '', cfg: dict | None = None) -> bool:
    groups = resolved(cfg)
    return bool((a_gid and a_gid in groups) or (b_gid and b_gid in (cfg or config.get()).get('ranking_groups', [])))


def unmapped(appid: str) -> list[str]:
    """还没对上本插件机器人群 openid 的排位群(LGTBot 视角)。"""
    return [g for g in resolved() if not IDMAP.group_of(appid, g)]


def _bot_groups(appid: str) -> list[tuple[str, str]]:
    """本插件机器人当前所在的群 [(群 openid, 群名)],来自它在主框架里的群记录。"""
    from .store import names as names_mod
    src = names_mod._Source(appid)
    try:
        if not src.kind:
            return []
        rows = src.query('SELECT group_id, group_name FROM groups_users WHERE COALESCE(in_group, 1) = 1')
        return [(str(r.get('group_id') or ''), str(r.get('group_name') or '')) for r in rows if r.get('group_id')]
    finally:
        src.close()


async def fill_group_mapping(appid: str = '') -> dict:
    """逐个查询本插件机器人所在、还没对上的群的群资料,从响应里的跨应用群 OpenID 补全排位群映射。

    与排位群同名的群先查;按接口频率限制间隔调用;第一个成功的响应里就没有跨应用群 OpenID
    时直接停下,不白白消耗调用次数。
    """
    from .quota.enforcer import listener_appid
    from .store import names as names_mod
    appid = listener_appid(appid)
    bot = framework.get_bot(appid)
    if bot is None:
        return {'ok': False, 'msg': '找不到本插件机器人'}
    targets = unmapped(appid)
    if not targets:
        return {'ok': True, 'msg': '排位群都已建立映射'}
    known = IDMAP.mapped_groups(appid)
    want = {names_mod.current().groups.get(g, '') for g in targets} - {''}
    candidates = [(gid, name) for gid, name in await asyncio.to_thread(_bot_groups, appid) if gid not in known]
    candidates.sort(key=lambda item: item[1] not in want)
    calls = learned = 0
    stop_reason = ''
    for b_gid, _name in candidates:
        if not targets:
            break
        if calls >= _MAX_INFO_CALLS:
            stop_reason = f'已查询 {calls} 个群，剩下的请稍后再点一次'
            break
        if calls:
            await asyncio.sleep(_INFO_INTERVAL)
        calls += 1
        try:
            data, err = await bot.sender.get_group_info(b_gid, return_error=True)
        except Exception as e:
            data, err = None, {'message': str(e)}
        if not isinstance(data, dict):
            framework.log.warning(f'[群映射] 查询群资料失败 {b_gid}: {err}')
            continue
        union = str(data.get('union_group_openid') or '')
        if not union:
            stop_reason = '群资料接口的响应里没有跨应用群 OpenID，只能等群里出现消息后自动学习'
            break
        IDMAP.learn_group(appid, b_gid, union)
        IDMAP.note_group(appid, b_gid, union)
        learned += 1
        if union in targets:
            targets.remove(union)
    if not candidates and targets:
        stop_reason = '本插件机器人的群记录里没有可查询的群'
    done = len(unmapped(appid)) == 0
    msg = f'查询 {calls} 个群，学到 {learned} 个映射；' + ('排位群已全部映射' if done else f'还有 {len(targets)} 个排位群未映射')
    if stop_reason and not done:
        msg += f'（{stop_reason}）'
    return {'ok': done, 'msg': msg}
