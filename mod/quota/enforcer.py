"""额度判定、禁言执行与提示消息。

触发点:
  1. 游戏结束同步后(``process_new_matches``):按对局顺序累加本时段局数,找出因这一局打满上限的玩家,
     在全部排位群禁言到下一个刷新时刻,并在这局所在的群合并发一条提示(多人达标也只发一条)。
  2. 入群事件(``on_member_join``):新成员本时段已打满上限 → 在该群禁言并提示;退群再入照样禁言,
     每次都按当下重新计算到期时刻。
  3. 面板手动「检查本时段」与「解除禁言」。

额度只算排位对局里的本周游戏(``quota_filter``;没设本周游戏时所有排位对局都算)。本周游戏按当前配置
即时生效,不进缓存;非本周游戏的对局照常计入排位统计与 API,只是不消耗额度。

禁言用官方 ``POST /v2/groups/{group_openid}/restrict_chat_setting``(op=add,mute_expire_at 为
RFC3339 绝对时刻,单次最长 30 天,只能禁言普通成员,机器人须是群管理员)。框架的这个接口失败时
只返回结果不上报,这里把失败写进框架报错记录,对局群的提示里也如实写出谁没禁上、原因是什么。

其他排位群禁言前先确认玩家在群里(对局所在的群不查 —— 玩家刚在这个群打完这一局):先调群成员接口
(``GET /v2/groups/{g}/members/{m}``,30 QPM,内测能力,多数机器人没有权限);接口无权限或查询失败时
改读主框架数据库的群成员记录(本插件机器人与 LGTBot 机器人两边);记录只能证明在群里,都没有记录就
直接尝试禁言,失败多半是人不在这个群,按「不在群内」记录、不当作错误上报,等他入群时由入群检查补上。
"""

from __future__ import annotations

import time
from collections import Counter

from .. import config, framework, ranking, season
from ..store import cache as cache_mod
from ..store import names as names_mod
from ..store.idmap import IDMAP
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import period as period_mod
from .records import RECORDS, STATUS_TEXT

_DENIED_CODES = frozenset({'11253', '40012010'})     # 应用无接口访问权限
_member_api_off: dict[str, float] = {}               # 本插件机器人 appid → 到这个时刻之前不调成员接口(无权限时到次日 0 点)


# ──────── 公共小工具 ──────────────────────────────────────────────────────

def listener_appid(hint: str = '') -> str:
    """执行禁言 / 发提示用哪个机器人:事件自带的 > 唯一绑定的 > 最近一次收到游戏结束消息的。"""
    if hint:
        return str(hint)
    bound = framework.bound_appids()
    if bound and len(bound) == 1:
        return next(iter(bound))
    return RUNTIME.listener_appid


def display_name(uid: str) -> str:
    name = names_mod.current().players.get(uid, '')
    return name or (uid[:4] + '…' + uid[-4:] if len(uid) > 8 else uid)


def mention(appid: str, uid: str) -> str:
    member = IDMAP.member_of(appid, uid)
    return f'<@{member}>' if member else display_name(uid)


def quota_filter(cfg: dict):
    """判断一局排位是否消耗额度的函数:设了本周游戏时只有本周游戏消耗,没设时排位对局都消耗。"""
    weekly = config.weekly_keys(cfg)
    if not weekly:
        return lambda m: True
    return lambda m: config.game_key(m.game) in weekly


def quota_of(uid: str, cfg: dict | None = None, now_ts: float | None = None) -> dict:
    cfg = cfg or config.get()
    p = period_mod.current(cfg, now_ts)
    c = cache_mod.current()
    keep = quota_filter(cfg)
    count = sum(1 for m in cache_mod.iter_since(c, p.start_ts) if m.ts < p.end_ts and keep(m) and any(x.uid == uid for x in m.players))
    limit = int(cfg['period_limit'])
    return {'count': count, 'limit': limit, 'remaining': max(0, limit - count),
            'capped': count >= limit, 'period': p}


def _err_code(data) -> str:
    if not isinstance(data, dict):
        return ''
    return str(data.get('err_code') or data.get('code') or '')


