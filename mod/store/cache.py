"""对局缓存:从 lgtbot.db 副本载入排位群对局,之后全部查询都落在内存里。

lgtbot.db 只在 LGTBot 游戏结束时写入(``match_running.cc`` → ``RecordMatch``),所以缓存只在
同步时更新:平时一律读内存,不反复查库。缓存对象整体替换(写时复制),工作线程里构建好新对象后
回到事件循环一次性换上,读者不会看到半截状态。

表结构见引擎 ``bot_core/db_manager.cc``:
  · ``match(match_id, game_name, finish_time, group_id, host_user_id, user_count, multiple)``,
    finish_time 是引擎写入时的 ``datetime(CURRENT_TIMESTAMP, 'localtime')`` —— 服务器本地时间
  · ``user_with_match(user_id, match_id, game_score, zero_sum_score, top_score, level_score, ...)``,
    同一局的行按分数从高到低插入(rowid 递增),与游戏结束广播里「写入数据库成功」段的 @ 顺序一致

名次按 game_score 从高到低做竞赛排名:同分同名次,下一名跳过并列人数(1 1 3 4 4)。

``matches`` 是排位群的全部对局(游戏结束消息配对要用);``ranked`` 是其中计入排位赛的:比赛游戏、
排位赛开始时间之后结束、不在排位赛关闭的时段里、倍率不为 0。统计、额度、指令、面板、API 一律走
``ranked``。比赛游戏、开始时间与关闭时段记在缓存里,一变就全量重建 —— 后来才加进清单的游戏,之前在
排位群打的对局同样计入。
"""

from __future__ import annotations

import pathlib
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from ..config import game_key

_TIME_FMT = '%Y-%m-%d %H:%M:%S'


@dataclass(slots=True, frozen=True)
class PlayerResult:
    uid: str
    score: int
    rank: int
    zero_sum: int
    top: int
    level: float


@dataclass(slots=True, frozen=True)
class Match:
    id: int
    game: str
    finish_time: str
    ts: float
    group: str
    multiple: int
    players: tuple[PlayerResult, ...]


@dataclass(slots=True)
class PlayerAgg:
    total: int = 0
    firsts: int = 0
    last_ts: float = 0.0


@dataclass(slots=True)
class Cache:
    groups: frozenset = frozenset()
    games: tuple = ()                    # 比赛游戏(配置顺序)
    game_keys: frozenset = frozenset()   # 比赛游戏的比较口径(config.game_key)
    start_ts: float = 0.0                # 排位赛开始时刻,0 = 不限
    closed: tuple = ()                   # 排位赛关闭的时段 ((起, 止), ...),期间结束的对局不计入
    matches: list = field(default_factory=list)      # 排位群全部对局,按 match_id 升序
    ranked: list = field(default_factory=list)       # 其中计入排位赛的,按 match_id 升序
    by_id: dict = field(default_factory=dict)
    players: dict = field(default_factory=dict)      # uid → PlayerAgg(计入排位的对局)
    overall: dict = field(default_factory=dict)      # uid → 全部对局数(含非排位群 / 私信房)
    group_counts: Counter = field(default_factory=Counter)   # 计入排位的对局
    game_counts: Counter = field(default_factory=Counter)    # 计入排位的对局
    seen_games: Counter = field(default_factory=Counter)     # 排位群全部对局按游戏计数(配置页参考)
    max_id: int = 0          # 副本里 match 表的最大 id(全部群)
    total_rows: int = 0      # 副本里 match 表的行数(全部群),用于发现删改
    version: int = 0
    built_at: float = 0.0


_lock = threading.Lock()
_current = Cache()
_version = 0


def current() -> Cache:
    return _current


def install(new: Cache) -> Cache:
    """换上新缓存并分配版本号(API 的序列化结果按版本号缓存)。"""
    global _current, _version
    with _lock:
        _version += 1
        new.version = _version
        _current = new
    return new


# ──────── 载入 ────────────────────────────────────────────────────────────

def _connect(path: str) -> sqlite3.Connection:
    return sqlite3.connect(pathlib.Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5.0)


def parse_ts(finish_time: str) -> float:
    try:
        return datetime.strptime(str(finish_time), _TIME_FMT).timestamp()
    except (TypeError, ValueError):
        return 0.0


def ranks(scores: list[int]) -> list[int]:
    ordered = sorted(scores, reverse=True)
    first_pos = {}
    for i, s in enumerate(ordered):
        first_pos.setdefault(s, i + 1)
    return [first_pos[s] for s in scores]


def _load_matches(conn: sqlite3.Connection, groups: frozenset, after_id: int) -> list[Match]:
    if not groups:
        return []
    gl = sorted(groups)
    ph = ','.join('?' * len(gl))
    heads = conn.execute(
        f'SELECT match_id, game_name, finish_time, group_id, multiple FROM match '
        f'WHERE match_id > ? AND group_id IN ({ph}) ORDER BY match_id', (after_id, *gl)).fetchall()
    if not heads:
        return []
    rows: dict[int, list] = {}
    for mid, uid, score, zero_sum, top, level in conn.execute(
            f'SELECT u.match_id, u.user_id, u.game_score, u.zero_sum_score, u.top_score, u.level_score '
            f'FROM user_with_match u JOIN match m ON m.match_id = u.match_id '
            f'WHERE m.match_id > ? AND m.group_id IN ({ph}) ORDER BY u.match_id, u.rowid', (after_id, *gl)):
        rows.setdefault(mid, []).append((str(uid), int(score), int(zero_sum), int(top), float(level)))
    out = []
    intern = {}
    for mid, game, finish_time, gid, multiple in heads:
        prow = rows.get(mid, [])
        rk = ranks([r[1] for r in prow])
        players = tuple(
            PlayerResult(intern.setdefault(r[0], r[0]), r[1], rk[i], r[2], r[3], r[4])
            for i, r in enumerate(prow))
        out.append(Match(int(mid), str(game or ''), str(finish_time or ''), parse_ts(finish_time),
                         str(gid or ''), int(multiple or 0), players))
    return out


