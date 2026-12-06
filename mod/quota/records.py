"""本时段达上限记录、开局中断次数与禁言日志(data/mutes.json)。

``capped`` 只保存当前时段:进入新时段时清空(QQ 侧禁言到点自动解除,插件不需要做任何解除操作)。
每条记录的 ``interrupts`` 是本时段额度用完后仍开局的次数,达到 ``SENTENCE_AT`` 次即判禁言。
``log`` 是跨时段的操作流水,保留最近若干条,供面板「禁言管理」展示。
"""

from __future__ import annotations

import time

from .. import jsonstore, paths

_MAX_LOG = 500
SENTENCE_AT = 2         # 同一时段第几次在额度用完后开局时禁言

STATUS_TEXT = {
    'muted': '已禁言',
    'not_member': '不在群内',
    'admin': '群主/管理员不可禁言',
    'unmapped_user': '未建立玩家映射',
    'unmapped_group': '未建立群映射',
    'failed': '禁言失败',
    'disabled': '禁言已关闭',
    'unmuted': '已手动解除',
    'interrupted': '开局已中断',
    'interrupt_failed': '开局未能中断',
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

    def add_interrupt(self, uid: str, a_gid: str, *, ok: bool, game: str = '') -> int:
        """记一次额度用完后开局(不论是否中断成功);返回本时段累计次数。玩家须已有达上限记录。"""
        entry = self.capped.get(uid)
        if entry is None:
            return 0
        items = entry.setdefault('interrupts', [])
        items.append({'at': time.time(), 'a_gid': a_gid, 'ok': ok, 'game': game})
        self.dirty = True
        return len(items)

    def interrupts(self, uid: str) -> int:
        return len((self.capped.get(uid) or {}).get('interrupts') or [])

    def is_sentenced(self, uid: str) -> bool:
        """本时段已判禁言(额度用完后开局达到 SENTENCE_AT 次)。"""
        return self.interrupts(uid) >= SENTENCE_AT

    def pardoned(self, uid: str) -> bool:
        """管理员在面板上手动解除过禁言:入群、补禁与补检都不再禁言(再次违规开局照样禁言)。"""
        groups = (self.capped.get(uid) or {}).get('groups') or {}
        return any(g.get('status') == 'unmuted' for g in groups.values())

    def group_status(self, uid: str, a_gid: str) -> str:
        return ((self.capped.get(uid) or {}).get('groups') or {}).get(a_gid, {}).get('status', '')

    def set_group(self, uid: str, a_gid: str, *, status: str, b_gid: str = '', until: str = '',
                  msg: str = '', source: str = '', name: str = '') -> None:
        entry = self.capped.get(uid)
        if entry is not None:
            entry.setdefault('groups', {})[a_gid] = {'status': status, 'b_gid': b_gid, 'until': until,
                                                     'msg': msg, 'at': time.time()}
        self.note(uid, a_gid, status=status, b_gid=b_gid, until=until, msg=msg, source=source, name=name)

    def note(self, uid: str, a_gid: str, *, status: str, b_gid: str = '', until: str = '',
             msg: str = '', source: str = '', name: str = '') -> None:
        """只记一条日志,不改各群状态(开局中断等)。"""
        self.log.append({'ts': time.time(), 'uid': uid, 'name': name, 'a_gid': a_gid, 'b_gid': b_gid,
                         'status': status, 'until': until, 'msg': msg, 'source': source})
        del self.log[:-_MAX_LOG]
        self.dirty = True


RECORDS = Records()
