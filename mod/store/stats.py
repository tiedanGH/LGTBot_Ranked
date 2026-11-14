"""运行统计:API 调用次数(总计 / 按接口 / 按天)、同步次数、游戏结束消息数、禁言次数等。

计数在内存里累加,由 lifecycle 的后台任务定期落盘到 data/stats.json(只在有变化时写)。
"""

from __future__ import annotations

from datetime import datetime

from .. import jsonstore, paths

_KEEP_DAYS = 60


class Stats:
    def __init__(self):
        self.counters: dict[str, int] = {}
        self.api_by_path: dict[str, int] = {}
        self.api_by_day: dict[str, int] = {}
        self.since: float = 0.0
        self.dirty = False

    def load(self) -> None:
        data = jsonstore.read_json(paths.data_file(paths.STATS_FILE), {})
        data = data if isinstance(data, dict) else {}

        def _ints(raw):
            return {str(k): int(v) for k, v in (raw or {}).items() if isinstance(v, (int, float))} \
                if isinstance(raw, dict) else {}

        self.counters = _ints(data.get('counters'))
        self.api_by_path = _ints(data.get('api_by_path'))
        self.api_by_day = _ints(data.get('api_by_day'))
        self.since = float(data.get('since') or 0) or datetime.now().timestamp()
        self.dirty = False

    def save(self, force: bool = False) -> None:
        if not (self.dirty or force):
            return
        jsonstore.write_json(paths.data_file(paths.STATS_FILE), {
            'counters': self.counters, 'api_by_path': self.api_by_path,
            'api_by_day': self.api_by_day, 'since': self.since,
        })
        self.dirty = False

    def incr(self, key: str, n: int = 1) -> None:
        self.counters[key] = self.counters.get(key, 0) + n
        self.dirty = True

    def get(self, key: str) -> int:
        return self.counters.get(key, 0)

    def api_hit(self, path: str) -> None:
        day = datetime.now().strftime('%Y-%m-%d')
        self.counters['api_calls'] = self.counters.get('api_calls', 0) + 1
        self.api_by_path[path] = self.api_by_path.get(path, 0) + 1
        self.api_by_day[day] = self.api_by_day.get(day, 0) + 1
        if len(self.api_by_day) > _KEEP_DAYS:
            for d in sorted(self.api_by_day)[:-_KEEP_DAYS]:
                self.api_by_day.pop(d, None)
        self.dirty = True

    def api_today(self) -> int:
        return self.api_by_day.get(datetime.now().strftime('%Y-%m-%d'), 0)


STATS = Stats()
