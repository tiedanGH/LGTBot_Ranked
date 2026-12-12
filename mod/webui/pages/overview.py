"""「概览」标签:运行检查清单、排位群映射、最近同步与游戏结束消息。"""

from __future__ import annotations

import os
import time

from ... import config, framework, lgtapi, paths, ranking, season, sync
from ...quota import enforcer
from ...quota import period as period_mod
from ...quota import weekly as weekly_mod
from ...store import cache as cache_mod
from ...store import names as names_mod
from ...store.idmap import IDMAP
from ...store.runtime import RUNTIME
from .common import group_name, iso


def _check(level: str, title: str, detail: str) -> dict:
    return {'level': level, 'title': title, 'detail': detail}


def _lgtapi_check(cfg: dict) -> dict:
    if not lgtapi.configured(cfg):
        return _check('warn', 'LGTBot 消息 API', '未配置 token：排位群开了不许开的游戏只提醒不中断，额度用完的玩家开局也中断不了')
    last = RUNTIME.lgtapi_last or {}
    head = f'{lgtapi.base_url(cfg)}{lgtapi.PATH}'
    if last.get('ts') and not last.get('ok'):
        return _check('warn', 'LGTBot 消息 API', f'{head}；最近一次调用失败（{iso(last["ts"])}）：{last.get("msg", "")}')
    tail = f'最近一次调用成功（{iso(last["ts"])}）' if last.get('ts') else '还没有调用过'
    return _check('ok', 'LGTBot 消息 API', f'{head}；{tail}；token 绑定的用户须是 LGTBot 超级管理员')


def _at_all_check(cfg: dict) -> dict:
    head = f'每天 {period_mod.last_point(cfg).strftime("%H:%M")} 在全部排位群 @全体成员'
    last = RUNTIME.at_all or {}
    results = last.get('results') or {}
    if not last.get('ts'):
        return _check('ok', '刷新提醒 @全体', f'{head}；还没有发送过（需要本插件机器人是群管理员，并且群里开了主动消息）')
    fails = {g: r for g, r in results.items() if not r.get('ok')}
    if fails:
        detail = '；'.join(f'{group_name(g) or g}：{r.get("msg", "")}' for g, r in fails.items())
        return _check('warn', '刷新提醒 @全体', f'{head}；{iso(last["ts"])} 有 {len(fails)} 个群没发出：{detail}')
    return _check('ok', '刷新提醒 @全体', f'{head}；{iso(last["ts"])} 已发送到 {len(results)} 个群')


def _weekly_check(cfg: dict) -> dict:
    title = '本周游戏自动切换'
    if weekly_mod.start_date(cfg) is None:
        return _check('warn', title, '未设置排位赛开始时间，不会自动切换本周游戏')
    upcoming = '、'.join(cfg['next_weekly_games']) or '未录入（到时本周游戏清空，可开全部比赛游戏）'
    admins = f'赛事管理员 {len(cfg["event_admins"])} 人' if cfg['event_admins'] else '未配置赛事管理员（只能在配置页填写下周游戏）'
    head = f'{weekly_mod.when(cfg)}；下周游戏：{upcoming}；{admins}'
    last = RUNTIME.week_switch or {}
    if not last.get('ts'):
        return _check('ok', title, head)
    results = last.get('results') or {}
    fails = {g: r for g, r in results.items() if not r.get('ok')}
    if fails:
        detail = '；'.join(f'{group_name(g) or g}：{r.get("msg", "")}' for g, r in fails.items())
        return _check('warn', title, f'{head}；{iso(last["ts"])} 切换公告有 {len(fails)} 个群没发出：{detail}')
    return _check('ok', title, f'{head}；{iso(last["ts"])} 切换公告已发送到 {len(results)} 个群')


