"""LGTBot 房间消息:识别建房 / 加入 / 改设置、开局与解散,排位群只许开排位游戏。

引擎 ``bot_core/match/match_phase_base.cc::BriefInfo`` 在建房、加入 / 退出、改设置的回复末尾附带::

    游戏名称：<游戏>
    - 倍率：<倍率>          试玩局显示「0（开启计分后为 N）」
    - 当前用户数：<N>
    - 当前电脑数：<N>

建房那条以「现在玩家可以在群里通过「/加入」报名比赛」开头(``match_manager.cc::StartGame``),加入那条以
「玩家 @X 加入了游戏」开头(``match_lobby.cc::Join``)。开局时 ``match.cc`` 用 BoardcastAtAll 先 @ 全部玩家,
再写「游戏开始，您可以使用「帮助」命令」;房间被解散或中断时同样 @ 全部玩家,写「游戏已解散」「游戏已中断」,
所有人退出时写「所有玩家都退出了游戏，游戏解散」。一个群同一时刻只有一个房间,所以按群记住最近一次的房间信息,
开局消息不带游戏名称,靠它判断这局开的是什么游戏。文案里的指令前缀是桥接层编译引擎时设的 ``META_COMMAND_SIGN``
(现为 /,引擎默认 #),识别只认前缀以外的文字。

判定按顺序:游戏不在比赛游戏清单里(unlisted);设了本周游戏而它不是本周游戏(offweek);倍率为 0(zero,
引擎不写库,不计入排位赛也不消耗额度)。排位赛进行中,前两种房间由 LGTBot 消息 API 发「%中断」强制解散并说明
只能开哪些游戏;没配 token、还没到开始时间、比赛游戏清单为空(还没配好)或中断失败时只回复提醒。倍率 0 只提醒。对玩家说「不会计入排位赛」
指 API 调用方的排位统计不计入,本插件 API 照常返回这局。
加入 / 退出的回复每次都带房间信息,同一个房间只在判定变化时处理一次;新建房间、解散或游戏结束后重新计算。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import config, framework, lgtapi, season
from ..store.stats import STATS
from .gameover import MENTION

NEW_ROOM_MARK = '报名比赛'
START_MARK = '游戏开始，您可以使用「帮助」命令'
CLOSED_MARKS = ('游戏已解散', '游戏已中断', '游戏解散')
BLOCKED = frozenset({'unlisted', 'offweek'})     # 排位赛进行中要中断的房间
_BRIEF_RE = re.compile(r'游戏名称[：:]\s*([^\r\n]+?)\s*\r?\n\s*-?\s*倍率[：:]\s*(\d+)')
_JOIN_RE = re.compile(rf'玩家\s*{MENTION}\s*加入了游戏')
_MENTION_RE = re.compile(MENTION)
_MD_UNESCAPE_RE = re.compile(r'\\([#*_`~\[\]<>|\\])')


@dataclass(slots=True, frozen=True)
class Room:
    game: str
    multiple: int
    created: bool          # 是不是建房那条消息
    joined: str = ''       # 「玩家 @X 加入了游戏」里的 X(本插件机器人视角的 openid)


_last: dict[str, tuple[str, str]] = {}     # 排位群 → 上次判定的 (游戏, 情况)
_rooms: dict[str, Room] = {}               # 排位群 → 最近一次的房间信息


def parse(text: str) -> Room | None:
    """不带房间信息的消息返回 None。"""
    m = _BRIEF_RE.search(text or '')
    if m is None:
        return None
    game = _MD_UNESCAPE_RE.sub(r'\1', m.group(1)).strip()
    if not game:
        return None
    j = _JOIN_RE.search(text)
    return Room(game, int(m.group(2)), NEW_ROOM_MARK in text, (j.group(1) or j.group(2)) if j else '')


def parse_start(text: str) -> list[str] | None:
    """开局消息返回被 @ 的玩家(本插件机器人视角的 openid,按出现顺序去重);不是开局消息返回 None。"""
    text = text or ''
    i = text.find(START_MARK)
    if i < 0:
        return None
    return list(dict.fromkeys(a or b for a, b in _MENTION_RE.findall(text[:i])))


def is_closed(text: str) -> bool:
    """房间解散 / 中断(没有写库的结束)。"""
    return any(mark in (text or '') for mark in CLOSED_MARKS)


def remember(gid: str, room: Room) -> None:
    _rooms[gid] = room


def room_of(gid: str) -> Room | None:
    return _rooms.get(gid)


def _listing(cfg: dict) -> str:
    """提醒里列出的游戏(顿号分隔):设了本周游戏列本周游戏,没设时列比赛游戏。"""
    if cfg['weekly_games']:
        return '本周游戏：' + '、'.join(cfg['weekly_games'])
    return '比赛游戏列表：' + ('、'.join(cfg['ranking_games']) or '未设置')


def check(room: Room, cfg: dict) -> tuple[str, str]:
    """返回 (情况, 提醒文本);情况为空表示这个房间的对局计入排位赛并消耗额度。"""
    key = config.game_key(room.game)
    if key not in config.game_keys(cfg):
        return 'unlisted', f'❌ 此游戏不在排位赛比赛游戏清单，不会计入排位赛。{_listing(cfg)}'
    weekly = config.weekly_keys(cfg)
    if weekly and key not in weekly:
        return 'offweek', f'⚠️ 此游戏不是本周游戏，不会计入排位赛。{_listing(cfg)}'
    if room.multiple == 0:
        return 'zero', '⚠️ 无倍率游戏不会被计入排位赛，也不会消耗比赛额度。'
    return '', ''


def can_interrupt(cfg: dict) -> bool:
    """不许开的房间要不要中断:排位赛进行中、配了消息 API token,且比赛游戏清单不为空(为空时所有游戏都不许开,多半是还没配好)。"""
    return bool(cfg['ranking_games']) and season.in_progress(cfg) and lgtapi.configured(cfg)


def blocked_text(room: Room, cfg: dict, ok: bool, err: str = '') -> str:
    only = '本周游戏' if cfg['weekly_games'] else '比赛游戏'
    result = '已强制中断' if ok else f'中断失败（{err}）'
    return f'❌ 排位赛进行中，排位群只能开{only}，「{room.game}」房间{result}。{_listing(cfg)}'


def should_warn(gid: str, room: Room, kind: str) -> bool:
    """记下这次判定;有情况且与上次不同才处理(建房消息不看上次)。"""
    key = (config.game_key(room.game), kind)
    prev = None if room.created else _last.get(gid)
    _last[gid] = key
    return bool(kind) and key != prev


def forget(gid: str) -> None:
    """房间结束(游戏结束 / 解散):下一个房间重新判定。"""
    _last.pop(gid, None)
    _rooms.pop(gid, None)


async def enforce(appid: str, a_gid: str, b_gid: str, msg_id: str, room: Room, kind: str, warn: str) -> None:
    """不许开的房间能中断(``can_interrupt``)就中断并说明;其余情况回复提醒。"""
    cfg = config.get()
    content = warn
    if kind in BLOCKED and can_interrupt(cfg):
        ok, err = await lgtapi.interrupt(a_gid, cfg)
        STATS.incr('room_interrupts' if ok else 'interrupt_failures')
        framework.log.info(f'[房间管控] 群 {a_gid or b_gid} 开了「{room.game}」，' + ('已中断' if ok else f'中断失败：{err}'))
        content = blocked_text(room, cfg, ok, err)
    await send(appid, b_gid, msg_id, content)


async def send(appid: str, b_gid: str, msg_id: str, content: str) -> None:
    bot = framework.get_bot(appid)
    if bot is None:
        return
    STATS.incr('game_warnings')
    try:
        await bot.sender.send_to_group(b_gid, content, msg_id=msg_id or None)
    except Exception as e:
        framework.log.warning(f'发送房间提醒失败 ({b_gid}): {e}')
