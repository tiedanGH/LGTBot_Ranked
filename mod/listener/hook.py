"""挂在框架 ``before_event`` 上的观察钩子:学习 id 映射、识别 LGTBot 的游戏结束消息与房间消息(房间管控、开局检查)。

为什么不用普通 @handler:主框架的「屏蔽其他机器人」(``non_at_message.ignore_bot_sender``,默认开启)
在插件分发之前就把 ``author.bot=true`` 的消息丢掉了(core/bot/event.py ``_on_event``),handler 永远收不到
LGTBot 发的消息。``before_event`` 钩子在这道过滤之前执行,不受该开关影响;本钩子只读事件、原样返回,
不改变框架后续的任何处理。注意本插件机器人必须在排位群开启「接收全部消息」,否则 QQ 根本不会把
LGTBot 的消息推给它。

钩子对所有机器人的事件都会触发,这里按插件机器人绑定只看本插件机器人的事件;每条事件只做几次字典操作,
需要等待的活(复制数据库、中断房间、禁言、发提示)交给同步任务在后台跑。
"""

from __future__ import annotations

import time

from .. import config, framework, ranking, season
from ..store.idmap import IDMAP
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import gameover, lobby

OWNER = 'LGTBot排位赛'
_PRIORITY = 5          # 越小越先执行;只观察不拦截,排在最前面,不怕别的钩子先把事件吞掉
_MSG_TYPES = frozenset({'GROUP_MESSAGE_CREATE', 'GROUP_AT_MESSAGE_CREATE'})
_LEARN_TYPES = _MSG_TYPES | {'C2C_MESSAGE_CREATE', 'GROUP_MEMBER_ADD', 'GROUP_MEMBER_REMOVE'}

_registered = None


def _collect_text(d: dict) -> str:
    """content 加上 msg_elements 里的正文(防御性兜底,正常情况下 content 就是完整原文)。"""
    parts = [str(d.get('content') or '')]

    def walk(items, depth=0):
        if depth > 4 or not isinstance(items, list):
            return
        for item in items:
            if isinstance(item, dict):
                if item.get('content'):
                    parts.append(str(item['content']))
                walk(item.get('msg_elements'), depth + 1)

    walk(d.get('msg_elements'))
    return '\n'.join(p for p in parts if p)