def is_ranked(cache: Cache, m: Match) -> bool:
    """计入排位赛:比赛游戏、开始时间之后结束、不在关闭时段里、倍率不为 0(倍率 0 的局引擎本就不写库,这里兜底)。"""
    return m.multiple > 0 and m.ts >= cache.start_ts and game_key(m.game) in cache.game_keys and not any(a <= m.ts < b for a, b in cache.closed)


def _apply(cache: Cache, matches: list[Match]) -> None:
    for m in matches:
        cache.matches.append(m)
        cache.by_id[m.id] = m
        cache.seen_games[m.game] += 1
        if not is_ranked(cache, m):
            continue
        cache.ranked.append(m)
        cache.group_counts[m.group] += 1
        cache.game_counts[m.game] += 1
        for p in m.players:
            agg = cache.players.get(p.uid)
            if agg is None:
                agg = cache.players[p.uid] = PlayerAgg()
            agg.total += 1
            if p.rank == 1:
                agg.firsts += 1
            if m.ts > agg.last_ts:
                agg.last_ts = m.ts


def _head(conn: sqlite3.Connection) -> tuple[int, int]:
    max_id, total = conn.execute('SELECT IFNULL(MAX(match_id), 0), COUNT(*) FROM match').fetchone()
    return int(max_id), int(total)


def load_full(path: str, groups: frozenset, games: tuple = (), start_ts: float = 0.0, closed: tuple = ()) -> Cache:
    conn = _connect(path)
    try:
        max_id, total = _head(conn)
        cache = Cache(groups=frozenset(groups), games=tuple(games), game_keys=frozenset(game_key(g) for g in games),
                      start_ts=float(start_ts or 0.0), closed=tuple(closed), max_id=max_id, total_rows=total, built_at=time.time())
        cache.overall = {str(u): int(n) for u, n in conn.execute(
            'SELECT user_id, COUNT(*) FROM user_with_match GROUP BY user_id')}
        _apply(cache, _load_matches(conn, cache.groups, 0))
        return cache
    finally:
        conn.close()


def load_incremental(path: str, old: Cache) -> tuple[Cache, list[Match], bool]:
    """在旧缓存上追加新对局;发现删改(行数 / 最大 id 对不上)就退回全量重建。

    返回 (新缓存, 本次新增的排位对局, 是否全量重建)。全量重建时「新增」为空 —— 无法区分哪些是新的。
    """
    conn = _connect(path)
    try:
        max_id, total = _head(conn)
        kept = conn.execute('SELECT COUNT(*) FROM match WHERE match_id <= ?', (old.max_id,)).fetchone()[0]
        if max_id < old.max_id or kept != old.total_rows:
            conn.close()
            return load_full(path, old.groups, old.games, old.start_ts, old.closed), [], True
        if max_id == old.max_id:
            return old, [], False
        new_matches = _load_matches(conn, old.groups, old.max_id)
        cache = Cache(groups=old.groups, games=old.games, game_keys=old.game_keys, start_ts=old.start_ts, closed=old.closed,
                      matches=list(old.matches), ranked=list(old.ranked), by_id=dict(old.by_id),
                      players={u: PlayerAgg(a.total, a.firsts, a.last_ts) for u, a in old.players.items()},
                      overall=dict(old.overall), group_counts=Counter(old.group_counts),
                      game_counts=Counter(old.game_counts), seen_games=Counter(old.seen_games),
                      max_id=max_id, total_rows=total, built_at=time.time())
        for u, n in conn.execute('SELECT user_id, COUNT(*) FROM user_with_match WHERE match_id > ? '
                                 'GROUP BY user_id', (old.max_id,)):
            cache.overall[str(u)] = cache.overall.get(str(u), 0) + int(n)
        _apply(cache, new_matches)
        return cache, new_matches, False
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


# ──────── 查询(全部走内存) ────────────────────────────────────────────────

def iter_since(cache: Cache, start_ts: float):
    """倒序遍历 finish 时间 ≥ start_ts 的排位对局(只含计入排位赛的)。

    对局按 id 升序,id 越大越晚结束;服务器校时可能让相邻对局的时间略有倒挂,
    越过起点后再多扫一小时余量才停,不会漏掉边界附近的局。
    """
    slack = start_ts - 3600
    for m in reversed(cache.ranked):
        if m.ts < slack:
            break
        if m.ts >= start_ts:
            yield m


def counts_between(cache: Cache, start_ts: float, end_ts: float, keep=None) -> Counter:
    """时间段内每位玩家的排位局数;``keep(match)`` 可再筛一道(额度只算本周游戏)。"""
    out = Counter()
    for m in iter_since(cache, start_ts):
        if m.ts < end_ts and (keep is None or keep(m)):
            for p in m.players:
                out[p.uid] += 1
    return out


def matches_between(cache: Cache, start_ts: float, end_ts: float) -> list[Match]:
    return sorted((m for m in iter_since(cache, start_ts) if m.ts < end_ts), key=lambda m: m.id)
