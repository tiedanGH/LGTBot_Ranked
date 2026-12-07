"""同步编排:复制 lgtbot.db → 刷新对局缓存 → 刷新昵称 → 配对学习映射 → 额度检查 → 同对手连战提醒。

触发:收到游戏结束消息(防抖合并同时结束的多局)、插件启动、配置变更、面板手动。同一时刻只跑一个同步;
复制与查询放进工作线程,不卡事件循环。lgtbot.db 只在游戏结束时变化,平时没有任何读库动作。

配对:游戏结束消息里「写入数据库成功」段的玩家顺序与零和 / 头名 / 等级分数,跟库里新对局逐行比对
(见 listener/gameover.py),对上后得到这一局在库里的 match_id —— 额度提示就回复到这条消息上;
消息里的 @ 是本插件机器人视角的 openid,与库里同位置的 user_id 一一对应,顺带学进 id 映射,
即使玩家只点按钮参赛、从没在群里说过话,也能在禁言时找到他。配对在排位群全部对局里找(不计入排位的
游戏一样能学映射),额度检查只看计入排位赛的新对局。
"""

from __future__ import annotations

import asyncio
import time

from . import config, framework, paths, ranking, season
from .listener import gameover
from .quota import enforcer, rematch
from .store import cache as cache_mod
from .store import names as names_mod
from .store import snapshot
from .store.idmap import IDMAP
from .store.runtime import RUNTIME
from .store.stats import STATS

DEBOUNCE = 1.5          # 同时结束的几局合并成一次同步
RETRY_DELAY = 3.0       # 有游戏结束消息没配上对局时,稍后再同步一次
MAX_ATTEMPTS = 3
PENDING_TTL = 180.0
PAIR_WINDOW = 60        # 只在最新的若干局里找配对
_PAIRED_KEEP = 500


