"""开局管控:排位群只许开排位游戏(消息 API 中断)、额度用完加入警告、开局中断、再次开局禁言、补检 / 入群 / 补禁、刷新 @全体、
本周游戏自动切换与赛事管理员指令。

LGTBot 外部消息 API 用本机真实 HTTP 服务替身(_env.FakeLgtApi),检查请求路径、token 与请求体。
"""

import asyncio
import time
from datetime import datetime, timedelta

import _env

env = _env.boot()
ck = _env.Checker()
B = _env.APPID_B
config = env.m('config')
period = env.m('quota.period')
sync = env.m('sync')
lifecycle = env.m('lifecycle')
commands = env.m('commands')
enforcer = env.m('quota.enforcer')
atall = env.m('quota.atall')
weekly = env.m('quota.weekly')
lobby = env.m('listener.lobby')
framework = env.m('framework')
overview = env.m('webui.pages.overview')
mute_page = env.m('webui.pages.mute')
IDMAP = env.m('store.idmap').IDMAP
RECORDS = env.m('quota.records').RECORDS
RUNTIME = env.m('store.runtime').RUNTIME
STATS = env.m('store.stats').STATS
paths = env.m('paths')
jsonstore = env.m('jsonstore')
from core.plugin import decorators  # noqa: E402

GA1, GA2, GA3 = 'GA1000000000000000000000000000001', 'GA2000000000000000000000000000002', 'GA3000000000000000000000000000003'
GB1, GB2 = 'GB1000000000000000000000000000001', 'GB2000000000000000000000000000002'
PA = {i: f'PA{i}00000000000000000000000000000{i}' for i in range(1, 6)}
PB = {i: f'PB{i}00000000000000000000000000000{i}' for i in range(1, 6)}
B_OF = {PA[i]: PB[i] for i in PA}
TOKEN = 'a1b2c3d4' * 8

reports = []
_orig_report = framework.report
framework.report = lambda content, **kw: (reports.append(content), _orig_report(content, **kw))
sync.DEBOUNCE = 0.05
sync.RETRY_DELAY = 0.05
atall.POLL = 3600      # 后台检查不在用例中途触发,@全体 直接调 due / send_all 测
weekly.POLL = 3600     # 本周游戏切换同样直接调 due / switch 测

api = _env.FakeLgtApi()
_env.write_config(env, ranking_groups=[GA1, GA2], weekly_games=['游戏乙'], lgtbot_api_url=api.url, lgtbot_api_token=TOKEN)
_env.make_framework_db(env.fw_db, users={PA[1]: '玩家一', PA[2]: '玩家二', PA[3]: '玩家三', PA[5]: '玩家五'},
                       groups={GA1: '排位一群', GA2: '排位二群'}, members={GA1: [PA[1], PA[2], PA[3], PA[5]], GA2: [PA[1]]})
sender = env.bot_b.sender
sender.members = {GB1: {PB[1]: 'member', PB[2]: 'member', PB[3]: 'member', PB[5]: 'member', PA[4]: 'member'},
                  GB2: {PB[1]: 'member', PB[3]: 'member'}}

# 本时段:玩家一 / 三 / 五各打满 5 局本周游戏,玩家四(从没被本插件机器人映射过)更多,玩家二只打过非本周游戏
p0 = period.current(config.get())
base = max(p0.start_ts + 5, time.time() - 900)
for k in range(5):
    _env.insert_match(env.lgtbot_db, '游戏乙', GA1, [(PA[1], 10, 1, 1, 0.1), (PA[4], 5, -1, -1, -0.1)], ts=base + k)
    _env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(PA[3], 10, 1, 1, 0.1), (PA[4], 5, -1, -1, -0.1)], ts=base + 10 + k)
    _env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(PA[5], 10, 1, 1, 0.1), (PA[4], 5, -1, -1, -0.1)], ts=base + 20 + k)
_env.insert_match(env.lgtbot_db, '游戏甲', GA1, [(PA[2], 10, 1, 1, 0.1), (PA[4], 5, -1, -1, -0.1)], ts=base + 30)