def _err_text(data) -> str:
    if not isinstance(data, dict):
        return str(data)[:200]
    code = _err_code(data)
    msg = str(data.get('message') or data.get('msg') or '').strip()
    return f'[{code}] {msg}' if code else (msg or '未知错误')


# ──────── 成员检查与禁言 ──────────────────────────────────────────────────

def _denied(data) -> bool:
    return _err_code(data) in _DENIED_CODES or '无接口访问权限' in _err_text(data)


def _deny_member_api(appid: str, data) -> None:
    """成员接口无权限:今天之内不再调用,次日 0 点(服务器本地时间)之后再试。"""
    _member_api_off[appid] = period_mod.day_range()[1]
    framework.log.info(f'[排位禁言] 群成员接口无权限 {_err_text(data)}，今天改读主框架的群成员记录')


def member_api_denied(appid: str = '') -> bool:
    """群成员接口近期返回过无权限(不给 appid 时任一机器人都算),面板概览用。"""
    now = time.time()
    return _member_api_off.get(appid, 0) > now if appid else any(t > now for t in _member_api_off.values())


async def _membership(bot, appid: str, a_gid: str, b_gid: str, uid: str, b_uid: str) -> tuple[bool | None, str, str]:
    """玩家是否在目标群:返回 (True 在群里 / None 判断不了, 群角色, 说明)。

    群成员接口能用就以它为准;无权限或查询失败时读主框架数据库的群成员记录:本插件机器人 data.db 的
    group_members(框架按群消息记录,开了 use_union_id_for_group 时存的是 union,所以两种 id 都比)和
    LGTBot 机器人库里的排位群成员。记录只能证明在群里,没有记录时返回 None,由调用方直接尝试禁言。
    """
    reason = '成员接口无权限'
    if _member_api_off.get(appid, 0) <= time.time():
        try:
            ok, data = await bot.sender.get_json(f'/v2/groups/{b_gid}/members/{b_uid}')
        except Exception as e:
            ok, data = False, {'message': str(e), 'code': -1}
        if ok and isinstance(data, dict):
            if data.get('union_openid'):
                IDMAP.learn_user(appid, b_uid, str(data['union_openid']))
            return True, str(data.get('member_role') or ''), ''
        if _denied(data):
            _deny_member_api(appid, data)
        else:
            reason = f'成员查询失败 {_err_text(data)}'
    try:
        record = await bot.sender.get_group_record(b_gid)
    except Exception:
        record = None
    for user in (record or {}).get('users') or []:
        if isinstance(user, dict) and str(user.get('userid') or '') in (b_uid, uid):
            return True, str(user.get('member_role') or user.get('role') or ''), f'{reason}，按本插件机器人的主框架成员记录判断'
    if uid in names_mod.current().members.get(a_gid, set()):
        return True, '', f'{reason}，按 LGTBot 机器人的主框架成员记录判断'
    return None, '', f'{reason}，主框架记录里也没有，直接尝试禁言'


