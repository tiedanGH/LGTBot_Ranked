"""本时段达上限记录与禁言日志(data/mutes.json)。

``capped`` 只保存当前时段:进入新时段时清空(QQ 侧禁言到点自动解除,插件不需要做任何解除操作)。
``log`` 是跨时段的操作流水,保留最近若干条,供面板「禁言管理」展示。
"""

from __future__ import annotations

import time

from .. import jsonstore, paths

_MAX_LOG = 500

STATUS_TEXT = {
    'muted': '已禁言',
    'not_member': '不在群内',
    'admin': '群主/管理员不可禁言',
    'unmapped_user': '未建立玩家映射',
    'unmapped_group': '未建立群映射',
    'failed': '禁言失败',
    'disabled': '自动禁言已关闭',
    'unmuted': '已手动解除',
}


class Records:
    def __init__(self):
        self.period: str = ''
        self.capped: dict[str, dict] = {}
        self.log: list[dict] = []
        self.dirty = False

    def load(self) -> None:
        data = jsonstore.read_json(paths.data_file(paths.RECORDS_FILE), {})
        data = data if isinstance(data, dict) else {}
        self.period = str(data.get('period') or '')
        self.capped = data.get('capped') if isinstance(data.get('capped'), dict) else {}
        self.log = [e for e in (data.get('log') or []) if isinstance(e, dict)][-_MAX_LOG:]
        self.dirty = False

    def save(self, force: bool = False) -> None:
        if not (self.dirty or force):
            return
        jsonstore.write_json(paths.data_file(paths.RECORDS_FILE),
                             {'period': self.period, 'capped': self.capped, 'log': self.log})
        self.dirty = False

    def ensure_period(self, key: str) -> None:
        if key != self.period:
            self.period = key
            self.capped = {}
            self.dirty = True

    def is_capped(self, uid: str) -> bool:
        return uid in self.capped

    def mark_capped(self, uid: str, count: int, match_id: int | None, source: str) -> dict:
        entry = self.capped.get(uid)
        if entry is None:
            entry = self.capped[uid] = {'at': time.time(), 'count': count, 'match_id': match_id,
                                        'source': source, 'groups': {}}
        else:
            entry['count'] = max(int(entry.get('count') or 0), count)
        self.dirty = True
        return entry

    def group_status(self, uid: str, a_gid: str) -> str:
        return ((self.capped.get(uid) or {}).get('groups') or {}).get(a_gid, {}).get('status', '')

    def set_group(self, uid: str, a_gid: str, *, status: str, b_gid: str = '', until: str = '',
                  msg: str = '', source: str = '', name: str = '') -> None:
        entry = self.capped.get(uid)
        if entry is not None:
            entry.setdefault('groups', {})[a_gid] = {'status': status, 'b_gid': b_gid, 'until': until,
                                                     'msg': msg, 'at': time.time()}
        self.log.append({'ts': time.time(), 'uid': uid, 'name': name, 'a_gid': a_gid, 'b_gid': b_gid,
                         'status': status, 'until': until, 'msg': msg, 'source': source})
        del self.log[:-_MAX_LOG]
        self.dirty = True


RECORDS = Records()
