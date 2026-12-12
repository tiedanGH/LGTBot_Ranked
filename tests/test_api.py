"""外部查询 API:真实起 HTTP 服务器请求 GET /;以及面板页面渲染与各路由。"""

import asyncio
import json
import os
import re
import time
from datetime import datetime

import aiohttp

import _env

env = _env.boot()
ck = _env.Checker()
config = env.m('config')
sync = env.m('sync')
lifecycle = env.m('lifecycle')
webui = env.m('webui.main')
STATS = env.m('store.stats').STATS
RUNTIME = env.m('store.runtime').RUNTIME
from core.plugin import web_pages  # noqa: E402

GA1, GA2, GX = 'GA1000000000000000000000000000001', 'GA2000000000000000000000000000002', 'GX0000000000000000000000000000009'
P = {i: f'PA{i}00000000000000000000000000000{i}' for i in range(1, 8)}

_env.write_config(env, ranking_groups=[GA1, GA2])
_env.make_framework_db(env.fw_db, users={P[1]: '玩家一', P[2]: '玩家二', P[5]: '潜水员'},
                       groups={GA1: '排位一群', GA2: '排位二群'},
                       members={GA1: [P[1], P[2], P[5]], GA2: [P[2]]})
now = time.time()
_env.insert_match(env.lgtbot_db, '游戏甲', GA1, [(P[1], 30, 5, 3, 1.0), (P[2], 20, 0, 0, 0.0), (P[3], 20, 0, 0, 0.0),
                                                  (P[4], 5, -5, -3, -1.0)], ts=now - 30)
_env.insert_match(env.lgtbot_db, '游戏乙', GX, [(P[1], 1, 1, 1, 0.1), (P[6], 0, -1, -1, -0.1)], ts=now - 20)
_env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(P[2], 3, 1, 1, 0.1), (P[3], 1, -1, -1, -0.1)], ts=now - 10)
_env.insert_match(env.lgtbot_db, '游戏丁', GA1, [(P[7], 9, 1, 1, 0.1), (P[1], 1, -1, -1, -0.1)], ts=now - 5)   # 不在比赛游戏清单


class FakeRequest:
    def __init__(self, body=None):
        self._body = body

    async def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


async def call(method, path, body=None):
    entry = web_pages.match_route(method, path)
    if entry is None:
        return None, None
    resp = await entry['handler'](FakeRequest(body))
    return resp.status, json.loads(resp.text)


