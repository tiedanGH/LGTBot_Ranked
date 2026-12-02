"""LGTBot 房间消息里的「游戏名称 / 倍率」:排位群开了不计入排位赛或不消耗额度的游戏时回复一句提醒。

引擎 ``bot_core/match/match_phase_base.cc::BriefInfo`` 在建房、加入 / 退出、改设置的回复末尾附带::

    游戏名称：<游戏>
    - 倍率：<倍率>          试玩局显示「0（开启计分后为 N）」
    - 当前用户数：<N>
    - 当前电脑数：<N>

建房那条以「现在玩家可以在群里通过「#加入」报名比赛」开头(``match_manager.cc::StartGame``)。

三种情况提醒,按顺序判定:游戏不在比赛游戏清单里(红叉);倍率为 0(引擎不写库,也就不计入排位赛);
不是本周游戏(不消耗额度;对玩家说「不会计入排位赛」指 API 调用方的排位统计不计入,本插件 API 照常返回这局)。
前后两种都列出本周游戏,没设本周游戏时列比赛游戏。
加入 / 退出的回复每次都带这一段,所以同一个房间只在判定变化时提醒一次;新建房间或游戏结束后重新计算。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import config, framework
from ..store.stats import STATS

NEW_ROOM_MARK = '报名比赛'
_BRIEF_RE = re.compile(r'游戏名称[：:]\s*([^\r\n]+?)\s*\r?\n\s*-?\s*倍率[：:]\s*(\d+)')
_MD_UNESCAPE_RE = re.compile(r'\\([#*_`~\[\]<>|\\])')

_last: dict[str, tuple[str, str]] = {}     # 排位群 → 上次判定的 (游戏, 情况)


@dataclass(slots=True, frozen=True)
class Room:
    game: str
    multiple: int
    created: bool      # 是不是建房那条消息


def parse(text: str) -> Room | None:
    """不带房间信息的消息返回 None。"""
    m = _BRIEF_RE.search(text or '')
    if m is None:
        return None
    game = _MD_UNESCAPE_RE.sub(r'\1', m.group(1)).strip()
    return Room(game, int(m.group(2)), NEW_ROOM_MARK in text) if game else None


def _listing(cfg: dict) -> str:
    """提醒里列出的游戏:设了本周游戏列本周游戏,没设时列比赛游戏。"""
    if cfg['weekly_games']:
        return '本周游戏：' + ' '.join(cfg['weekly_games'])
    return '比赛游戏列表：' + (' '.join(cfg['ranking_games']) or '未设置')


def check(room: Room, cfg: dict) -> tuple[str, str]:
    """返回 (情况, 提醒文本);情况为空表示这个房间的对局计入排位赛并消耗额度。"""
    key = config.game_key(room.game)
    if key not in config.game_keys(cfg):
        return 'unlisted', f'❌ 此游戏不在排位赛比赛游戏清单，不会计入排位赛。{_listing(cfg)}'
    if room.multiple == 0:
        return 'zero', '⚠️ 无倍率游戏不会被计入排位赛，也不会消耗比赛额度。'
    weekly = config.weekly_keys(cfg)
    if weekly and key not in weekly:
        return 'offweek', f'⚠️ 此游戏不是本周游戏，不会计入排位赛。{_listing(cfg)}'
    return '', ''


def should_warn(gid: str, room: Room, kind: str) -> bool:
    """记下这次判定;有情况且与上次不同才提醒(建房消息不看上次)。"""
    key = (config.game_key(room.game), kind)
    prev = None if room.created else _last.get(gid)
    _last[gid] = key
    return bool(kind) and key != prev


def forget(gid: str) -> None:
    """游戏结束:下一个房间重新判定。"""
    _last.pop(gid, None)


async def send(appid: str, b_gid: str, msg_id: str, content: str) -> None:
    bot = framework.get_bot(appid)
    if bot is None:
        return
    STATS.incr('game_warnings')
    try:
        await bot.sender.send_to_group(b_gid, content, msg_id=msg_id or None)
    except Exception as e:
        framework.log.warning(f'发送开局提醒失败 ({b_gid}): {e}')