async def mute_in_group(bot, appid: str, uids: list[str], a_gid: str, *, source: str,
                        check_membership: bool = True, roles: dict | None = None) -> dict[str, dict]:
    """在一个排位群里禁言若干玩家(uid 为 LGTBot 视角);返回 {uid: {status, msg, until}}。"""
    cfg = config.get()
    results: dict[str, dict] = {}
    b_gid = IDMAP.group_of(appid, a_gid)

    def _done(uid, status, msg='', until='', tried=False):
        results[uid] = {'status': status, 'msg': msg, 'until': until}
        RECORDS.set_group(uid, a_gid, status=status, b_gid=b_gid, until=until, msg=msg,
                          source=source, name=display_name(uid))
        if status in ('not_member', 'unmapped_user', 'unmapped_group'):
            framework.log.warning(f'[排位禁言] {display_name(uid)} 在群 {a_gid} {STATUS_TEXT[status]}' + (f'：{msg}' if msg else '') + ('' if tried else '，未调用禁言'))

    for uid in uids:
        if not cfg['mute_enabled']:
            _done(uid, 'disabled')
            continue
        if not b_gid:
            _done(uid, 'unmapped_group', '该群还没出现过带 union_group_openid 的消息，可在面板概览点「补全群映射」')
            continue
        b_uid = IDMAP.member_of(appid, uid)
        if not b_uid:
            _done(uid, 'unmapped_user', '本插件机器人还没见过此玩家的 union_openid')
            continue
        role = (roles or {}).get(b_uid, '')
        note = ''
        present = True
        if check_membership:
            present, role_, note = await _membership(bot, appid, a_gid, b_gid, uid, b_uid)
            role = role_ or role
        if role in ('owner', 'admin'):
            _done(uid, 'admin')
            continue
        # 到期时刻在调用前一刻按当下重算,严格卡在下一个刷新时刻
        until = period_mod.rfc3339(period_mod.current(cfg).end)
        try:
            ok, data = await bot.sender.set_group_member_mute(
                b_gid, [{'op': 'add', 'member_openid': b_uid, 'mute_expire_at': until}])
        except Exception as e:
            ok, data = False, {'message': str(e), 'code': -1}
        if ok:
            STATS.incr('mutes')
            _done(uid, 'muted', note, until)
        elif present is None:
            # 判断不了是否在群时直接试的禁言:失败多半是不在这个群,按不在群内记录,不当作错误上报
            _done(uid, 'not_member', f'{note}，禁言接口返回 {_err_text(data)}', tried=True)
        else:
            STATS.incr('mute_failures')
            msg = _err_text(data)
            _done(uid, 'failed', msg, until)
            framework.report(f'排位禁言失败：{display_name(uid)} 群 {b_gid} {msg}', appid=appid,
                             context={'group_openid': b_gid, 'member_openid': b_uid, 'until': until, 'response': data})
    return results


async def mute_everywhere(bot, appid: str, uids: list[str], *, source: str, origin_group: str = '',
                          roles: dict | None = None) -> dict[str, dict[str, dict]]:
    """在全部排位群禁言;返回 {uid: {a_gid: 结果}}。对局所在群不做成员检查。"""
    out: dict[str, dict[str, dict]] = {uid: {} for uid in uids}
    for a_gid in ranking.resolved():
        res = await mute_in_group(bot, appid, uids, a_gid, source=source,
                                  check_membership=(a_gid != origin_group),
                                  roles=roles if a_gid == origin_group else None)
        for uid, r in res.items():
            out[uid][a_gid] = r
    return out


# ──────── 提示消息 ────────────────────────────────────────────────────────

def _gameover_notice(appid: str, uids: list[str], results: dict[str, dict], cfg: dict) -> str:
    limit = int(cfg['period_limit'])
    until = period_mod.fmt_clock(period_mod.current(cfg).end)
    lines = ['⏳ **排位额度已用完**', '']
    if not cfg['mute_enabled']:
        lines.append(f'{" ".join(mention(appid, u) for u in uids)} 本时段排位已达 {limit} 局上限，请在 {until} 刷新后再参加排位。')
        return '\n'.join(lines)
    muted = [u for u in uids if results.get(u, {}).get('status') == 'muted']
    if muted:
        lines.append(f'{" ".join(mention(appid, u) for u in muted)} 本时段排位已达 {limit} 局上限，自动禁言至 {until}（下次刷新）。')
    for u in uids:
        r = results.get(u, {})
        if r.get('status') == 'muted':
            continue
        reason = STATUS_TEXT.get(r.get('status', ''), '未禁言')
        if r.get('status') == 'failed' and r.get('msg'):
            reason += '：' + r['msg']
        lines.append(f'{mention(appid, u)} 本时段排位已达 {limit} 局上限（{reason}），请在 {until} 刷新后再参加排位。')
    return '\n'.join(lines)


def join_notice(appid: str, uid: str, result: dict, q: dict, cfg: dict) -> str:
    until = period_mod.fmt_clock(q['period'].end)
    head = f'⏳ {mention(appid, uid)} 本时段排位额度已用完（{q["count"]}/{q["limit"]} 局）'
    if result.get('status') == 'muted':
        return f'{head}，已禁言至 {until}（下次刷新）。'
    reason = STATUS_TEXT.get(result.get('status', ''), '未禁言')
    if result.get('status') == 'failed' and result.get('msg'):
        reason += '：' + result['msg']
    return f'{head}（{reason}），请在 {until} 刷新后再参加排位。'


