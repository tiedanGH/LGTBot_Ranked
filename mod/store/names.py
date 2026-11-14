"""主框架用户库只读门面:LGTBot 机器人的玩家昵称、群名、群成员。

数据源是主框架给每个机器人维护的 ``data/log/<appid>/data.db``:
  · ``users(user_id, name)``                    昵称
  · ``groups_users(group_id, group_name, ...)``  群名
  · ``group_members(group_id, user_id, ...)``    群成员(框架 2.1.0 起;更早的库在 groups_users.users JSON 列)

openid 按机器人隔离,lgtbot.db 里是 LGTBot 机器人的 id,所以这里读的是 **LGTBot 机器人** 的库
(配置项 lgtbot_appid),不是本插件机器人的。主框架库不复制、直接只读查询:优先走该机器人
log_service 的只读连接(框架自管连接与锁,任意线程可调);LGTBot 机器人不在本框架里时退回
``mode=ro`` 直接打开文件。只查排位群与参赛玩家相关的行,结果整体缓存,同步后才刷新。
"""

from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import threading
import time
from dataclasses import dataclass, field

from .. import framework, paths

_CHUNK = 500


@dataclass(slots=True)
class Names:
    players: dict = field(default_factory=dict)   # uid → 昵称(只存非空)
    groups: dict = field(default_factory=dict)    # 群 openid → 群名(只存非空)
    members: dict = field(default_factory=dict)   # 群 openid → 框架记录到的成员 uid 集合
    refreshed_at: float = 0.0
    source: str = ''
    error: str = ''
    version: int = 0


_lock = threading.Lock()
_current = Names()
_version = 0


def current() -> Names:
    return _current


def _install(new: Names) -> Names:
    global _current, _version
    with _lock:
        _version += 1
        new.version = _version
        _current = new
    return new


class _Source:
    """统一 log_service.query_data 与直接打开文件两种读法,结果都是 list[dict]。"""

    def __init__(self, appid: str):
        self.kind = ''
        self._svc = None
        self._conn = None
        bot = framework.get_bot(appid)
        svc = getattr(bot, 'log_service', None) if bot is not None else None
        if svc is not None and hasattr(svc, 'query_data'):
            self._svc, self.kind = svc, 'log_service'
            return
        path = os.path.join(paths.FRAMEWORK_ROOT, 'data', 'log', str(appid), 'data.db')
        if os.path.isfile(path):
            uri = pathlib.Path(path).resolve().as_uri() + '?mode=ro'
            self._conn = sqlite3.connect(uri, uri=True, timeout=5.0)
            self._conn.row_factory = sqlite3.Row
            self.kind = 'file'

    def query(self, sql: str, params=()) -> list[dict]:
        if self._svc is not None:
            return list(self._svc.query_data(sql, tuple(params)) or [])
        if self._conn is not None:
            return [dict(r) for r in self._conn.execute(sql, tuple(params))]
        return []

    def has_table(self, name: str) -> bool:
        rows = self.query("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,))
        return bool(rows)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()


def _chunks(items: list, size: int = _CHUNK):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _old_schema_members(src: _Source, gids: list[str]) -> dict[str, set]:
    out: dict[str, set] = {}
    ph = ','.join('?' * len(gids))
    for row in src.query(f'SELECT group_id, users FROM groups_users WHERE group_id IN ({ph})', gids):
        try:
            users = json.loads(row.get('users') or '[]')
        except (TypeError, ValueError):
            users = []
        ids = set()
        for item in users if isinstance(users, list) else []:
            uid = (item.get('userid') or item.get('member_openid') or item.get('openid')) \
                if isinstance(item, dict) else item
            if uid:
                ids.add(str(uid))
        out[str(row.get('group_id'))] = ids
    return out


def refresh(appid: str, groups, extra_uids=()) -> Names:
    """重建昵称缓存(同步阻塞,在工作线程里调)。失败时保留旧缓存并记下错误。"""
    gids = sorted(str(g) for g in groups if g)
    result = Names(refreshed_at=time.time())
    if not appid:
        result.error = '未配置 LGTBot 机器人 appid'
        return _install(result)
    src = None
    try:
        src = _Source(str(appid))
        result.source = src.kind
        if not src.kind:
            result.error = f'找不到机器人 {appid} 的主框架用户库'
            return _install(result)
        if gids:
            ph = ','.join('?' * len(gids))
            for row in src.query(f'SELECT group_id, group_name FROM groups_users WHERE group_id IN ({ph})', gids):
                name = str(row.get('group_name') or '').strip()
                if name:
                    result.groups[str(row.get('group_id'))] = name
            if src.has_table('group_members'):
                for row in src.query(f'SELECT group_id, user_id FROM group_members WHERE group_id IN ({ph})', gids):
                    result.members.setdefault(str(row.get('group_id')), set()).add(str(row.get('user_id')))
            else:
                result.members = _old_schema_members(src, gids)
        uids = set(extra_uids)
        for ids in result.members.values():
            uids |= ids
        for part in _chunks(sorted(uids)):
            ph = ','.join('?' * len(part))
            for row in src.query(f'SELECT user_id, name FROM users WHERE user_id IN ({ph})', part):
                name = str(row.get('name') or '').strip()
                if name:
                    result.players[str(row.get('user_id'))] = name
        return _install(result)
    except Exception as e:
        framework.log.warning(f'读取主框架用户库失败: {e}')
        old = current()
        kept = Names(players=dict(old.players), groups=dict(old.groups), members=dict(old.members),
                     refreshed_at=old.refreshed_at, source=old.source, error=f'读取失败:{e}')
        return _install(kept)
    finally:
        if src is not None:
            src.close()


def avatar_url(appid: str, openid: str, size: int = 100) -> str:
    """QQ 官方机器人头像直链,按 LGTBot 机器人的 appid + openid 推导。"""
    if not appid or not openid:
        return ''
    return f'https://q.qlogo.cn/qqapp/{appid}/{openid}/{size}'