async def main():
    t0 = time.time()
    await lifecycle.start()
    for _ in range(100):
        await asyncio.sleep(0.05)
        if (RUNTIME.last_sync or {}).get('ts', 0) > t0 and not sync.SYNC.running:
            break
    port = config.get()['api_port']
    base = f'http://127.0.0.1:{port}'
    ck.check(RUNTIME.api.get('running'), f'API 服务器运行中 {RUNTIME.api}')

    print('[API]')
    async with aiohttp.ClientSession() as s:
        async with s.get(base + '/') as r:
            data = await r.json()
            body1 = await r.read()
            ck.eq(r.status, 200, 'GET / 状态码')
            ck.eq(r.headers.get('Access-Control-Allow-Origin'), '*', '允许跨域')
        ck.eq(sorted(data), sorted(['updated_at', 'start_time', 'start_ts', 'games', 'weekly_games', 'players', 'groups', 'count', 'matches']), '一个接口返回全部数据')
        ck.eq((data['games'], data['weekly_games'], data['start_time'], data['start_ts']), (_env.TEST_GAMES, [], None, None), '比赛游戏；未设置本周游戏 / 开始时间时为空')
        ck.eq(data['groups'], {GA1: '排位一群', GA2: '排位二群'}, '群名表')
        ck.eq(data['players'].get(P[1]), '玩家一', '玩家昵称')
        ck.eq(data['players'].get(P[3]), '', '查不到昵称时给空串')
        ck.check(P[5] in data['players'], '没打过排位的排位群成员也在昵称表里')
        ck.check(P[6] not in data['players'], '只在非排位群出现的玩家不在表里')
        ck.check(P[7] not in data['players'], '只打过清单外游戏的玩家不在表里')
        ck.check(data['updated_at'], '带更新时间')
        ck.eq(data['count'], 2, '只返回排位群里计入排位的对局')
        m0 = data['matches'][0]
        ck.eq(sorted(m0), sorted(['match_id', 'end_time', 'end_ts', 'group_openid', 'game', 'multiple', 'players']), '对局字段')
        ck.eq([(p['openid'], p['score'], p['rank']) for p in m0['players']], [(P[1], 30, 1), (P[2], 20, 2), (P[3], 20, 2), (P[4], 5, 4)], '玩家按名次，并列同名次')
        ck.check(re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$', m0['end_time']), '结束时间格式')
        ck.eq([m['group_openid'] for m in data['matches']], [GA1, GA2], '所在群 openid')
        async with s.get(base + '/') as r:
            ck.eq(await r.read(), body1, '重复请求命中序列化缓存')
        for path in ('/api/all', '/api/names', '/api/matches', '/nope'):
            async with s.get(base + path) as r:
                ck.eq((r.status, 'error' in await r.json()), (404, True), f'{path} 返回 404 JSON')
        async with s.post(base + '/') as r:
            ck.eq(r.status, 405, '只支持 GET')
        async with s.options(base + '/') as r:
            ck.eq(r.status, 204, 'OPTIONS 预检')
    ck.eq(STATS.api_by_path.get('/'), 2, '按接口计数')
    ck.check(STATS.get('api_calls') >= 2 and STATS.api_today() >= 2, '总数与今日计数')

    print('[面板页面]')
    html = web_pages.get_page_html(webui.PAGE_KEY)
    ck.check(html and '<title>LGTBot 排位赛</title>' in html, '页面已注册')
    ck.eq(re.findall(r'__[A-Z_]+__', html), [], '模板占位符全部替换')
    for tab in ('overview', 'players', 'stats', 'mute', 'config'):
        ck.check(f'TABS.{tab} = ' in html and f'id="tab-{tab}"' in html, f'标签 {tab} 已拼入')
    for path in ('/overview', '/players', '/stats', '/mute', '/config'):
        status, data = await call('GET', webui.ROUTE + path)
        ck.check(status == 200 and 'error' not in data, f'GET {path} {status} {str(data)[:200]}')
    status, ov = await call('GET', webui.ROUTE + '/overview')
    ck.check(any(c['title'] == '消息监听' and c['level'] == 'ok' for c in ov['checks']), '概览显示监听已挂上')
    ck.check(any(c['title'] == '比赛游戏' and c['level'] == 'ok' and '游戏甲' in c['detail'] for c in ov['checks']), '概览检查比赛游戏')
    ck.eq((ov['cache']['ranked'], ov['cache']['matches']), (2, 3), '概览区分计入排位与排位群全部对局')
    status, pl = await call('GET', webui.ROUTE + '/players')
    row = next(r for r in pl['rows'] if r['openid'] == P[1])
    ck.check(row['avatar'] == f'https://q.qlogo.cn/qqapp/{_env.APPID_A}/{P[1]}/100', '头像按 LGTBot appid 推导')
    ck.eq((row['total'], row['firsts'], row['period'], row['overall']), (1, 1, 1, 3), '玩家统计只算计入排位的对局，全部对局另计')
    ck.check(any(r['openid'] == P[5] and r['total'] == 0 for r in pl['rows']), '玩家列表含未参赛成员')
    status, st = await call('GET', webui.ROUTE + '/stats')
    ck.eq(st['totals']['matches'], 2, '统计总对局')
    ck.check(st['api']['total'] >= 2, '统计里有 API 调用数')
    ck.eq(len(st['daily']), 30, '近 30 天')
    status, cf = await call('GET', webui.ROUTE + '/config')
    ck.eq(cf['group_labels'], {GA1: '排位一群', GA2: '排位二群'}, '配置页排位群带群名备注')
    ck.check(any(b['appid'] == _env.APPID_A for b in cf['bots']), '配置页列出框架机器人')
    ck.check({'game': '游戏丁', 'count': 1, 'configured': False, 'weekly': False} in cf['seen_games'], f'配置页列出排位群玩过的游戏 {cf["seen_games"]}')
    ck.eq((cf['schema'][0]['key'], cf['values']['ranked_enabled']), ('ranked_enabled', True), '配置最上面是排位赛总开关，默认开启')
    ck.eq((cf['next_switch'], cf['user_labels']), ('未设置排位赛开始时间，暂不会自动切换', {}), '配置页说明下周游戏的切换时间；没有赛事管理员时没有昵称备注')

    print('[面板保存配置]')
    status, res = await call('POST', webui.ROUTE + '/config', {'values': {'period_limit': 0}})
    ck.check(res['ok'] is False and 'period_limit' in res['errors'], '非法值逐项返回')
    new_port = _env.free_port()
    start = datetime.fromtimestamp(now - 15).strftime('%Y-%m-%d %H:%M:%S')
    t1 = time.time()
    status, res = await call('POST', webui.ROUTE + '/config', {'values': {'period_limit': 3, 'api_port': new_port, 'ranked_start': start, 'weekly_games': '游戏甲'}})
    ck.check(res['ok'] and config.get()['period_limit'] == 3, '保存生效')
    for _ in range(100):
        await asyncio.sleep(0.05)
        if (RUNTIME.last_sync or {}).get('ts', 0) > t1 and not sync.SYNC.running and not sync.SYNC._handle:
            break
    async with aiohttp.ClientSession() as s:
        async with s.get(f'http://127.0.0.1:{new_port}/') as r:
            ck.eq(r.status, 200, '改端口后 API 在新端口上')
            data = await r.json()
        ck.eq((data['start_time'], data['start_ts']), (start, int(datetime.strptime(start, '%Y-%m-%d %H:%M:%S').timestamp())), '返回开始时间')
        ck.eq([m['match_id'] for m in data['matches']], [3], '设了开始时间后只返回此后结束的对局')
        ck.eq((data['weekly_games'], data['matches'][0]['game']), (['游戏甲'], '游戏乙'), '返回本周游戏；非本周游戏的对局照常返回')
        try:
            async with s.get(base + '/', timeout=aiohttp.ClientTimeout(total=2)) as r:
                ck.check(False, '旧端口应已关闭')
        except aiohttp.ClientError:
            ck.check(True, '旧端口已关闭')
    config.save({'event_admins': [P[1], 'LOCAL000001']})
    status, cf = await call('GET', webui.ROUTE + '/config')
    ck.eq(cf['user_labels'], {P[1]: '玩家一'}, '赛事管理员每行带昵称备注（查不到昵称的不带）')
    ck.check(cf['next_switch'].startswith('将于 ') and cf['next_switch'].endswith('00:00 自动切换为本周游戏'), f'设了开始时间后写明下次切换时刻 {cf["next_switch"]}')
    config.save({'event_admins': []})
    status, res = await call('POST', webui.ROUTE + '/config', ValueError('bad json'))
    ck.eq(status, 400, '请求体不是 JSON')

    print('[面板动作]')
    for action in ('sync', 'rebuild', 'names'):
        status, res = await call('POST', webui.ROUTE + '/action', {'action': action})
        ck.check(res.get('ok'), f'动作 {action}: {res}')
    status, res = await call('POST', webui.ROUTE + '/action', {'action': 'unmute'})
    ck.eq(status, 400, '解除禁言缺 openid')
    status, res = await call('POST', webui.ROUTE + '/action', {'action': 'nope'})
    ck.eq(status, 400, '未知动作')

    print('[补全群映射]')
    ranking = env.m('ranking')
    IDMAP = env.m('store.idmap').IDMAP
    ranking._INFO_INTERVAL = 0
    GB1, GB2, GBX = 'GB1000000000000000000000000000001', 'GB2000000000000000000000000000002', 'GBX000000000000000000000000000009'
    fw_b = os.path.join(env.sandbox, 'fw_B.db')
    _env.make_framework_db(fw_b, users={}, groups={GBX: '闲聊群', GB2: '排位二群', GB1: '排位一群'}, members={})
    env.bot_b.log_service = _env.FakeLogService(fw_b)
    sender = env.bot_b.sender
    sender.group_infos = {GB1: {'group_openid': GB1, 'union_group_openid': GA1},
                          GB2: {'group_openid': GB2, 'union_group_openid': GA2},
                          GBX: {'group_openid': GBX, 'union_group_openid': 'GAX000000000000000000000000000009'}}
    ck.eq(sorted(ranking.unmapped(_env.APPID_B)), sorted([GA1, GA2]), '开始时排位群都未映射')
    status, res = await call('POST', webui.ROUTE + '/action', {'action': 'fill_groups'})
    ck.check(res.get('ok'), f'补全成功 {res}')
    ck.eq((IDMAP.group_of(_env.APPID_B, GA1), IDMAP.group_of(_env.APPID_B, GA2)), (GB1, GB2), '从群资料学到群映射')
    ck.check(set(sender.info_queries[:2]) == {GB1, GB2} and GBX not in sender.info_queries,
             f'与排位群同名的群先查，全部对上后停止 {sender.info_queries}')
    n_queries = len(sender.info_queries)
    status, res = await call('POST', webui.ROUTE + '/action', {'action': 'fill_groups'})
    ck.check(res.get('ok') and len(sender.info_queries) == n_queries, '已全部映射时不再调用接口')
    GA3, GB3 = 'GA3000000000000000000000000000003', 'GB3000000000000000000000000000003'
    config.save({'ranking_groups': [GA1, GA2, GA3]})
    _env.make_framework_db(os.path.join(env.sandbox, 'fw_B2.db'), users={}, groups={GB3: '排位三群'}, members={})
    env.bot_b.log_service = _env.FakeLogService(os.path.join(env.sandbox, 'fw_B2.db'))
    sender.group_infos[GB3] = {'group_openid': GB3, 'group_name': '排位三群'}
    status, res = await call('POST', webui.ROUTE + '/action', {'action': 'fill_groups'})
    ck.check(not res.get('ok') and '没有跨应用群 OpenID' in res.get('msg', ''), f'响应不带跨应用群 OpenID 时停下并说明 {res}')

    await lifecycle.stop()
    ck.eq(web_pages.match_route('GET', webui.ROUTE + '/overview'), None, '卸载时注销路由')
    ck.eq(web_pages.get_page_html(webui.PAGE_KEY), None, '卸载时注销页面')
    async with aiohttp.ClientSession() as s:
        try:
            async with s.get(f'http://127.0.0.1:{new_port}/', timeout=aiohttp.ClientTimeout(total=2)):
                ck.check(False, '卸载后 API 应关闭')
        except aiohttp.ClientError:
            ck.check(True, '卸载后 API 已关闭')


asyncio.run(main())
ck.done()
