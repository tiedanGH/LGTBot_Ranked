"""运行状态:额度处理进度、最近一次同步 / 游戏结束消息 / 错误,供面板概览展示与重启后续接。

``last_processed`` 是额度检查已经处理到的 lgtbot.db 最大对局 id:重启或热重载后,只有 id 更大的
对局(插件停机期间结束、没收到游戏结束消息的局)会补做额度检查,已处理过的不会重复禁言。
首次运行没有这个值时以当时的最大 id 为基线,不追溯插件安装前的对局。
"""

from __future__ import annotations

from .. import jsonstore, paths

_PERSIST_KEYS = ('last_processed', 'listener_appid', 'last_sync', 'last_gameover', 'last_union_seen')


class Runtime:
    def __init__(self):
        self.last_processed: int | None = None
        self.listener_appid: str = ''
        self.last_sync: dict = {}
        self.last_gameover: dict = {}
        self.last_union_seen: float = 0.0
        self.snapshot: dict = {}            # 最近一次复制的 lgtbot.db 信息
        self.api: dict = {}                 # API 服务器状态(running / host / port / error)
        self.hook_registered: bool = False
        self.dirty = False

    def load(self) -> None:
        data = jsonstore.read_json(paths.data_file(paths.RUNTIME_FILE), {})
        data = data if isinstance(data, dict) else {}
        lp = data.get('last_processed')
        self.last_processed = int(lp) if isinstance(lp, (int, float)) else None
        self.listener_appid = str(data.get('listener_appid') or '')
        self.last_sync = data.get('last_sync') if isinstance(data.get('last_sync'), dict) else {}
        self.last_gameover = data.get('last_gameover') if isinstance(data.get('last_gameover'), dict) else {}
        self.last_union_seen = float(data.get('last_union_seen') or 0)
        self.dirty = False

    def save(self, force: bool = False) -> None:
        if not (self.dirty or force):
            return
        jsonstore.write_json(paths.data_file(paths.RUNTIME_FILE),
                             {k: getattr(self, k) for k in _PERSIST_KEYS})
        self.dirty = False

    def touch(self, **kw) -> None:
        for k, v in kw.items():
            setattr(self, k, v)
        self.dirty = True


RUNTIME = Runtime()
