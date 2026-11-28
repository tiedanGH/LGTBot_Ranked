"""union_openid ↔ 本插件机器人 openid 的映射。

QQ 的 openid 按机器人隔离(同一个玩家 / 群在每个机器人下的 openid 都不同)。两个机器人都开通
union_openid、并把「主 union_openid」绑定为 LGTBot 机器人的 appid 后,本插件机器人收到的事件里:
  · ``author.union_openid``     = 该玩家在 LGTBot 机器人下的 openid(= lgtbot.db 的 user_id)
  · ``d.union_group_openid``    = 该群在 LGTBot 机器人下的 openid(= lgtbot.db 的 group_id)
数据、API、面板都用 LGTBot 这一套 id;禁言、回复、入群事件则要用本插件机器人自己的 openid,
这里把两边对应起来并落盘。机器人账号的 union_openid 为空,不参与映射。

来源:本插件机器人收到的消息(author / mentions)、群事件的 union_group_openid、游戏结束消息
与 lgtbot.db 新对局的按序配对、入群事件、成员查询接口。映射按机器人 appid 分开存。
"""

from __future__ import annotations

import time

from .. import jsonstore, paths

_MAX_USERS = 100_000
_MAX_SEEN_BOTS = 50
_MAX_SEEN_GROUPS = 300


class IdMap:
    def __init__(self):
        self.users: dict[str, dict[str, str]] = {}     # appid → {union_openid: member_openid}
        self.groups: dict[str, dict[str, str]] = {}    # appid → {union_group_openid: group_openid}
        self.seen_bots: dict[str, dict[str, dict]] = {}    # appid → {member_openid: {name, last, groups}}
        self.seen_groups: dict[str, dict[str, dict]] = {}  # appid → {group_openid: {union, last}}
        self._rev_users: dict[str, dict[str, str]] = {}
        self._rev_groups: dict[str, dict[str, str]] = {}
        self.dirty = False

    # ──────── 持久化 ────────

    def load(self) -> None:
        data = jsonstore.read_json(paths.data_file(paths.IDMAP_FILE), {})
        data = data if isinstance(data, dict) else {}

        def _nested(key):
            raw = data.get(key)
            if not isinstance(raw, dict):
                return {}
            return {str(a): {str(k): v for k, v in (m or {}).items()} for a, m in raw.items() if isinstance(m, dict)}

        self.users = {a: {k: str(v) for k, v in m.items()} for a, m in _nested('users').items()}
        self.groups = {a: {k: str(v) for k, v in m.items()} for a, m in _nested('groups').items()}
        self.seen_bots = _nested('seen_bots')
        self.seen_groups = _nested('seen_groups')
        self._rev_users = {a: {v: k for k, v in m.items()} for a, m in self.users.items()}
        self._rev_groups = {a: {v: k for k, v in m.items()} for a, m in self.groups.items()}
        self.dirty = False

    def save(self, force: bool = False) -> None:
        if not (self.dirty or force):
            return
        jsonstore.write_json(paths.data_file(paths.IDMAP_FILE), {
            'users': self.users, 'groups': self.groups,
            'seen_bots': self.seen_bots, 'seen_groups': self.seen_groups,
        })
        self.dirty = False

    # ──────── 学习 ────────

    @staticmethod
    def _learn(fwd: dict, rev: dict, appid: str, local: str, union: str, cap: int) -> bool:
        if not appid or not local or not union:
            return False
        f = fwd.setdefault(appid, {})
        r = rev.setdefault(appid, {})
        if f.get(union) == local and r.get(local) == union:
            return False
        old_local = f.get(union)
        if old_local and r.get(old_local) == union:
            r.pop(old_local, None)
        old_union = r.get(local)
        if old_union and f.get(old_union) == local:
            f.pop(old_union, None)
        f[union] = local
        r[local] = union
        while len(f) > cap:
            u, l_ = next(iter(f.items()))
            f.pop(u, None)
            if r.get(l_) == u:
                r.pop(l_, None)
        return True

    def learn_user(self, appid, member: str, union: str) -> bool:
        changed = self._learn(self.users, self._rev_users, str(appid), str(member or ''), str(union or ''), _MAX_USERS)
        self.dirty |= changed
        return changed

    def learn_group(self, appid, group: str, union_group: str) -> bool:
        changed = self._learn(self.groups, self._rev_groups, str(appid), str(group or ''),
                              str(union_group or ''), _MAX_USERS)
        self.dirty |= changed
        return changed

    # ──────── 查询 ────────

    def member_of(self, appid, union: str) -> str:
        return self.users.get(str(appid), {}).get(str(union or ''), '')

    def union_of_member(self, appid, member: str) -> str:
        return self._rev_users.get(str(appid), {}).get(str(member or ''), '')

    def group_of(self, appid, union_group: str) -> str:
        return self.groups.get(str(appid), {}).get(str(union_group or ''), '')

    def union_of_group(self, appid, group: str) -> str:
        return self._rev_groups.get(str(appid), {}).get(str(group or ''), '')

    def mapped_groups(self, appid) -> set[str]:
        """已经知道 union_group_openid 的本插件机器人群 openid。"""
        return set(self._rev_groups.get(str(appid), {}))

    def appids(self) -> list[str]:
        return sorted(set(self.users) | set(self.groups))

    # ──────── 配置页辅助:最近看到的机器人 / 群 ────────

    def note_bot(self, appid, member: str, name: str, group: str) -> None:
        if not member:
            return
        bots = self.seen_bots.setdefault(str(appid), {})
        entry = bots.get(member) or {'name': '', 'last': 0, 'groups': []}
        now = time.time()
        changed = entry.get('name') != (name or entry.get('name')) or now - entry.get('last', 0) > 300
        entry['name'] = name or entry.get('name', '')
        entry['last'] = now
        gl = entry.setdefault('groups', [])
        if group and group not in gl:
            gl.append(group)
            del gl[:-5]
            changed = True
        bots[member] = entry
        if len(bots) > _MAX_SEEN_BOTS:
            oldest = min(bots, key=lambda k: bots[k].get('last', 0))
            bots.pop(oldest, None)
        self.dirty |= changed

    def note_group(self, appid, group: str, union_group: str) -> None:
        if not group:
            return
        groups = self.seen_groups.setdefault(str(appid), {})
        entry = groups.get(group)
        now = time.time()
        if entry and entry.get('union') == (union_group or entry.get('union')) and now - entry.get('last', 0) < 300:
            return
        groups[group] = {'union': union_group or (entry or {}).get('union', ''), 'last': now}
        if len(groups) > _MAX_SEEN_GROUPS:
            oldest = min(groups, key=lambda k: groups[k].get('last', 0))
            groups.pop(oldest, None)
        self.dirty = True


IDMAP = IdMap()