async def _send_group(bot, b_gid: str, content: str, *, msg_id: str = '') -> None:
    try:
        await bot.sender.send_to_group(b_gid, content, msg_id=msg_id or None)
    except Exception as e:
        framework.log.warning(f'发送额度提示失败 ({b_gid}): {e}')


# ──────── 触发点 1:游戏结束 ───────────────────────────────────────────────

async def process_new_matches(new_matches: list, targets: dict, appid: str, *, source: str = 'gameover') -> dict:
    """对本次同步新增的排位对局做额度检查(只看消耗额度的)。``targets``: {match_id: 游戏结束消息(用于回复)}。"""
    cfg = config.get()
    p = period_mod.current(cfg)
    RECORDS.ensure_period(p.key)
    keep = quota_filter(cfg)
    in_period = sorted((m for m in new_matches if p.start_ts <= m.ts < p.end_ts and keep(m)), key=lambda m: m.id)
    summary = {'checked': len(in_period), 'capped': 0}
    if not in_period:
        return summary
    limit = int(cfg['period_limit'])
    totals = cache_mod.counts_between(cache_mod.current(), p.start_ts, p.end_ts, keep)
    added = Counter(x.uid for m in in_period for x in m.players)
    running = {uid: totals.get(uid, 0) - n for uid, n in added.items()}
    newly: dict[int, list[str]] = {}
    again: dict[int, list[str]] = {}
    for m in in_period:
        for x in m.players:
            running[x.uid] += 1
            if running[x.uid] < limit:
                continue
            if RECORDS.is_capped(x.uid):
                # 已达上限却又打了一局:多半是禁言时他还不在这个群,补禁这一个群;
                # 群主 / 管理员禁不了,管理员在面板上手动解除过的也不再补
                if RECORDS.group_status(x.uid, m.group) not in ('muted', 'admin', 'unmuted'):
                    again.setdefault(m.id, []).append(x.uid)
                continue
            RECORDS.mark_capped(x.uid, running[x.uid], m.id, source)
            newly.setdefault(m.id, []).append(x.uid)
    summary['capped'] = sum(len(v) for v in newly.values())
    if not newly and not again:
        return summary
    appid = listener_appid(appid)
    bot = framework.get_bot(appid)
    if bot is None:
        framework.log.warning(f'[排位禁言] 找不到本插件机器人（appid={appid or "未知"}），本次达上限玩家未禁言')
        return summary
    by_id = {m.id: m for m in in_period}
    for mid, uids in again.items():
        await mute_in_group(bot, appid, uids, by_id[mid].group, source=source, check_membership=False)
    for mid, uids in newly.items():
        m = by_id[mid]
        target = targets.get(mid)
        roles = getattr(target, 'roles', None) if target is not None else None
        results = await mute_everywhere(bot, appid, uids, source=source, origin_group=m.group, roles=roles)
        names = '、'.join(display_name(u) for u in uids)
        framework.log.info(f'[排位禁言] 对局 #{mid} 后达到上限：{names}')
        if cfg['notice_enabled'] and target is not None:
            origin = {u: results[u].get(m.group, {}) for u in uids}
            await _send_group(bot, target.b_gid, _gameover_notice(appid, uids, origin, cfg), msg_id=target.message_id)
    return summary


# ──────── 触发点 2:入群 ───────────────────────────────────────────────────