def observe(event) -> None:
    et = event.event_type
    if et not in _LEARN_TYPES:
        return
    appid = str(event.appid or '')
    if not appid or not framework.is_listener_bot(appid):
        return
    raw = event.raw
    d = raw.get('d') if isinstance(raw, dict) else None
    if not isinstance(d, dict):
        return

    b_gid = str(d.get('group_openid') or d.get('group_id') or '')
    # 新版框架直接解析成 event.union_group_openid;旧版框架没有这个字段,退回读原始事件
    union_group = str(getattr(event, 'union_group_openid', '') or d.get('union_group_openid') or '')
    if b_gid:
        if union_group:
            IDMAP.learn_group(appid, b_gid, union_group)
            RUNTIME.last_union_seen = time.time()
        IDMAP.note_group(appid, b_gid, union_group)

    author = d.get('author') if isinstance(d.get('author'), dict) else {}
    author_id = str(author.get('member_openid') or author.get('id') or author.get('user_openid') or '')
    is_bot = bool(author.get('bot'))
    if author_id and not is_bot and author.get('union_openid'):
        IDMAP.learn_user(appid, author_id, str(author['union_openid']))
    if et in ('GROUP_MEMBER_ADD', 'GROUP_MEMBER_REMOVE') and d.get('member_openid') and d.get('union_openid'):
        IDMAP.learn_user(appid, str(d['member_openid']), str(d['union_openid']))

    roles = {}
    for m in d.get('mentions') or []:
        if not isinstance(m, dict) or m.get('bot'):
            continue
        mid = str(m.get('member_openid') or m.get('id') or '')
        if mid and m.get('union_openid'):
            IDMAP.learn_user(appid, mid, str(m['union_openid']))
        if mid and m.get('member_role'):
            roles[mid] = str(m['member_role'])

    if et not in _MSG_TYPES or not is_bot or not author_id:
        return
    IDMAP.note_bot(appid, author_id, str(author.get('username') or ''), b_gid)
    cfg = config.get()
    if author_id != cfg['listen_bot_openid']:
        return
    if not season.is_open(cfg):     # 排位赛已关闭:不同步、不提醒(上面的 id 映射照常学)
        return
    a_gid = union_group or IDMAP.union_of_group(appid, b_gid)
    if not ranking.contains(a_gid, b_gid, cfg):
        return
    text = _collect_text(d)
    msg_id = str(d.get('id') or event.message_id or '')
    from .. import sync
    if not gameover.is_game_over(text):
        _room_message(appid, a_gid, b_gid, msg_id, text, cfg, roles)
        return
    lobby.forget(a_gid or b_gid)
    parsed = gameover.parse(text)
    STATS.incr('gameovers')
    RUNTIME.touch(listener_appid=appid, last_gameover={
        'ts': time.time(), 'b_gid': b_gid, 'a_gid': a_gid, 'recorded': parsed.recorded,
        'players': len(parsed.db_rows) or len(parsed.scores)})
    if not parsed.recorded:
        framework.log.info(f'[监听] 群 {a_gid or b_gid} 一局游戏结束但未写入数据库，忽略')
        return
    STATS.incr('gameovers_recorded')
    framework.log.info(f'[监听] 群 {a_gid or b_gid} 一局排位结束（{len(parsed.db_rows)} 人），准备同步')
    sync.SYNC.request('gameover', gameover.GameOverEvent(appid=appid, b_gid=b_gid, a_gid=a_gid, message_id=msg_id, parsed=parsed, roles=roles))


def _room_message(appid: str, a_gid: str, b_gid: str, msg_id: str, text: str, cfg: dict, roles: dict) -> None:
    """LGTBot 的房间消息:解散 / 中断、开局、建房 / 加入 / 改设置(带房间信息);要处理的交给同步任务在后台跑。"""
    from .. import sync
    from ..quota import guard
    gid = a_gid or b_gid
    if lobby.is_closed(text):
        lobby.forget(gid)
        return
    members = lobby.parse_start(text)
    if members is not None:
        sync.SYNC.spawn(guard.on_start(appid, a_gid, b_gid, msg_id, members, roles))
        return
    room = lobby.parse(text)
    if room is None:
        return
    lobby.remember(gid, room)
    kind, warn = lobby.check(room, cfg)
    if lobby.should_warn(gid, room, kind):
        sync.SYNC.spawn(lobby.enforce(appid, a_gid, b_gid, msg_id, room, kind, warn))
    elif not kind and room.joined:
        sync.SYNC.spawn(guard.on_join(appid, a_gid, b_gid, msg_id, room.joined))


async def _on_before_event(event):
    try:
        observe(event)
    except Exception as e:      # 观察钩子绝不能影响框架处理事件
        framework.log.warning(f'[监听] 处理事件出错（已忽略，不影响框架）: {e}')
    return event


def register() -> bool:
    global _registered
    manager = framework.hook_manager()
    if manager is None:
        framework.log.error('取不到框架 HookManager，无法监听 LGTBot 消息')
        RUNTIME.hook_registered = False
        return False
    # 热重载后旧模块的回调可能还挂着,按 owner 先摘干净再挂新的
    manager.unregister_owner(OWNER)
    manager.register('before_event', _on_before_event, owner=OWNER, priority=_PRIORITY)
    _registered = manager
    RUNTIME.hook_registered = True
    return True


def unregister() -> None:
    global _registered
    manager = _registered or framework.hook_manager()
    if manager is not None:
        manager.unregister_owner(OWNER)
    _registered = None
    RUNTIME.hook_registered = False
