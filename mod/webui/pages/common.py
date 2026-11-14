"""各标签共用的小工具:时间格式化、玩家与群的展示信息。"""

from __future__ import annotations

from ... import config
from ...quota import period as period_mod
from ...store import names as names_mod
from ...store.idmap import IDMAP


def iso(ts: float | None, cfg: dict | None = None) -> str:
    if not ts:
        return ''
    return period_mod.now_dt(cfg or config.get(), ts).strftime('%Y-%m-%d %H:%M:%S')


def short(uid: str) -> str:
    return uid[:6] + '…' + uid[-4:] if len(uid) > 12 else uid


def player_info(uid: str, cfg: dict | None = None) -> dict:
    cfg = cfg or config.get()
    name = names_mod.current().players.get(uid, '')
    return {'openid': uid, 'name': name, 'label': name or short(uid),
            'avatar': names_mod.avatar_url(cfg['lgtbot_appid'], uid)}


def group_name(a_gid: str) -> str:
    return names_mod.current().groups.get(a_gid, '')


def listener_ids(uid: str) -> dict:
    """{appid: 本插件机器人视角 openid},用于展示映射是否已建立。"""
    out = {}
    for appid in IDMAP.appids():
        member = IDMAP.member_of(appid, uid)
        if member:
            out[appid] = member
    return out
