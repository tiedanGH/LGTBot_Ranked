"""排位群集合。

配置里应当填 LGTBot 机器人视角的群 openid(= lgtbot.db 的 group_id = 本插件机器人收到的
union_group_openid)。万一误填成了本插件机器人视角的群 openid,只要该群出现过一条带
union_group_openid 的消息,这里就按已学到的映射换算回 LGTBot 视角,数据照常能对上。
"""

from __future__ import annotations

from . import config
from .store.idmap import IDMAP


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
