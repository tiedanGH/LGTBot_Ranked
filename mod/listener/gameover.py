"""游戏结束消息的识别与解析,对照引擎 ``bot_core/match/match_running.cc::ApplyChildGameOverFromScores``。

引擎在游戏结束时用一个 Boardcast 发出整段结算,桥接层合并成一条文本消息::

    游戏结束，公布分数：
    [1号：<@A>] 30
    [2号：机器人0号] 10
    感谢诸位参与！

    游戏结果写入数据库成功：
    <@A>：[零和+5] [头名+3] [等级+1.234560]
    ...
    (有用户获得新成就:……)

结尾只会是下面之一,只有第一种写了 lgtbot.db:
  · 「游戏结果写入数据库成功：」              RecordMatch 已提交事务
  · 「游戏结果不记录：因为……」               玩家数小于 2 / 未连接数据库 / 非正式游戏
  · 「[错误] 游戏结果写入数据库失败……」      事务回滚

RecordMatch 在拼这条消息的过程中同步完成并提交,消息之后才发出,所以收到消息时 lgtbot.db 里一定
已经有这一局。「写入数据库成功」段按 score_info 顺序逐行列出玩家,与 user_with_match 的插入顺序一致,
每行带零和 / 头名 / 等级三项分数(等级是 std::to_string(double),六位小数),可以和库里的新对局逐行比对,
把消息里的 @(本插件机器人视角的 openid)和库里的 user_id(LGTBot 视角)一一对上。

LGTBot 插件按原生 markdown 发送,其他机器人收到时 content 就是 markdown 原文,@ 被 QQ 换成接收方
自己的 ``<@member_openid>``;桥接层也可能输出官方 ``<qqbot-at-user id="..." />`` 标签,两种都认。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

GAME_OVER_MARK = '游戏结束，公布分数'
RECORDED_MARK = '游戏结果写入数据库成功'
NOT_RECORDED_MARKS = ('游戏结果不记录', '游戏结果写入数据库失败')
ACHIEVEMENT_MARK = '有用户获得新成就'

_ID = r'[0-9A-Za-z_-]+'
_MENTION = rf'(?:<@!?({_ID})>|<qqbot-at-user\s+id="({_ID})"\s*/?>)'
_SCORE_RE = re.compile(rf'\[(\d+)号：\s*(?:{_MENTION}|[^\]]*?)\s*\]\s*(-?\d+)')
_DB_ROW_RE = re.compile(
    rf'{_MENTION}\s*[：:]\s*\[零和([+-]?\d+)\]\s*\[头名([+-]?\d+)\]\s*\[等级([+-]?\d+(?:\.\d+)?)\]')


@dataclass(slots=True)
class DbRow:
    mention: str
    zero_sum: int
    top: int
    level: float


@dataclass(slots=True)
class Parsed:
    recorded: bool
    scores: list = field(default_factory=list)    # [(号数, @的 openid 或 ''(机器人玩家), 分数)]
    db_rows: list = field(default_factory=list)   # [DbRow],顺序 = user_with_match 插入顺序


@dataclass(slots=True)
class GameOverEvent:
    appid: str          # 收到消息的本插件机器人
    b_gid: str          # 本插件机器人视角的群 openid(回复 / 禁言用)
    a_gid: str          # LGTBot 视角的群 openid(= union_group_openid,未知时为空)
    message_id: str     # 被动回复用
    parsed: Parsed
    roles: dict = field(default_factory=dict)   # 本插件机器人视角 openid → 群角色(来自 mentions)
    ts: float = field(default_factory=time.time)
    attempts: int = 0


def _unescape(text: str) -> str:
    # 防御性处理:markdown 转义过的方括号还原,不影响正常文本
    return text.replace('\\[', '[').replace('\\]', ']')


def is_game_over(text: str) -> bool:
    return GAME_OVER_MARK in (text or '')


def parse(text: str) -> Parsed | None:
    """不是游戏结束消息返回 None。"""
    text = _unescape(text or '')
    start = text.find(GAME_OVER_MARK)
    if start < 0:
        return None
    body = text[start:]
    rec = body.find(RECORDED_MARK)
    head = body if rec < 0 else body[:rec]
    out = Parsed(recorded=rec >= 0)
    for m in _SCORE_RE.finditer(head):
        out.scores.append((int(m.group(1)), m.group(2) or m.group(3) or '', int(m.group(4))))
    if rec >= 0:
        tail = body[rec:]
        ach = tail.find(ACHIEVEMENT_MARK)
        if ach >= 0:
            tail = tail[:ach]
        for m in _DB_ROW_RE.finditer(tail):
            out.db_rows.append(DbRow(m.group(1) or m.group(2), int(m.group(3)), int(m.group(4)), float(m.group(5))))
    return out


def fingerprint_matches(rows: list[DbRow], players) -> bool:
    """消息里「写入数据库成功」段与库里一局的玩家行逐行比对零和 / 头名 / 等级。"""
    if not rows or len(rows) != len(players):
        return False
    for row, p in zip(rows, players):
        if row.zero_sum != p.zero_sum or row.top != p.top or abs(row.level - p.level) > 1e-4:
            return False
    return True
