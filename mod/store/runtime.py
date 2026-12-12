"""运行状态:额度处理进度、最近一次同步 / 游戏结束消息 / 错误,供面板概览展示与重启后续接。

``last_processed`` 是额度检查已经处理到的 lgtbot.db 最大对局 id:重启或热重载后,只有 id 更大的
对局(插件停机期间结束、没收到游戏结束消息的局)会补做额度检查,已处理过的不会重复禁言。
首次运行没有这个值时以当时的最大 id 为基线,不追溯插件安装前的对局。

``closed_since`` / ``closed_windows`` 是排位赛总开关关闭的时段(见 season.py),缓存按它过滤。
``at_all`` 是最近一次刷新 @全体 的批次与各群结果(批次标识用来防重复发送,重启后也不会再发一遍);
``lgtapi_last`` 是最近一次调用 LGTBot 消息 API 的结果;``week_switch`` 是本周游戏自动切换的进度
(开始日期、最近一次切换的日期)与那次切换公告的各群结果;``multi_matches`` 是最近有电脑参与的双人对局 id
(库里只记真人,看起来像双人对局,连战提醒不算)。
"""

from __future__ import annotations

from .. import jsonstore, paths

_PERSIST_KEYS = ('last_processed', 'listener_appid', 'last_sync', 'last_gameover', 'last_union_seen', 'closed_since', 'closed_windows', 'at_all', 'lgtapi_last', 'week_switch', 'multi_matches')


def _windows(value) -> list:
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, (list, tuple)) and len(item) == 2 and all(isinstance(x, (int, float)) for x in item):
            out.append([float(item[0]), float(item[1])])
    return out


class Runtime:
    def __init__(self):
        self.last_processed: int | None = None
        self.listener_appid: str = ''
        self.last_sync: dict = {}
        self.last_gameover: dict = {}
        self.last_union_seen: float = 0.0
        self.closed_since: float | None = None      # 排位赛关闭的时刻(开着时为 None)
        self.closed_windows: list = []              # 已结束的关闭时段 [[起, 止], ...]
        self.at_all: dict = {}              # 最近一次刷新 @全体:{key, ts, results: {群: {ok, msg}}}
        self.lgtapi_last: dict = {}         # 最近一次调用 LGTBot 消息 API:{ts, ok, msg, content, group}
        self.week_switch: dict = {}         # 本周游戏自动切换:{start, key, ts, games, results: {群: {ok, msg}}}
        self.multi_matches: list = []       # 最近有电脑参与的双人对局 id(升序)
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
        cs = data.get('closed_since')
        self.closed_since = float(cs) if isinstance(cs, (int, float)) else None
        self.closed_windows = _windows(data.get('closed_windows'))
        self.at_all = data.get('at_all') if isinstance(data.get('at_all'), dict) else {}
        self.lgtapi_last = data.get('lgtapi_last') if isinstance(data.get('lgtapi_last'), dict) else {}
        self.week_switch = data.get('week_switch') if isinstance(data.get('week_switch'), dict) else {}
        multi = data.get('multi_matches')
        self.multi_matches = [int(x) for x in multi if isinstance(x, (int, float))] if isinstance(multi, list) else []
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