def data() -> dict:
    cfg = config.get()
    c = cache_mod.current()
    n = names_mod.current()
    checks = []
    if not season.is_open(cfg):
        checks.append(_check('warn', '排位赛', f'已关闭（{iso(RUNTIME.closed_since)} 起）：之后结束的对局不再记录，不中断、不禁言、不发提醒，/排位 回复排位赛已结束'))

    checks.append(_check('ok' if RUNTIME.hook_registered else 'err', '消息监听',
                         '已挂到框架 before_event 钩子，在「屏蔽其他机器人」过滤之前读取消息'
                         if RUNTIME.hook_registered else '钩子未注册，收不到 LGTBot 的消息'))

    bound = framework.bound_appids()
    bot_names = {b['appid']: b['name'] for b in framework.bots()}
    if bound:
        checks.append(_check('ok', '插件绑定机器人', '、'.join(f'{bot_names.get(a, a)}（{a}）' for a in sorted(bound))))
    else:
        checks.append(_check('warn', '插件绑定机器人',
                             '未绑定，对全部机器人生效；建议在框架「插件管理」里只绑定本插件使用的机器人'))

    listener = enforcer.listener_appid()
    if listener:
        ignore = framework.bot_setting(listener, 'non_at_message.ignore_bot_sender', True)
        checks.append(_check('ok', '屏蔽其他机器人',
                             f'机器人 {listener} 的「屏蔽其他机器人」{"已开启" if ignore else "已关闭"}；'
                             '本插件经 before_event 钩子监听，两种设置下都能收到 LGTBot 的消息'))
    if enforcer.member_api_denied():
        checks.append(_check('warn', '群成员接口', '无权限（内测未开放）：跨群禁言改读主框架的群成员记录判断，记录里没有的直接尝试禁言'))

    target = cfg['listen_bot_openid']
    checks.append(_check('ok' if target else 'err', '监听对象',
                         f'LGTBot openid：{target}' if target else '未配置要监听的 LGTBot openid（配置页可从最近看到的机器人里选）'))

    if RUNTIME.last_union_seen:
        checks.append(_check('ok', 'union 映射', f'最近一次收到带 union_group_openid 的消息：{iso(RUNTIME.last_union_seen)}'))
    else:
        checks.append(_check('warn', 'union 映射', '还没收到过带 union_group_openid 的消息；需要本插件机器人开通 union_openid 权限，'
                                                  '并在排位群开启接收全部消息'))

    groups = ranking.resolved(cfg)
    checks.append(_check('ok' if groups else 'err', '排位群', f'已配置 {len(groups)} 个' if groups else '未配置排位群'))

    games = cfg['ranking_games']
    checks.append(_check('ok' if games else 'err', '比赛游戏', f'{len(games)} 个：{"、".join(games)}' if games else '未设置比赛游戏，排位群的对局全部不计入排位赛，也不消耗额度；排位群开的房间只提醒、不中断'))
    weekly = cfg['weekly_games']
    stray = [g for g in weekly if config.game_key(g) not in config.game_keys(cfg)]
    if not weekly:
        checks.append(_check('ok', '本周游戏', '未设置，所有比赛游戏都消耗额度'))
    elif stray:
        checks.append(_check('warn', '本周游戏', f'{len(weekly)} 个：{"、".join(weekly)}；其中 {"、".join(stray)} 不在比赛游戏清单里，不会计入排位赛'))
    else:
        checks.append(_check('ok', '本周游戏', f'{len(weekly)} 个：{"、".join(weekly)}；其他比赛游戏不消耗额度，API 照常返回'))
    start = cfg['ranked_start']
    checks.append(_check('ok', '排位赛开始时间', f'{start} 起，之前结束的对局不计入' if start else '未设置，统计排位群全部对局'))
    checks.append(_weekly_check(cfg))
    checks.append(_lgtapi_check(cfg))
    if cfg['at_all_enabled']:
        checks.append(_at_all_check(cfg))

    db_path = paths.resolve(cfg['lgtbot_db_path'])
    if os.path.isfile(db_path):
        st = os.stat(db_path)
        checks.append(_check('ok', 'lgtbot.db', f'{db_path}（{st.st_size / 1024:.0f} KB，修改于 {iso(st.st_mtime)}）'))
    else:
        checks.append(_check('err', 'lgtbot.db', f'文件不存在：{db_path}'))

    if not cfg['lgtbot_appid']:
        checks.append(_check('err', '主框架用户库', '未配置 LGTBot 机器人 appid，昵称与群名无法读取'))
    elif n.error:
        checks.append(_check('warn', '主框架用户库', n.error))
    elif n.refreshed_at:
        src = '框架只读连接' if n.source == 'log_service' else '直接读取文件'
        checks.append(_check('ok', '主框架用户库', f'{src}；昵称 {len(n.players)} 个、群名 {len(n.groups)} 个，'
                                                   f'刷新于 {iso(n.refreshed_at)}'))

    api = RUNTIME.api or {}
    if api.get('running'):
        checks.append(_check('ok', '查询 API', f'运行中：http://{api.get("host")}:{api.get("port")}/'))
    elif api.get('disabled'):
        checks.append(_check('warn', '查询 API', '已在配置中关闭'))
    else:
        checks.append(_check('err', '查询 API', api.get('error') or '未运行'))

    for w in config.warnings():
        checks.append(_check('warn', '配置项', w))

    group_rows = []
    for gid in groups:
        mapped = {a: IDMAP.group_of(a, gid) for a in IDMAP.appids() if IDMAP.group_of(a, gid)}
        group_rows.append({'a_gid': gid, 'name': n.groups.get(gid, ''), 'mapped': mapped,
                           'matches': c.group_counts.get(gid, 0)})

    p = period_mod.current(cfg)
    last_sync = dict(RUNTIME.last_sync or {})
    if last_sync.get('ts'):
        last_sync['time'] = iso(last_sync['ts'])
    last_go = dict(RUNTIME.last_gameover or {})
    if last_go.get('ts'):
        last_go['time'] = iso(last_go['ts'])
        last_go['group_name'] = n.groups.get(last_go.get('a_gid', ''), '')
    snap = dict(RUNTIME.snapshot or {})
    if snap.get('copied_at'):
        snap['time'] = iso(snap['copied_at'])
    return {
        'checks': checks,
        'groups': group_rows,
        'cache': {'ranked': len(c.ranked), 'matches': len(c.matches), 'players': len(c.players), 'max_id': c.max_id,
                  'total_rows': c.total_rows, 'built_at': iso(c.built_at)},
        'period': {'start': iso(p.start_ts), 'end': iso(p.end_ts),
                   'until': period_mod.fmt_clock(p.end), 'limit': cfg['period_limit']},
        'last_sync': last_sync,
        'last_gameover': last_go,
        'snapshot': snap,
        'syncing': sync.SYNC.running,
        'pending': sync.SYNC.pending,
        'last_processed': RUNTIME.last_processed,
        'now': iso(time.time()),
    }