class Syncer:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._pending: list[gameover.GameOverEvent] = []
        self._handle: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task] = set()
        self._paired: dict[int, None] = {}
        self.running = False

    # ──────── 调度 ────────

    def request(self, reason: str, ev: gameover.GameOverEvent | None = None, delay: float | None = None) -> None:
        if ev is not None:
            self._pending.append(ev)
        if self._handle is not None:
            return
        loop = asyncio.get_running_loop()
        self._handle = loop.call_later(DEBOUNCE if delay is None else delay, self._fire, reason)

    def _fire(self, reason: str) -> None:
        self._handle = None
        self.spawn(self.run(reason))

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def cancel(self) -> None:
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        for task in list(self._tasks):
            task.cancel()

    @property
    def pending(self) -> int:
        return len(self._pending)

    # ──────── 主流程 ────────

    async def run(self, reason: str, *, full: bool = False) -> dict:
        async with self._lock:
            self.running = True
            started = time.monotonic()
            result = {'ts': time.time(), 'reason': reason, 'full': False, 'new': 0, 'error': ''}
            try:
                await self._run(result, full)
                STATS.incr('syncs')
            except snapshot.SnapshotError as e:
                result['error'] = str(e)
                STATS.incr('sync_failures')
                framework.log.warning(f'[同步] {e}')
            except Exception as e:
                result['error'] = f'{type(e).__name__}: {e}'
                STATS.incr('sync_failures')
                framework.report(f'排位数据同步失败：{result["error"]}')
            finally:
                result['elapsed'] = round(time.monotonic() - started, 3)
                RUNTIME.touch(last_sync=result)
                self.running = False
            if self._pending:
                self.request('retry', delay=RETRY_DELAY)
            return result

    async def _run(self, result: dict, full: bool) -> None:
        cfg = config.get()
        groups = frozenset(ranking.resolved(cfg))
        games = tuple(cfg['ranking_games'])
        start = config.start_ts(cfg)
        closed = season.windows()
        dst = paths.data_file(paths.SNAPSHOT_FILE)
        RUNTIME.snapshot = await asyncio.to_thread(snapshot.copy, paths.resolve(cfg['lgtbot_db_path']), dst)

        old = cache_mod.current()
        if full or not old.built_at or (old.groups, old.games, old.start_ts, old.closed) != (groups, games, start, closed):
            new = await asyncio.to_thread(cache_mod.load_full, dst, groups, games, start, closed)
            result['full'] = True
        else:
            new, _added, rebuilt = await asyncio.to_thread(cache_mod.load_incremental, dst, old)
            result['full'] = rebuilt
        if new is not old:
            cache_mod.install(new)

        await asyncio.to_thread(names_mod.refresh, cfg['lgtbot_appid'], groups, list(new.players))
        targets = self._pair(new)

        last = RUNTIME.last_processed
        if last is None:
            # 首次运行:以当前最大 id 为基线,不追溯插件安装前的对局
            RUNTIME.touch(last_processed=new.max_id)
            framework.log.info(f'[同步] 首次运行，额度检查从对局 #{new.max_id} 之后开始')
            return
        fresh = []
        for m in reversed(new.matches):
            if m.id <= last:
                break
            fresh.append(m)
        fresh.reverse()
        result['new'] = len(fresh)
        ranked = [m for m in fresh if cache_mod.is_ranked(new, m)]
        # 排位赛关闭期间不做额度检查;处理进度照常推进,重新开启后不会回头补检
        if ranked and season.is_open(cfg):
            summary = await enforcer.process_new_matches(ranked, targets, RUNTIME.listener_appid,
                                                         source='gameover' if targets else 'catchup')
            result['capped'] = summary.get('capped', 0)
            try:
                await rematch.remind(ranked, targets, RUNTIME.listener_appid)
            except Exception as e:      # 附带的提醒出错不影响处理进度
                framework.log.warning(f'[连战提醒] 检查 / 发送出错: {e}')
        if new.max_id != last:
            # 库被删改导致最大 id 变小时也跟着改,否则之后 id 较小的新对局会被当成已处理
            RUNTIME.touch(last_processed=new.max_id)

    # ──────── 配对 ────────

    def _pair(self, cache: cache_mod.Cache) -> dict[int, gameover.GameOverEvent]:
        targets: dict[int, gameover.GameOverEvent] = {}
        if not self._pending:
            return targets
        recent = [m for m in cache.matches[-PAIR_WINDOW:] if m.id not in self._paired]
        still = []
        now = time.time()
        for ev in self._pending:
            m = self._find(ev, recent)
            if m is None:
                ev.attempts += 1
                if ev.attempts < MAX_ATTEMPTS and now - ev.ts < PENDING_TTL:
                    still.append(ev)
                else:
                    framework.log.warning(f'[同步] 群 {ev.a_gid or ev.b_gid} 的游戏结束消息在 lgtbot.db 里没找到对应对局')
                continue
            recent.remove(m)
            self._paired[m.id] = None
            while len(self._paired) > _PAIRED_KEEP:
                self._paired.pop(next(iter(self._paired)))
            targets[m.id] = ev
            self._learn(ev, m)
        self._pending = still
        return targets

    @staticmethod
    def _find(ev: gameover.GameOverEvent, recent: list):
        candidates = [m for m in recent if not ev.a_gid or m.group == ev.a_gid]
        exact = [m for m in candidates if gameover.fingerprint_matches(ev.parsed.db_rows, m.players)]
        if exact:
            return exact[-1]
        if not ev.parsed.db_rows and ev.a_gid:
            # 解析不出分数段时退而求其次:该群最近 10 分钟内唯一的一局
            close = [m for m in candidates if abs(m.ts - ev.ts) < 600]
            if len(close) == 1:
                return close[0]
        return None

    @staticmethod
    def _learn(ev: gameover.GameOverEvent, m) -> None:
        if ev.b_gid and m.group:
            IDMAP.learn_group(ev.appid, ev.b_gid, m.group)
        if len(ev.parsed.db_rows) != len(m.players):
            return
        for row, p in zip(ev.parsed.db_rows, m.players):
            # QQ 没把 @ 换成接收方 id 时,消息里就是 LGTBot 视角的 id,不能当成映射
            if row.mention and row.mention != p.uid:
                IDMAP.learn_user(ev.appid, row.mention, p.uid)


SYNC = Syncer()