async def wait_sync(prev_ts, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        await asyncio.sleep(0.05)
        last = RUNTIME.last_sync or {}
        if last.get('ts', 0) > prev_ts and not sync.SYNC.running and not sync.SYNC._handle:
            return last
    return RUNTIME.last_sync or {}


async def settle(timeout=6.0):
    """等钩子交给同步任务的后台活(中断、提示、禁言)都跑完。"""
    end = time.time() + timeout
    while time.time() < end:
        await asyncio.sleep(0.03)
        if not sync.SYNC._tasks and not sync.SYNC.running and not sync.SYNC._handle:
            return


async def feed(ev):
    out = await env.hooks.pipeline('before_event', ev)
    ck.check(out is ev, 'before_event 钩子原样返回事件')


def lgt(text, msg_id, b_gid=GB1, union_group=GA1, mentions=()):
    """LGTBot 发在排位群里的消息;mentions: [(本插件机器人视角 openid, union_openid, 群角色)]。"""
    ms = [{'id': m, 'member_openid': m, 'bot': False, 'member_role': role, 'union_openid': union, 'username': 'x', 'scope': 'single'} for m, union, role in mentions]
    return _env.group_msg(env, b_gid=b_gid, union_group=union_group, author_id=_env.LGTBOT_IN_B, bot=True, username='LGTBot', content=text, mentions=ms, msg_id=msg_id)


def player(b_uid, union, role='member'):
    return b_uid, union, role


def last_sent():
    return sender.sent[-1] if sender.sent else {}


async def main():
    t0 = time.time()
    await api.start()
    await lifecycle.start()
    await wait_sync(t0)

    print('[启动与映射]')
    for b_uid, union, b_gid, a_gid in ((PB[1], PA[1], GB1, GA1), (PB[2], PA[2], GB1, GA1), (PB[1], PA[1], GB2, GA2)):
        await feed(_env.group_msg(env, b_gid=b_gid, union_group=a_gid, author_id=b_uid, union=union, content='来一把'))
    ck.eq((IDMAP.group_of(B, GA1), IDMAP.group_of(B, GA2), IDMAP.member_of(B, PA[1])), (GB1, GB2, PB[1]), '学到群与玩家映射')
    caps = {i: enforcer.quota_of(PA[i])['capped'] for i in PA}
    ck.eq(caps, {1: True, 2: False, 3: True, 4: True, 5: True}, f'本时段只算本周游戏 {caps}')

    print('[不许开的游戏 → 中断]')
    await feed(lgt(_env.room_text('游戏丙'), 'R1'))
    await settle()
    call = api.calls[-1] if api.calls else {}
    ck.eq((len(api.calls), call.get('path'), call.get('auth'), call.get('body')), (1, '/api/ext/lgtbot/message', f'Bearer {TOKEN}', {'group_openid': GA1, 'content': '%中断'}), '清单外的游戏：用 token 向 LGTBot 发本群的「%中断」（LGTBot 视角的群 id）')
    ck.eq((last_sent().get('group'), last_sent().get('msg_id'), last_sent().get('content')), (GB1, 'R1', '❌ 排位赛进行中，排位群只能开本周游戏，「游戏丙」房间已强制中断。本周游戏：游戏乙'), '回复在建房消息下，说明只能开本周游戏')
    ck.check(RUNTIME.lgtapi_last.get('ok') is True and RUNTIME.lgtapi_last.get('content') == '%中断', '记下最近一次调用结果')
    await feed(lgt(_env.closed_text([PB[2]]), 'R1-closed'))
    ck.check(lobby.room_of(GA1) is None, '解散消息清掉房间信息')
    await feed(lgt(_env.room_text('游戏甲'), 'R2'))
    await feed(lgt(_env.room_text('游戏甲', head='join', who=PB[2]), 'R2-join'))
    await settle()
    ck.eq(len(api.calls), 2, '非本周的比赛游戏同样中断；同一房间的加入消息不重复中断')
    ck.check(last_sent().get('msg_id') == 'R2' and last_sent().get('content', '').startswith('❌ 排位赛进行中，排位群只能开本周游戏，「游戏甲」房间已强制中断'), f'非本周游戏的中断说明 {last_sent()}')
    await feed(lgt(_env.closed_text([PB[2]]), 'R2-closed'))
    await feed(lgt(_env.room_text('游戏乙', '0（开启计分后为 2）'), 'R3'))
    await settle()
    ck.check(len(api.calls) == 2 and last_sent().get('msg_id') == 'R3' and '无倍率游戏' in last_sent().get('content', ''), '本周游戏的试玩局只提醒不中断')
    await feed(lgt(_env.room_text('游戏乙', '2', head='set'), 'R4'))
    await settle()
    ck.eq(last_sent().get('msg_id'), 'R3', '改成有倍率后不再提醒')
    ck.eq(STATS.get('room_interrupts'), 2, '房间中断计数')

    print('[额度用完加入警告]')
    n_sent = len(sender.sent)
    await feed(lgt(_env.room_text('游戏乙', '2', head='join', who=PB[2]), 'J1'))
    await settle()
    ck.eq(len(sender.sent), n_sent, '额度没用完的玩家加入不警告')
    await feed(lgt(_env.room_text('游戏乙', '2', head='join', who=PB[1]), 'J2'))
    await settle()
    ck.eq((last_sent().get('msg_id'), last_sent().get('content')), ('J2', f'⚠️ <@{PB[1]}> 本时段排位额度已用完（5/5 局），禁止加入排位游戏，请发送「/退出」退出房间，否则开局时对局会被强制中断。'), '@ 玩家警告禁止加入、提醒用 /退出 退出')
    ck.eq(len(api.calls), 2, '加入时不中断')
    await feed(lgt(_env.room_text('游戏乙', '2', head='join', who=PA[4]), 'J3'))
    await settle()
    ck.check(last_sent().get('msg_id') == 'J3' and '（15/5 局）' in last_sent().get('content', ''), f'QQ 没换成本机器人 id 的 @ 按 LGTBot 视角认出 {last_sent()}')
    ck.eq(STATS.get('join_warnings'), 2, '加入警告计数')

    print('[开局中断]')
    until = period.fmt_clock(period.current(config.get()).end)
    await feed(lgt(_env.start_text([PB[2]]), 'S0', mentions=[player(PB[2], PA[2])]))
    await settle()
    ck.eq(len(api.calls), 2, '没有额度用完的玩家时不中断')
    await feed(lgt(_env.start_text([PB[1], PB[2], PB[3]]), 'S1', mentions=[player(PB[1], ''), player(PB[2], PA[2]), player(PB[3], PA[3])]))
    await settle()
    ck.eq(IDMAP.member_of(B, PA[3]), PB[3], '开局消息的 @ 列表学进映射')
    ck.eq((len(api.calls), api.calls[-1]['body']), (3, {'group_openid': GA1, 'content': '%中断'}), '有额度用完的玩家开局即中断')
    ck.eq((last_sent().get('msg_id'), last_sent().get('content')), ('S1', f'⛔ **对局已强制中断**\n\n<@{PB[1]}> <@{PB[3]}> 本时段排位额度已用完，不能参加排位游戏；{until} 刷新前再次开局，将在全部排位群禁言至 {until}。'), '再次警告并说明再开局会禁言')
    ck.eq((RECORDS.interrupts(PA[1]), RECORDS.interrupts(PA[3]), RECORDS.interrupts(PA[2])), (1, 1, 0), '额度用完的玩家各记一次')
    ck.eq((RECORDS.capped[PA[1]]['source'], RECORDS.log[-1]['status'], RECORDS.log[-1]['source']), ('start', 'interrupted', 'start'), '记录来源与日志')
    ck.eq(len(sender.mute_calls), 0, '第一次不禁言')
    await feed(lgt(_env.closed_text([PB[1], PB[2], PB[3]]), 'S1-closed'))
    await feed(lgt(_env.room_text('游戏乙', '3'), 'R5'))
    await feed(lgt(_env.room_text('游戏乙', '3', head='join', who=PB[1]), 'J4'))
    await settle()
    ck.check(last_sent().get('content', '').endswith(f'；本时段再次在额度用完后开局，将在全部排位群禁言至 {until}。'), f'中断过一次的玩家再加入时提醒会禁言 {last_sent()}')

    print('[再次开局禁言]')
    await feed(lgt(_env.start_text([PB[1], PB[2]]), 'S2', mentions=[player(PB[1], ''), player(PB[2], PA[2])]))
    await settle()
    ck.check(len(api.calls) == 4 and RECORDS.is_sentenced(PA[1]) and not RECORDS.is_sentenced(PA[3]), '第二次开局照样中断，判禁言')
    mutes = sorted((g, m[0]['member_openid'], m[0]['op']) for g, m in sender.mutes)
    ck.eq(mutes, sorted([(GB1, PB[1], 'add'), (GB2, PB[1], 'add')]), '在全部排位群禁言')
    ck.check(all(m[1][0]['mute_expire_at'] == period.rfc3339(period.current(config.get()).end) for m in sender.mutes), '禁言到下一个刷新时刻')
    ck.check((GB1, PB[1]) not in sender.member_queries and (GB2, PB[1]) in sender.member_queries, '开局所在群不查成员，其他排位群先查')
    ck.eq(last_sent().get('content'), f'⛔ **对局已强制中断**\n\n<@{PB[1]}> 本时段再次在额度用完后开局，已在全部排位群禁言至 {until}（下次刷新）。', '禁言提示')
    ck.eq((RECORDS.capped[PA[1]]['groups'][GA1]['status'], RECORDS.capped[PA[1]]['groups'][GA2]['status']), ('muted', 'muted'), '各群禁言结果')

    print('[补检、补禁、入群与解除]')
    RECORDS.capped[PA[1]]['groups'][GA2]['status'] = 'not_member'     # 假装那个群当时没禁上
    n_sent, n_mutes = len(sender.sent), len(sender.mutes)
    mid, ordered = _env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(PA[1], 9, 1, 1, 0.2), (PA[3], 3, -1, -1, -0.2)], ts=time.time())
    text = _env.gameover_text(ordered, lambda u: B_OF.get(u, u))
    prev = RUNTIME.last_sync.get('ts', 0)
    await feed(lgt(text, 'GO-1', b_gid=GB2, union_group=GA2, mentions=[player(B_OF[u], '') for u, *_ in ordered]))
    await wait_sync(prev)
    ck.eq([(g, m[0]['member_openid']) for g, m in sender.mutes[n_mutes:]], [(GB2, PB[1])], '已判禁言的玩家又打完一局：补禁那个群')
    ck.eq(len(sender.sent), n_sent, '已用完额度的玩家不再重复提示')
    RECORDS.capped[PA[1]]['groups'][GA1]['status'] = 'failed'
    res = await enforcer.enforce_period()
    ck.check(res['ok'] and res['msg'] == '本时段判禁言 1 人，补做禁言 1 次' and sender.mutes[-1][0] == GB1, f'补禁只补已判禁言、还没禁上的群 {res}')
    n_mutes = len(sender.mutes)
    join = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:a1', 'd': {'group_openid': GB2, 'member_openid': PB[1], 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join, None)
    ck.eq((len(sender.mutes), sender.mutes[-1][0]), (n_mutes + 1, GB2), '已判禁言的玩家入群即禁言')
    ck.eq(sender.replies[-1]['content'] if sender.replies else '', f'⛔ <@{PB[1]}> 本时段两次在排位额度用完后开局，已禁言至 {until}（下次刷新）。', '入群禁言提示')
    join3 = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:a3', 'd': {'group_openid': GB2, 'member_openid': PB[3], 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join3, None)
    ck.eq(len(sender.mutes), n_mutes + 1, '额度用完、只中断过一次的玩家入群不禁言')
    res = await enforcer.unmute(PA[1])
    ck.check(res['ok'] and sender.mutes[-1][1][0]['op'] == 'del' and RECORDS.pardoned(PA[1]), f'手动解除禁言 {res}')
    await commands.on_member_add(join, None)
    res = await enforcer.enforce_period()
    ck.check(sender.mutes[-1][1][0]['op'] == 'del' and res['msg'] == '本时段判禁言 0 人，补做禁言 0 次', f'手动解除过的不再入群禁言、不再补禁 {res}')

    print('[禁言失败如实提示]')
    sender.mute_error = {'err_code': 11233, 'message': '机器人不是群管理员'}
    await feed(lgt(_env.room_text('游戏乙'), 'M1'))
    await feed(lgt(_env.start_text([PB[3]]), 'M2', mentions=[player(PB[3], '')]))
    await settle()
    ck.eq(last_sent().get('content'), f'⛔ **对局已强制中断**\n\n<@{PB[3]}> 本时段再次在额度用完后开局（禁言失败：[11233] 机器人不是群管理员），请在 {until} 刷新后再参加排位。', '提示写明禁言失败原因')
    ck.check(any('排位禁言失败' in r for r in reports), '禁言失败写进框架报错记录')
    sender.mute_error = None

    print('[关闭二次开局禁言]')
    config.save({'mute_enabled': False})
    n_mutes = len(sender.mute_calls)
    name4 = enforcer.display_name(PA[4])
    for k in range(2):
        await feed(lgt(_env.room_text('游戏乙'), f'D{k}'))
        await feed(lgt(_env.start_text([PA[4]]), f'D{k}-start', mentions=[player(PA[4], '')]))
        await settle()
        ck.eq(last_sent().get('content'), f'⛔ **对局已强制中断**\n\n{name4} 本时段排位额度已用完，不能参加排位游戏，请在 {until} 刷新后再参加排位。', f'第 {k + 1} 次：照样中断，不提禁言')
    ck.eq((RECORDS.interrupts(PA[4]), len(sender.mute_calls)), (2, n_mutes), '照样记次数，但不禁言')
    config.save({'mute_enabled': True})

    print('[消息 API 失败]')
    api.reply = (403, {'success': False, 'error': '消息 API 已停用', 'code': 'disabled'})
    n_calls = len(api.calls)
    await feed(lgt(_env.room_text('游戏丙'), 'F1'))
    await settle()
    ck.eq((len(api.calls), last_sent().get('content')), (n_calls + 1, '❌ 排位赛进行中，排位群只能开本周游戏，「游戏丙」房间中断失败（[disabled] 消息 API 已停用）。本周游戏：游戏乙'), '中断失败如实写在提示里')
    ck.check(any('LGTBot 消息 API 调用失败：[disabled] 消息 API 已停用' in r for r in reports) and RUNTIME.lgtapi_last.get('ok') is False, '失败写进框架报错记录与运行状态')
    chk = next((c for c in overview.data()['checks'] if c['title'] == 'LGTBot 消息 API'), {})
    ck.check(chk.get('level') == 'warn' and '消息 API 已停用' in chk.get('detail', ''), f'概览提示最近一次调用失败 {chk}')
    await feed(lgt(_env.start_text([PB[2]]), 'F2', mentions=[player(PB[2], PA[2])]))
    await settle()
    ck.check(len(api.calls) == n_calls + 2 and last_sent().get('msg_id') == 'F2' and '中断失败' in last_sent().get('content', ''), '没中断掉的房间开局时再中断一次')
    await feed(lgt(_env.room_text('游戏乙'), 'F3'))
    await feed(lgt(_env.start_text([PB[5]]), 'F4', mentions=[player(PB[5], PA[5])]))
    await settle()
    ck.eq(last_sent().get('content'), f'⛔ **本局有玩家排位额度已用完**\n\n自动中断失败（[disabled] 消息 API 已停用），请管理员处理。\n<@{PB[5]}> 本时段排位额度已用完，不能参加排位游戏；{until} 刷新前再次开局，将在全部排位群禁言至 {until}。', '开局中断失败也照样警告')
    ck.eq((RECORDS.interrupts(PA[5]), RECORDS.log[-1]['status']), (1, 'interrupt_failed'), '没中断掉也记一次')
    ck.check(STATS.get('interrupt_failures') >= 3, '中断失败计数')
    api.reply = (200, {'success': True, 'message': '已转发给引擎', 'scene': 'group'})

    print('[未配置 token]')
    config.save({'lgtbot_api_token': ''})
    n_calls = len(api.calls)
    await feed(lgt(_env.room_text('游戏丙'), 'N1'))
    await settle()
    ck.eq(last_sent().get('content'), '❌ 此游戏不在排位赛比赛游戏清单，不会计入排位赛。本周游戏：游戏乙', '只回复提醒')
    n_sent = len(sender.sent)
    await feed(lgt(_env.start_text([PB[2]]), 'N1-start', mentions=[player(PB[2], PA[2])]))
    await settle()
    ck.eq(len(sender.sent), n_sent, '不许开的房间开局时不再重复提醒')
    await feed(lgt(_env.room_text('游戏乙'), 'N2'))
    await feed(lgt(_env.start_text([PB[5]]), 'N3', mentions=[player(PB[5], '')]))
    await settle()
    ck.eq(last_sent().get('content'), f'⛔ **本局有玩家排位额度已用完**\n\n<@{PB[5]}> 本时段再次在额度用完后开局，已在全部排位群禁言至 {until}（下次刷新）。', '没配 token 时不中断，再次开局照样禁言')
    ck.eq(len(api.calls), n_calls, '没配 token 时不调用消息 API')
    ck.eq(RECORDS.capped[PA[5]]['groups'].get(GA2, {}).get('status'), 'not_member', '不在的群按不在群内记录')
    chk = next((c for c in overview.data()['checks'] if c['title'] == 'LGTBot 消息 API'), {})
    ck.check(chk.get('level') == 'warn' and '未配置 token' in chk.get('detail', ''), f'概览提示没配 token {chk}')
    config.save({'lgtbot_api_token': TOKEN})

    print('[开始时间之前不管控]')
    config.save({'ranked_start': (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')})
    n_calls = len(api.calls)
    await feed(lgt(_env.room_text('游戏丙'), 'P1'))
    await settle()
    ck.check(len(api.calls) == n_calls and last_sent().get('content', '').startswith('❌ 此游戏不在排位赛比赛游戏清单'), '还没开始时不中断，只提醒')
    config.save({'ranked_start': ''})
    await settle()

    print('[比赛游戏清单为空不中断]')
    games = config.get()['ranking_games']
    config.save({'ranking_games': []})
    await settle()
    n_calls = len(api.calls)
    await feed(lgt(_env.room_text('游戏乙'), 'E1'))
    await settle()
    ck.check(len(api.calls) == n_calls and last_sent().get('msg_id') == 'E1' and last_sent().get('content', '').startswith('❌ 此游戏不在排位赛比赛游戏清单'), f'清单为空（还没配好）时不中断，只提醒 {last_sent()}')
    await feed(lgt(_env.start_text([PB[2]]), 'E1-start', mentions=[player(PB[2], PA[2])]))
    await settle()
    ck.check(len(api.calls) == n_calls and last_sent().get('msg_id') == 'E1', '开局时也不中断、不重复提醒')
    chk = next((c for c in overview.data()['checks'] if c['title'] == '比赛游戏'), {})
    ck.check(chk.get('level') == 'err' and '不中断' in chk.get('detail', ''), f'概览说明清单为空时不中断 {chk}')
    config.save({'ranking_games': games})
    await settle()

    print('[刷新 @全体]')
    cfg = config.get()
    point = period.last_point(cfg)
    at = point.timestamp()
    key = point.strftime('%Y-%m-%d %H:%M')
    ck.eq(point.hour, 18, '取最后一个刷新时刻')
    ck.eq((atall.due(cfg, at + 5), atall.due(cfg, at - 5), atall.due(cfg, at + atall.GRACE + 1)), (key, '', ''), '刷新时刻之后的一段时间里发，之前不发，错过太久不补发')
    tomorrow = (datetime.fromtimestamp(at) + timedelta(days=1)).strftime('%Y-%m-%d')
    ck.eq((atall.due(dict(cfg, at_all_enabled=False), at + 5), atall.due(dict(cfg, ranked_enabled=False), at + 5), atall.due(dict(cfg, ranked_start=tomorrow), at + 5)), ('', '', ''), '开关关闭、排位赛关闭或还没开始都不发')
    sender.bot_states = {GB1: {'member_role': 'admin', 'allow_proactive_msg': True}, GB2: {'member_role': 'member', 'allow_proactive_msg': True}}
    config.save({'ranking_groups': [GA1, GA2, GA3]})
    n_sent = len(sender.sent)
    res = await atall.send_all(key)
    sent = sender.sent[n_sent:]
    ck.eq([(s['group'], s['msg_type'], s['msg_id']) for s in sent], [(GB1, 2, None)], '只在机器人是管理员并开了主动消息的群发，markdown 主动消息')
    ck.check(sent and sent[0]['content'].startswith('<qqbot-at-everyone />\n📣 **排位赛额度已刷新**\n\n本时段每人可参加 5 局排位赛，下次刷新：'), f'@全体 内容 {sent[:1]}')
    ck.eq(sent[0]['buttons'] if sent else None, [[{'text': '🏆 排位赛数据查询', 'link': config.get()['site_url']}]], '@全体 下方附排位赛官网按钮')
    ck.eq((res.get(GA1), res.get(GA2), res.get(GA3)), ({'ok': True, 'msg': ''}, {'ok': False, 'msg': '本插件机器人不是群管理员'}, {'ok': False, 'msg': '未建立群映射'}), '各群结果')
    ck.check(RUNTIME.at_all.get('key') == key and atall.due(config.get(), at + 5) == '', '同一批次只发一次')
    chk = next((c for c in overview.data()['checks'] if c['title'] == '刷新提醒 @全体'), {})
    ck.check(chk.get('level') == 'warn' and '有 2 个群没发出' in chk.get('detail', '') and '本插件机器人不是群管理员' in chk.get('detail', ''), f'概览列出没发出的群 {chk}')
    sender.bot_states[GB1]['allow_proactive_msg'] = False
    ck.eq(await atall._send_one(env.bot_b, GB1, 'x'), (False, '该群没有开启主动消息'), '没开主动消息不发')
    ck.eq(await atall._send_one(env.bot_b, 'GB_UNKNOWN', 'x'), (False, '查询机器人群状态失败 [11255] 查询失败'), '查不到机器人群状态不发')
    sender.bot_states[GB1]['allow_proactive_msg'] = True
    sender.send_error = {'code': 304045, 'message': '主动消息额度已用完'}
    ck.eq(await atall._send_one(env.bot_b, GB1, 'x'), (False, 'QQ 拒绝了这条消息 [304045] 主动消息额度已用完'), '发送被拒绝如实记录')
    sender.send_error = None
    config.save({'ranking_groups': [GA1, GA2]})
    RUNTIME.save(force=True)
    RUNTIME.at_all = {}
    RUNTIME.load()
    ck.eq(RUNTIME.at_all.get('key'), key, '批次落盘，重启后不重发')

    print('[本周游戏自动切换]')
    start = (datetime.now() - timedelta(days=3)).date()
    config.save({'ranked_start': start.isoformat(), 'next_weekly_games': ['游戏甲']})
    cfg = config.get()
    first = weekly.switch_at(start, 1)
    key1 = first.strftime('%Y-%m-%d')
    RUNTIME.week_switch = {}
    ck.eq((weekly.due(cfg), RUNTIME.week_switch), ('', {'start': start.isoformat(), 'key': ''}), '首次运行只记下进度、不切换')
    ck.eq((weekly.due(cfg, first.timestamp() - 1), weekly.due(cfg, first.timestamp() + 1)), ('', key1), '到切换时刻才切换')
    ck.eq((weekly.due(dict(cfg, ranked_enabled=False), first.timestamp() + 1), weekly.due(dict(cfg, ranked_start=''), first.timestamp() + 1)), ('', ''), '排位赛关闭或没设开始时间不切换')
    sender.bot_states = {GB1: {'member_role': 'member', 'allow_proactive_msg': True}, GB2: {'member_role': 'admin', 'allow_proactive_msg': False}}
    n_sent, n_notices = len(sender.sent), STATS.get('week_notices')
    res = await weekly.switch(key1)
    cfg = config.get()
    sent = sender.sent[n_sent:]
    ck.eq((cfg['weekly_games'], cfg['next_weekly_games']), (['游戏甲'], []), '下周游戏换成本周游戏，下周游戏清空')
    ck.eq([(s['group'], s['msg_type'], s['msg_id']) for s in sent], [(GB1, None, None)], '只在开了主动消息的群发（不要求群管理员），普通主动消息')
    ck.eq(sent[0]['content'] if sent else '', weekly.notice(cfg, ['游戏甲'], first), '公告列出本周游戏')
    ck.check(sent and atall.AT_EVERYONE not in sent[0]['content'], '切换公告不 @全体')
    ck.eq(sent[0]['buttons'] if sent else None, [[{'text': '🏆 排位赛数据查询', 'link': cfg['site_url']}]], '公告下方附排位赛官网按钮')
    ck.eq((res.get(GA1), res.get(GA2)), ({'ok': True, 'msg': ''}, {'ok': False, 'msg': '该群没有开启主动消息'}), '各群结果')
    ck.eq(STATS.get('week_notices') - n_notices, 1, '统计发出的切换公告')
    ck.check(RUNTIME.week_switch.get('key') == key1 and weekly.due(cfg, first.timestamp() + 60) == '', '同一次只切换一次')
    disk = jsonstore.read_json(paths.data_file(paths.RUNTIME_FILE), {})
    ck.eq((disk.get('week_switch') or {}).get('key'), key1, '切换进度在改配置之前已落盘，重启后不会再切一次')
    second = weekly.switch_at(start, 2)
    key2 = weekly.due(cfg, second.timestamp() + 5)
    ck.eq(key2, second.strftime('%Y-%m-%d'), '下一周到点再切换')
    n_sent = len(sender.sent)
    await weekly.switch(key2)
    ck.eq(config.get()['weekly_games'], [], '下周游戏没录入时本周游戏同样换成空')
    ck.check(len(sender.sent) > n_sent and '赛事管理员尚未配置本周游戏，请等待后续公告' in sender.sent[-1]['content'], '公告说明赛事管理员尚未配置本周游戏')
    chk = next((c for c in overview.data()['checks'] if c['title'] == '本周游戏自动切换'), {})
    ck.check(chk.get('level') == 'warn' and '切换公告有 1 个群没发出' in chk.get('detail', '') and '该群没有开启主动消息' in chk.get('detail', ''), f'概览列出切换公告没发出的群 {chk}')
    moved = start + timedelta(days=1)
    ck.eq(weekly.due(dict(cfg, ranked_start=moved.isoformat()), weekly.switch_at(moved, 3).timestamp()), '', '开始日期改了只重新记进度、不切换')
    ck.eq(RUNTIME.week_switch.get('start'), moved.isoformat(), '进度换成新的开始日期')

    print('[赛事管理员指令]')
    entry = next(h for h in decorators._pending_handlers if h['func'] is commands.next_week_games)

    def match_of(text):
        # 同框架分发：先按原文匹配，不中再去掉或补上开头的 / 重试一次
        alt = text[1:] if text[:1] == '/' else '/' + text
        return entry['compiled'].search(text) or entry['compiled'].search(alt)

    async def admin_cmd(text, author=PB[1], union=PA[1]):
        n = len(sender.replies)
        await commands.next_week_games(_env.group_msg(env, b_gid=GB1, union_group=GA1, author_id=author, union=union, content=text), match_of(text))
        return sender.replies[n]['content'] if len(sender.replies) > n else None

    ck.check(all(match_of(t) for t in ('/下周游戏', '下周游戏', '/下周游戏 游戏甲', '/下周游戏　游戏甲、游戏乙')), '「/下周游戏」带不带游戏都触发')
    ck.check(not any(match_of(t) for t in ('/下周游戏游戏甲', '下周游戏是什么', '/本周游戏')), '指令和游戏之间没有空白、其他文字不触发')
    config.save({'event_admins': [], 'weekly_games': ['游戏乙'], 'next_weekly_games': []})
    ck.eq(await admin_cmd('/下周游戏 游戏甲'), '此指令仅限赛事管理员使用。', '没配置赛事管理员时谁都不能用')
    config.save({'event_admins': [PA[1], PB[2]]})
    ck.eq(await admin_cmd('/下周游戏 游戏甲', author=PB[3], union=PA[3]), '此指令仅限赛事管理员使用。', '不是赛事管理员不能用')
    ck.eq(config.get()['next_weekly_games'], [], '没有权限时不录入')
    ck.eq(await admin_cmd('/下周游戏'), weekly.status_text(config.get()), '不带游戏时回复本周 / 下周游戏与切换时间')
    reply = await admin_cmd('/下周游戏 游戏乙、不存在的游戏')
    ck.check(bool(reply) and reply.startswith('有 1 个游戏不在比赛游戏清单里，本次没有录入') and '不存在的游戏' not in reply and reply.endswith('比赛游戏列表：游戏甲、游戏乙'), f'有不认识的游戏时整条不录入，不回显输入 {reply!r}')
    ck.eq(config.get()['next_weekly_games'], [], '有不认识的游戏时不录入')
    reply = await admin_cmd('/下周游戏 游戏乙 游戏甲')
    ck.eq(config.get()['next_weekly_games'], ['游戏乙', '游戏甲'], '赛事管理员录入下周游戏')
    ck.eq(reply, weekly.recorded_text(config.get()), '回复录入结果')
    ck.check(f'将于 {weekly.fmt_switch(weekly.next_switch(start))} 自动切换为本周游戏' in (reply or ''), f'回复里写明自动切换时间 {reply!r}')
    ck.eq(await admin_cmd('/下周游戏 游戏甲', author=PB[2], union=''), weekly.recorded_text(dict(config.get(), next_weekly_games=['游戏甲'])), '按本插件机器人视角的 openid 也认赛事管理员')
    ck.eq(config.get()['next_weekly_games'], ['游戏甲'], '再次录入覆盖下周游戏')
    config.save({'ranked_start': '', 'event_admins': [], 'weekly_games': ['游戏乙'], 'next_weekly_games': []})

    print('[面板]')
    data = mute_page.data()
    row = next((r for r in data['capped'] if r['openid'] == PA[1]), {})
    ck.check(row.get('interrupts') == 2 and row.get('sentenced') is True, f'禁言管理列出开局中断次数与判禁言 {row}')
    ck.check(data['settings']['interrupt'] is True and 'notice_enabled' not in data['settings'], '设置摘要显示开局中断已配置')
    ck.check(any(e['status'] == 'interrupted' and e['status_text'] == '开局已中断' and e['source'] == '开局中断' for e in data['log']), '日志里有开局中断')

    await lifecycle.stop()
    await api.stop()


asyncio.run(main())
ck.done()