async def on_member_join(event) -> None:
    appid = str(event.appid or '')
    b_gid = str(event.group_id or '')
    b_uid = str(getattr(event, 'raw_user_id', '') or event.user_id or '')
    if not appid or not b_gid or not b_uid:
        return
    d = event.get('d') if hasattr(event, 'get') else None
    d = d if isinstance(d, dict) else {}
    union_group = str(getattr(event, 'union_group_openid', '') or d.get('union_group_openid') or '')
    if union_group:
        IDMAP.learn_group(appid, b_gid, union_group)
    a_gid = union_group or IDMAP.union_of_group(appid, b_gid)
    cfg = config.get()
    if not season.is_open(cfg) or not ranking.contains(a_gid, b_gid, cfg):
        return
    a_gid = a_gid or b_gid
    union = str(d.get('union_openid') or '') or IDMAP.union_of_member(appid, b_uid)
    bot = framework.get_bot(appid)
    if not union and bot is not None and not member_api_denied(appid):
        try:
            ok, data = await bot.sender.get_json(f'/v2/groups/{b_gid}/members/{b_uid}')
        except Exception:
            ok, data = False, {}
        if ok and isinstance(data, dict):
            union = str(data.get('union_openid') or '')
        elif _denied(data):
            _deny_member_api(appid, data)
    if not union:
        framework.log.warning(f'[入群检查] 群 {b_gid} 新成员 {b_uid} 没有 union_openid，无法核对排位额度')
        return
    IDMAP.learn_user(appid, b_uid, union)
    q = quota_of(union, cfg)
    if not q['capped'] or bot is None:
        return
    RECORDS.ensure_period(q['period'].key)
    RECORDS.mark_capped(union, q['count'], None, 'join')
    res = await mute_in_group(bot, appid, [union], a_gid, source='join', check_membership=False)
    STATS.incr('join_checks_capped')
    framework.log.info(f'[入群检查] {display_name(union)} 本时段已打满 {q["count"]} 局，入群即禁言')
    if cfg['notice_enabled']:
        content = join_notice(appid, union, res.get(union, {}), q, cfg)
        try:
            await event.reply(content)
        except Exception as e:
            framework.log.warning(f'发送入群额度提示失败: {e}')


# ──────── 触发点 3:面板手动 ───────────────────────────────────────────────

async def enforce_period(appid: str = '') -> dict:
    """把本时段已打满上限、但还没在某个排位群禁言上的玩家逐一补禁(全部群都做成员检查)。

    管理员在面板上手动解除过的(unmuted)不再补禁,尊重人工处理。
    """
    cfg = config.get()
    if not season.is_open(cfg):
        return {'ok': False, 'msg': '排位赛已关闭，不做禁言'}
    p = period_mod.current(cfg)
    RECORDS.ensure_period(p.key)
    appid = listener_appid(appid)
    bot = framework.get_bot(appid)
    if bot is None:
        return {'ok': False, 'msg': '找不到本插件机器人，无法禁言'}
    limit = int(cfg['period_limit'])
    counts = cache_mod.counts_between(cache_mod.current(), p.start_ts, p.end_ts, quota_filter(cfg))
    capped = [u for u, n in counts.items() if n >= limit]
    done = 0
    for uid in capped:
        RECORDS.mark_capped(uid, counts[uid], None, 'manual')
        for a_gid in ranking.resolved(cfg):
            if RECORDS.group_status(uid, a_gid) in ('muted', 'admin', 'unmuted'):
                continue
            await mute_in_group(bot, appid, [uid], a_gid, source='manual')
            done += 1
    return {'ok': True, 'msg': f'本时段达上限 {len(capped)} 人，补做禁言 {done} 次'}


async def unmute(uid: str, appid: str = '') -> dict:
    appid = listener_appid(appid)
    bot = framework.get_bot(appid)
    if bot is None:
        return {'ok': False, 'msg': '找不到本插件机器人'}
    entry = RECORDS.capped.get(uid) or {}
    done, failed = 0, []
    for a_gid, g in list((entry.get('groups') or {}).items()):
        if g.get('status') != 'muted':
            continue
        b_gid = g.get('b_gid') or IDMAP.group_of(appid, a_gid)
        b_uid = IDMAP.member_of(appid, uid)
        if not b_gid or not b_uid:
            continue
        ok, data = await bot.sender.set_group_member_mute(
            b_gid, [{'op': 'del', 'member_openid': b_uid, 'mute_expire_at': ''}])
        if ok:
            done += 1
            RECORDS.set_group(uid, a_gid, status='unmuted', b_gid=b_gid, source='manual', name=display_name(uid))
        else:
            failed.append(_err_text(data))
            framework.report(f'解除禁言失败：{display_name(uid)} 群 {b_gid} {_err_text(data)}', appid=appid)
    if failed:
        return {'ok': False, 'msg': f'解除 {done} 个群，失败 {len(failed)} 个：{failed[0]}'}
    return {'ok': True, 'msg': f'已在 {done} 个群解除禁言'}
