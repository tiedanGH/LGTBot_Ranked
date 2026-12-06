"""额度用完的玩家:加入排位游戏时警告,开局时中断,同一时段再次开局时禁言。

钩子识别出 LGTBot 的房间消息后交给同步任务在后台执行(见 listener/hook.py),只在排位赛进行中处理:
  · 加入(``on_join``):「玩家 @X 加入了游戏」,房间会消耗额度而 X 本时段额度已用完 → @X 警告禁止加入、提醒发
    「/退出」。这时不中断,房间里可能还有额度没用完的玩家。
  · 开局(``on_start``):开局消息 @ 全部玩家,其中有额度用完的 → 用 LGTBot 消息 API 发「%中断」,再警告这些玩家。
    每人记一次「额度用完后开局」,同一时段第 ``SENTENCE_AT`` 次起在全部排位群禁言到下一个刷新时刻
    (``mute_enabled``);没配 token 或中断失败时照样记次数、照样禁言,提示里写明没能中断。
    开局消息不带游戏名称,按该群最近一次的房间信息判断(``lobby.room_of``),没见过房间信息的局(如插件刚重启)
    不处理;房间是不许开的游戏(之前没中断掉)就再中断一次。

@ 里是本插件机器人视角的 openid,经 id 映射换成 LGTBot 视角;QQ 没换成接收方 id 时 @ 本身就是 LGTBot 视角的 id。
"""

from __future__ import annotations

from .. import config, framework, lgtapi, season
from ..listener import lobby
from ..store import cache as cache_mod
from ..store.idmap import IDMAP
from ..store.stats import STATS
from . import enforcer
from . import period as period_mod
from .records import RECORDS, SENTENCE_AT


def _uid_of(appid: str, member: str) -> str:
    """消息里 @ 的 openid → LGTBot 视角的 uid;认不出返回空。"""
    union = IDMAP.union_of_member(appid, member)
    if union:
        return union
    return member if member in cache_mod.current().players else ''


# ──────── 加入 ────────────────────────────────────────────────────────────

def join_warning(appid: str, uid: str, q: dict, cfg: dict) -> str:
    until = period_mod.fmt_clock(q['period'].end)
    text = f'⚠️ {enforcer.mention(appid, uid)} 本时段排位额度已用完（{q["count"]}/{q["limit"]} 局），禁止加入排位游戏，请发送「/退出」退出房间'
    if lgtapi.configured(cfg):
        text += '，否则开局时对局会被强制中断'
    if cfg['mute_enabled'] and RECORDS.interrupts(uid) >= SENTENCE_AT - 1:
        text += f'；本时段再次在额度用完后开局，将在全部排位群禁言至 {until}'
    return text + '。'


async def on_join(appid: str, a_gid: str, b_gid: str, msg_id: str, member: str) -> None:
    cfg = config.get()
    if not season.in_progress(cfg):
        return
    uid = _uid_of(appid, member)
    if not uid:
        return
    q = enforcer.quota_of(uid, cfg)
    bot = framework.get_bot(appid)
    if not q['capped'] or bot is None:
        return
    RECORDS.ensure_period(q['period'].key)
    STATS.incr('join_warnings')
    framework.log.info(f'[开局检查] {enforcer.display_name(uid)} 额度已用完，加入群 {a_gid or b_gid} 的排位游戏，已警告')
    await enforcer.send_group(bot, b_gid, join_warning(appid, uid, q, cfg), msg_id=msg_id)


# ──────── 开局 ────────────────────────────────────────────────────────────

def start_notice(appid: str, uids: list[str], second: list[str], results: dict, gid: str, ok: bool, err: str, cfg: dict) -> str:
    until = period_mod.fmt_clock(period_mod.current(cfg).end)
    lines = ['⛔ **对局已强制中断**' if ok else '⛔ **本局有玩家排位额度已用完**', '']
    if lgtapi.configured(cfg) and not ok:
        lines.append(f'自动中断失败（{err}），请管理员处理。')
    if not cfg['mute_enabled']:
        lines.append(f'{enforcer.mentions(appid, uids)} 本时段排位额度已用完，不能参加排位游戏，请在 {until} 刷新后再参加排位。')
        return '\n'.join(lines)
    first = [u for u in uids if u not in second]
    if first:
        lines.append(f'{enforcer.mentions(appid, first)} 本时段排位额度已用完，不能参加排位游戏；{until} 刷新前再次开局，将在全部排位群禁言至 {until}。')
    muted = [u for u in second if any(r.get('status') == 'muted' for r in results.get(u, {}).values())]
    if muted:
        lines.append(f'{enforcer.mentions(appid, muted)} 本时段再次在额度用完后开局，已在全部排位群禁言至 {until}（下次刷新）。')
    for u in second:
        if u in muted:
            continue
        res = results.get(u, {})
        r = res.get(gid) or next(iter(res.values()), {})
        lines.append(f'{enforcer.mention(appid, u)} 本时段再次在额度用完后开局（{enforcer.mute_reason(r)}），请在 {until} 刷新后再参加排位。')
    return '\n'.join(lines)


async def on_start(appid: str, a_gid: str, b_gid: str, msg_id: str, members: list[str], roles: dict | None = None) -> None:
    cfg = config.get()
    if not season.in_progress(cfg):
        return
    gid = a_gid or b_gid
    room = lobby.room_of(gid)
    if room is None:
        framework.log.info(f'[开局检查] 群 {gid} 开局前没见过房间信息，跳过')
        return
    kind, warn = lobby.check(room, cfg)
    if kind in lobby.BLOCKED:
        if lobby.can_interrupt(cfg):
            await lobby.enforce(appid, a_gid, b_gid, msg_id, room, kind, warn)
        return
    if kind:
        return
    capped: dict[str, dict] = {}
    for member in members:
        uid = _uid_of(appid, member)
        if uid and uid not in capped:
            q = enforcer.quota_of(uid, cfg)
            if q['capped']:
                capped[uid] = q
    if not capped:
        return
    ok, err = False, ''
    if lgtapi.configured(cfg):
        ok, err = await lgtapi.interrupt(a_gid, cfg)
        STATS.incr('start_interrupts' if ok else 'interrupt_failures')
    RECORDS.ensure_period(period_mod.current(cfg).key)
    note = '' if ok else (err or '未配置 LGTBot 消息 API token')
    second = []
    for uid, q in capped.items():
        RECORDS.mark_capped(uid, q['count'], None, 'start')
        n = RECORDS.add_interrupt(uid, gid, ok=ok, game=room.game)
        RECORDS.note(uid, gid, status='interrupted' if ok else 'interrupt_failed', b_gid=b_gid, msg=f'本时段第 {n} 次' + (f'；{note}' if note else ''), source='start', name=enforcer.display_name(uid))
        if n >= SENTENCE_AT:
            second.append(uid)
    framework.log.info(f'[开局检查] 群 {gid}「{room.game}」开局时有额度已用完的玩家：{"、".join(enforcer.display_name(u) for u in capped)}，' + ('已中断' if ok else f'未能中断（{note}）'))
    bot = framework.get_bot(appid)
    if bot is None:
        return
    results = {}
    if second and cfg['mute_enabled']:
        results = await enforcer.mute_everywhere(bot, appid, second, source='start', origin_group=gid, roles=roles)
    await enforcer.send_group(bot, b_gid, start_notice(appid, list(capped), second, results, gid, ok, err, cfg), msg_id=msg_id)
