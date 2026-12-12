"""单元:配置校验、刷新时段、游戏结束消息解析、lgtbot.db 复制与对局缓存。"""

import math
import os
import sqlite3
import time
from datetime import datetime, timedelta

import _env

env = _env.boot()
ck = _env.Checker()
config = env.m('config')
period = env.m('quota.period')
gameover = env.m('listener.gameover')
cache = env.m('store.cache')
snapshot = env.m('store.snapshot')
paths = env.m('paths')

print('[config]')
cfg = config.load()
ck.check(os.path.isfile(paths.data_file('config.yaml')), '首次载入写出默认配置')
ck.check(paths.DATA_DIR.startswith(env.sandbox), '数据目录在沙箱里')
ck.eq(cfg['period_limit'], 5, '默认上限')
ck.eq(cfg['refresh_hours'], [6, 18], '默认刷新时刻')
ok, errors, clean = config.save({'ranking_groups': 'AAAAAAAA  # 一群\nBBBBBBBB\n\nAAAAAAAA', 'refresh_hours': '18, 6,6',
                                 'period_limit': '7', 'mute_enabled': 'false', 'timezone': 'Asia/Shanghai'})
ck.check('timezone' not in clean, '已移除的时区配置项被忽略')
ck.check(ok, f'合法配置可保存 {errors}')
ck.eq(clean['ranking_groups'], ['AAAAAAAA', 'BBBBBBBB'], '群号去备注去重')
ck.eq(clean['refresh_hours'], [6, 18], '刷新时刻排序去重')
ck.eq(clean['period_limit'], 7, '整数解析')
ck.eq(clean['mute_enabled'], False, '布尔解析')
reloaded = config.load()
ck.eq(reloaded['ranking_groups'], ['AAAAAAAA', 'BBBBBBBB'], '写盘后重读一致')
ok, errors, _ = config.save({'period_limit': 0, 'refresh_hours': '25', 'ranking_groups': 'bad id!',
                             'lgtbot_appid': 'abc', 'api_port': 70000})
ck.check(not ok, '非法配置拒绝保存')
ck.eq(sorted(errors), sorted(['period_limit', 'refresh_hours', 'ranking_groups', 'lgtbot_appid', 'api_port']),
      '逐项报错')
ck.eq(config.load()['period_limit'], 7, '拒绝保存时不改动文件')
with open(paths.data_file('config.yaml'), 'a', encoding='utf-8') as f:
    f.write('\nperiod_limit: -3\n')
cfg = config.load()
ck.eq(cfg['period_limit'], 5, '文件里的非法值回落默认值')
ck.check(any('单时段对局上限' in w for w in config.warnings()), '回落时记警告')
config.save({'ranking_groups': 'CCCCCCCC'})
with open(paths.data_file('config.yaml'), 'w', encoding='utf-8') as f:
    f.write('ranking_groups: [unclosed\n')
changed = config.check_reload()
ck.eq(config.get()['ranking_groups'], ['CCCCCCCC'], 'YAML 写坏时沿用上一次的有效配置')
ck.check(config.check_reload() is None, '坏文件没再改动时不反复重读')
config.save({'ranking_groups': ''})
text = config.render(config.defaults())
ck.check('# 排位群：' in text and 'ranking_groups: []' in text, '渲染带注释')
ck.check('\n# lgtbot.db 路径\n' in text, '没有说明的项注释只写名称')
ok, errors, clean = config.save({'ranking_games': 'LIE\n数字蜂巢  # 备注\nlie\n\n', 'ranked_start': '2026/12/01'})
ck.check(ok, f'比赛游戏与开始时间可保存 {errors}')
ck.eq(clean['ranking_games'], ['LIE', '数字蜂巢'], '比赛游戏去备注、忽略大小写去重')
ck.eq(clean['ranked_start'], '2026-12-01', '开始时间规范成日期')
ck.check('ranking_games:\n  - "LIE"\n  - "数字蜂巢"' in config.render(clean), '比赛游戏按列表写盘')
ck.eq(config.save({'ranked_start': '2026-12-01T20:05'})[2]['ranked_start'], '2026-12-01 20:05', '带时刻的开始时间')
ck.eq(config.start_ts(), datetime(2026, 12, 1, 20, 5).timestamp(), '开始时间按服务器本地时间换算')
ok, errors, _ = config.save({'ranked_start': '12月1日'})
ck.check(not ok and 'ranked_start' in errors, '开始时间格式不对拒绝保存')
config.save({'ranked_start': '', 'ranking_games': ''})
ck.eq((config.get()['ranked_start'], config.start_ts(), config.get()['ranking_games']), ('', 0.0, []), '留空即不限、清单为空')
ck.eq(config.save({'weekly_games': 'LIE\nlie  # 本周\n数字蜂巢'})[2]['weekly_games'], ['LIE', '数字蜂巢'], '本周游戏同样去备注去重')
ck.check('weekly_games:\n  - "LIE"' in config.render(config.get()), '本周游戏按列表写盘')
config.save({'weekly_games': ''})
ok, errors, clean = config.save({'event_admins': 'UADMIN000001  # 赛事一\nUADMIN000001\n\nUADMIN000002', 'next_weekly_games': '数字蜂巢\nLIE  # 下周\nlie'})
ck.check(ok, f'赛事管理员与下周游戏可保存 {errors}')
ck.eq((clean['event_admins'], clean['next_weekly_games']), (['UADMIN000001', 'UADMIN000002'], ['数字蜂巢', 'LIE']), '赛事管理员去备注去重，下周游戏同本周游戏')
ck.check('event_admins:\n  - "UADMIN000001"' in config.render(clean) and 'next_weekly_games:\n  - "数字蜂巢"' in config.render(clean), '赛事管理员与下周游戏按列表写盘')
ok, errors, _ = config.save({'event_admins': 'UADMIN000001\n不是 openid'})
ck.check(not ok and errors.get('event_admins', '').startswith('以下内容不是合法的 openid：'), f'赛事管理员每行要是 openid {errors}')
config.save({'event_admins': '', 'next_weekly_games': ''})
ok, errors, _ = config.save({'site_url': 'tiedan.site/pages/match/'})
ck.check(not ok and 'site_url' in errors, '官网网址要带 http(s)://')
ck.eq(config.save({'site_url': ''})[2]['site_url'], '', '官网可以留空')
config.save({'site_url': config.FIELD_MAP['site_url'].default})
ok, errors, clean = config.save({'lgtbot_api_url': 'http://127.0.0.1:5300/', 'lgtbot_api_token': '  ab12CD34ef  ', 'at_all_enabled': 'false', 'notice_enabled': 'false'})
ck.check(ok and 'notice_enabled' not in clean, f'消息 API 配置可保存，已移除的禁言提示开关被忽略 {errors}')
ck.eq((clean['lgtbot_api_url'], clean['lgtbot_api_token'], clean['at_all_enabled']), ('http://127.0.0.1:5300/', 'ab12CD34ef', False), 'token 去掉首尾空白')
ck.check('lgtbot_api_token: "ab12CD34ef"' in config.render(clean), 'token 写进插件配置')
ok, errors, _ = config.save({'lgtbot_api_url': '127.0.0.1:5200', 'lgtbot_api_token': 'ab 12'})
ck.check(not ok and sorted(errors) == ['lgtbot_api_token', 'lgtbot_api_url'], f'地址要带 http(s)://，token 不能有空格 {errors}')
config.save({'lgtbot_api_url': '', 'lgtbot_api_token': '', 'at_all_enabled': True})
lgtapi = env.m('lgtapi')
ck.eq(lgtapi.base_url(), f'http://127.0.0.1:{env.m("framework").server_port()}', '地址留空时用本机主框架端口')
ck.eq(lgtapi.base_url(dict(config.get(), lgtbot_api_url='http://10.0.0.2:5200/')), 'http://10.0.0.2:5200', '填了地址就用它（去掉末尾 /）')
ck.check(not lgtapi.configured(), '没填 token 即未配置')

print('[period]')
sh = {'refresh_hours': [6, 18]}


def at(y, mo, d, h, mi=0):
    """服务器本地时间的墙上时刻 → 时间戳(刷新时刻一律按本地时间算)。"""
    return datetime(y, mo, d, h, mi).timestamp()


p = period.current(sh, at(2026, 11, 14, 10, 0))
ck.eq((p.start.hour, p.end.hour, p.end.day), (6, 18, 14), '10 点 → 6~18 点')
p = period.current(sh, at(2026, 11, 14, 20, 0))
ck.eq((p.start.hour, p.end.hour, p.end.day), (18, 6, 15), '20 点 → 18~次日 6 点')
p = period.current(sh, at(2026, 11, 14, 3, 0))
ck.eq((p.start.day, p.start.hour, p.end.day, p.end.hour), (13, 18, 14, 6), '凌晨 3 点 → 前一天 18 点~6 点')
p = period.current(sh, at(2026, 11, 14, 18, 0))
ck.eq((p.start.hour, p.end.hour), (18, 6), '正好 18:00 属于新时段')
ck.eq(period.rfc3339(period.current(sh, at(2026, 11, 14, 10)).end),
      datetime(2026, 11, 14, 18).astimezone().isoformat(timespec='seconds'), 'RFC3339 带服务器本地时区偏移')
ck.eq(period.fmt_clock(period.current(sh, at(2026, 11, 14, 10)).end, at(2026, 11, 14, 10)), '18:00', '当天只写时刻')
ck.eq(period.fmt_clock(period.current(sh, at(2026, 11, 14, 20)).end, at(2026, 11, 14, 20)), '明天 06:00', '次日写明天')
p = period.current({'refresh_hours': [0]}, at(2026, 11, 14, 10))
ck.eq((p.start.day, p.end.day), (14, 15), '只设 0 点即按自然日')
s, e = period.day_range(at(2026, 11, 14, 1))
ck.eq((datetime.fromtimestamp(s).hour, datetime.fromtimestamp(e).day), (0, 15), '今日范围从 0 点到次日 0 点')
ck.eq(period.day_range_of(datetime(2026, 11, 14).date()), (at(2026, 11, 14, 0), at(2026, 11, 15, 0)), '指定日期的范围')
ck.eq(period.last_point({'refresh_hours': [18, 6, 12]}, at(2026, 11, 14, 3)).timestamp(), at(2026, 11, 14, 18), '当天最后一个刷新时刻取最晚的整点')

print('[gameover]')
ordered = [('UA', 30, 5, 3, 1.2345678), ('UB', 10, -5, -3, -0.5), ('UC', 10, 0, 0, 0.0)]
text = _env.gameover_text(ordered, lambda u: 'B' + u, ai=1)
parsed = gameover.parse(text)
ck.check(parsed is not None and parsed.recorded, '识别为写库成功的游戏结束消息')
ck.eq([r.mention for r in parsed.db_rows], ['BUA', 'BUB', 'BUC'], '写库段 @ 顺序')
ck.eq([(r.zero_sum, r.top) for r in parsed.db_rows], [(5, 3), (-5, -3), (0, 0)], '零和 / 头名')
ck.check(abs(parsed.db_rows[0].level - 1.234568) < 1e-9, '等级六位小数')
ck.eq([(pid, m, s) for pid, m, s in parsed.scores], [(0, 'BUA', 30), (1, 'BUB', 10), (2, 'BUC', 10), (3, '', 0)],
      '分数段含机器人玩家')
P = cache.PlayerResult
players = tuple(P(u, s, 1, zs, top, lv) for u, s, zs, top, lv in ordered)
ck.check(gameover.fingerprint_matches(parsed.db_rows, players), '与库内对局逐行比对一致')
ck.check(not gameover.fingerprint_matches(parsed.db_rows, players[::-1]), '顺序不同则不一致')
nr = gameover.parse(_env.gameover_text(ordered, lambda u: u, recorded=False))
ck.check(nr is not None and not nr.recorded and not nr.db_rows, '不记录的对局')
ck.check(gameover.parse('普通聊天') is None, '非游戏结束消息')
tagged = text.replace('<@BUA>', '<qqbot-at-user id="BUA" />')
ck.eq(gameover.parse(tagged).db_rows[0].mention, 'BUA', '官方 qqbot-at-user 标签')
ach = text + '\n\n有用户获得新成就：\n<@BUA>：首胜'
ck.eq(len(gameover.parse(ach).db_rows), 3, '成就段不混入写库段')

print('[房间信息]')
lobby = env.m('listener.lobby')
r = lobby.parse(_env.room_text('数字蜂巢', '2'))
ck.eq((r.game, r.multiple, r.created), ('数字蜂巢', 2, True), '建房消息解析出游戏与倍率')
r = lobby.parse(_env.room_text('LIE', '0（开启计分后为 3）', head='join'))
ck.eq((r.game, r.multiple, r.created), ('LIE', 0, False), '试玩局倍率显示 0；加入消息不算建房')
ck.check(lobby.parse('游戏名称：LIE\n配置信息：默认\n游戏状态：未开始') is None, '房间详情（没有倍率行）不算')
ck.check(lobby.parse('普通聊天') is None, '普通消息')
cfg_g = dict(config.get(), ranking_games=['数字蜂巢', 'LIE'])
kind, warn = lobby.check(lobby.Room('猜拳游戏', 1, True), cfg_g)
ck.check(kind == 'unlisted' and warn.startswith('❌') and warn.endswith('比赛游戏列表：数字蜂巢、LIE'), f'清单外的游戏红叉提醒；没设本周游戏时列比赛游戏（顿号分隔） {warn}')
kind, warn = lobby.check(lobby.Room('lie', 0, True), cfg_g)
ck.check(kind == 'zero' and '无倍率游戏不会被计入排位赛' in warn, f'倍率 0（游戏名忽略大小写）{warn}')
ck.eq(lobby.check(lobby.Room('数字蜂巢', 2, True), cfg_g), ('', ''), '会计入的房间不提醒')
ck.check(lobby.check(lobby.Room('LIE', 1, True), dict(cfg_g, ranking_games=[]))[1].endswith('比赛游戏列表：未设置'), '清单为空')
cfg_w = dict(cfg_g, weekly_games=['数字蜂巢'])
kind, warn = lobby.check(lobby.Room('猜拳游戏', 1, True), cfg_w)
ck.check(kind == 'unlisted' and warn.startswith('❌ 此游戏不在排位赛比赛游戏清单') and warn.endswith('本周游戏：数字蜂巢'), f'非排位赛游戏红叉提醒并列出本周游戏 {warn}')
kind, warn = lobby.check(lobby.Room('LIE', 1, True), cfg_w)
ck.check(kind == 'offweek' and warn.startswith('⚠️ 此游戏不是本周游戏') and warn.endswith('本周游戏：数字蜂巢'), f'非本周游戏警告并列出本周游戏 {warn}')
ck.check(lobby.check(lobby.Room('猜拳游戏', 1, True), dict(cfg_g, weekly_games=['数字蜂巢', 'LIE']))[1].endswith('本周游戏：数字蜂巢、LIE'), '多个本周游戏用顿号分隔')
ck.eq(lobby.check(lobby.Room('lie', 0, True), cfg_w)[0], 'offweek', '先按游戏名称判定：非本周游戏的试玩局也算非本周游戏')
ck.eq(lobby.check(lobby.Room('数字蜂巢', 0, True), cfg_w)[0], 'zero', '本周游戏的试玩局只提醒倍率 0')
ck.eq(lobby.check(lobby.Room('数字蜂巢', 2, True), cfg_w), ('', ''), '本周游戏不提醒')
ck.eq(lobby.BLOCKED, frozenset({'unlisted', 'offweek'}), '排位赛进行中要中断的是清单外与非本周游戏')
ck.eq(lobby.blocked_text(lobby.Room('LIE', 1, True), cfg_w, True), '❌ 排位赛进行中，排位群只能开本周游戏，「LIE」房间已强制中断。本周游戏：数字蜂巢', '中断说明列出本周游戏')
ck.eq(lobby.blocked_text(lobby.Room('猜拳游戏', 1, True), cfg_g, False, '[disabled] 消息 API 已停用'), '❌ 排位赛进行中，排位群只能开比赛游戏，「猜拳游戏」房间中断失败（[disabled] 消息 API 已停用）。比赛游戏列表：数字蜂巢、LIE', '没设本周游戏时只能开比赛游戏；失败写明原因')
r = lobby.parse(_env.room_text('LIE', '2', head='join', who='PB7'))
ck.eq((r.game, r.joined, r.created), ('LIE', 'PB7', False), '加入消息解析出加入的玩家')
ck.eq(lobby.parse(_env.room_text('LIE', '2', head='join').replace('<@SOMEONE>', '<qqbot-at-user id="PB8" />')).joined, 'PB8', '加入消息认官方 @ 标签')
ck.eq(lobby.parse(_env.room_text('LIE')).joined, '', '建房消息没有加入的玩家')
ck.eq(lobby.parse_start(_env.start_text(['PB1', 'PB2', 'PB1'])), ['PB1', 'PB2'], '开局消息解析出全部玩家并去重')
ck.check(lobby.parse_start('游戏开始，您可以使用「帮助」命令（不带\\#号），查看可执行命令') == [], '识别不依赖指令前缀：引擎默认的 # 被 markdown 转义也认得出')
ck.check(lobby.parse_start(_env.room_text('LIE')) is None and lobby.parse_start('普通聊天') is None, '其他消息不是开局')
ck.check(lobby.is_closed(_env.closed_text(['PB1'])) and lobby.is_closed('所有玩家都退出了游戏，游戏解散') and lobby.is_closed('<@PB1>\n全员支持中断游戏，游戏已中断，谢谢大家参与'), '解散 / 中断消息')
ck.check(not lobby.is_closed(_env.start_text(['PB1'])) and not lobby.is_closed(_env.room_text('LIE', head='join')), '开局与加入消息不算解散')

print('[snapshot + cache]')
db = env.lgtbot_db
now = time.time()
_env.insert_match(db, '游戏甲', 'GA1', [('UA', 30, 5, 3, 1.0), ('UB', 20, 0, 0, 0.0), ('UC', 20, 0, 0, 0.0),
                                       ('UD', 5, -2, -3, -1.0), ('UE', 5, -3, 0, -0.5)], ts=now - 100)
_env.insert_match(db, '游戏乙', 'GX', [('UA', 1, 1, 1, 0.1), ('UB', 0, -1, -1, -0.1)], ts=now - 90)
_env.insert_match(db, '游戏乙', None, [('UA', 1, 1, 1, 0.1), ('UB', 0, -1, -1, -0.1)], ts=now - 80)
snap_path = os.path.join(env.sandbox, 'snap.db')
info = snapshot.copy(db, snap_path)
ck.check(os.path.isfile(snap_path) and info['size'] > 0, '复制出副本')
try:
    snapshot.copy(os.path.join(env.sandbox, 'nope.db'), snap_path)
    ck.check(False, '源库不存在应报错')
except snapshot.SnapshotError:
    ck.check(True, '源库不存在报 SnapshotError')
c = cache.load_full(snap_path, frozenset({'GA1'}), tuple(_env.TEST_GAMES))
ck.eq(len(c.matches), 1, '只缓存排位群对局')
ck.eq([p.rank for p in c.matches[0].players], [1, 2, 2, 4, 4], '竞赛排名 1 2 2 4 4')
ck.eq(c.overall['UA'], 3, '全部对局数含非排位群与私信房')
ck.eq((c.max_id, c.total_rows), (3, 3), '最大 id 与行数')
ck.eq(c.players['UA'].firsts, 1, '一位次数')
cache.install(c)
mid, _ = _env.insert_match(db, '游戏甲', 'GA1', [('UA', 9, 1, 1, 0.2), ('UB', 9, 1, 1, 0.2)], ts=now - 10)
snapshot.copy(db, snap_path)
c2, added, rebuilt = cache.load_incremental(snap_path, c)
ck.check(not rebuilt and [m.id for m in added] == [mid], '增量只取新对局')
ck.eq([p.rank for p in c2.matches[-1].players], [1, 1], '并列第一')
ck.eq((c2.players['UA'].total, c.players['UA'].total), (2, 1), '写时复制不改旧缓存')
same, added2, rebuilt2 = cache.load_incremental(snap_path, c2)
ck.check(same is c2 and not added2 and not rebuilt2, '没有新对局时原样返回')
conn = sqlite3.connect(db)
conn.execute('DELETE FROM match WHERE match_id = 2')
conn.commit()
conn.close()
snapshot.copy(db, snap_path)
c3, added3, rebuilt3 = cache.load_incremental(snap_path, c2)
ck.check(rebuilt3 and not added3, '发现删改退回全量重建')
counts = cache.counts_between(c2, now - 200, now + 1)
ck.eq((counts['UA'], counts['UE']), (2, 1), '时段内局数统计')
ck.eq(len(cache.matches_between(c2, now - 50, now + 1)), 1, '按时间筛选对局')

print('[比赛游戏与开始时间]')
fdb = os.path.join(env.sandbox, 'filter.db')
_env.make_lgtbot_db(fdb)
t0 = now - 1000
duo = [('UA', 3, 1, 1, 0.1), ('UB', 1, -1, -1, -0.1)]
_env.insert_match(fdb, '游戏甲', 'GA1', duo, ts=t0)
_env.insert_match(fdb, '游戏丙', 'GA1', duo, ts=t0 + 10)
_env.insert_match(fdb, '游戏甲', 'GA1', duo, ts=t0 + 20, multiple=0)
_env.insert_match(fdb, 'LIE', 'GA1', [('UA', 1, -1, -1, -0.1), ('UB', 3, 1, 1, 0.1)], ts=t0 + 30)
fc = cache.load_full(fdb, frozenset({'GA1'}), ('游戏甲', 'lie'))
ck.eq([m.id for m in fc.matches], [1, 2, 3, 4], '排位群全部对局都缓存（配对用）')
ck.eq([m.id for m in fc.ranked], [1, 4], '只计入比赛游戏且倍率不为 0 的对局，游戏名忽略大小写')
ck.eq((fc.players['UA'].total, fc.players['UA'].firsts), (2, 1), '玩家统计只算计入的对局')
ck.eq(dict(fc.seen_games), {'游戏甲': 2, '游戏丙': 1, 'LIE': 1}, '排位群玩过的游戏含不计入的')
ck.eq(cache.counts_between(fc, 0, now + 1)['UB'], 2, '时段局数只算计入的对局')
_env.insert_match(fdb, '游戏丙', 'GA1', duo, ts=now - 5)
inc, added_f, _ = cache.load_incremental(fdb, fc)
ck.check([m.id for m in added_f] == [5] and [m.id for m in inc.ranked] == [1, 4], '增量新增的清单外对局只进全部对局')
ck.eq([m.id for m in cache.load_full(fdb, frozenset({'GA1'}), ('游戏甲', 'lie'), t0 + 25).ranked], [4], '开始时间之前结束的对局不计入')
ck.eq(cache.load_full(fdb, frozenset({'GA1'})).ranked, [], '没设置比赛游戏时全部不计入')

print('[排位赛总开关]')
season = env.m('season')
RUNTIME = env.m('store.runtime').RUNTIME
RUNTIME.closed_since, RUNTIME.closed_windows = None, []
cfg_off = dict(config.get(), ranked_enabled=False)
cfg_on = dict(cfg_off, ranked_enabled=True)
ck.check(season.reconcile(cfg_off, now=100.0) and RUNTIME.closed_since == 100.0, '关闭时记下起点')
ck.check(not season.reconcile(cfg_off, now=200.0) and season.windows() == ((100.0, math.inf),), '已关闭时不重复记，关闭中的时段止于无穷')
ck.check(season.reconcile(cfg_on, now=300.0) and RUNTIME.closed_since is None and season.windows() == ((100.0, 300.0),), '重新开启时把关闭时段收起来')
RUNTIME.save(force=True)
RUNTIME.closed_windows = []
RUNTIME.load()
ck.eq(RUNTIME.closed_windows, [[100.0, 300.0]], '关闭时段写盘后能读回')
ck.eq([m.id for m in cache.load_full(fdb, frozenset({'GA1'}), ('游戏甲', 'lie'), 0.0, ((t0 - 1, t0 + 1),)).ranked], [4], '排位赛关闭时段里结束的对局不计入')
RUNTIME.closed_windows = []

print('[同对手连战]')
rematch = env.m('quota.rematch')
d0, d1 = period.day_range_of(datetime(2026, 3, 10).date())


def duel_match(mid, ts, *uids, game='游戏甲'):
    return cache.Match(mid, game, '', ts, 'GA1', 1, tuple(cache.PlayerResult(u, 1, 1, 0, 0, 0.0) for u in uids))


ms = [duel_match(1, d0 - 60, 'UA', 'UB'), duel_match(2, d0 + 10, 'UB', 'UA'), duel_match(3, d0 + 20, 'UA'), duel_match(4, d0 + 30, 'UA', 'UB', 'UC'), duel_match(5, d0 + 40, 'UA', 'UC'), duel_match(6, d0 + 50, 'UA', 'UB', game='游戏乙'), duel_match(7, d0 + 60, 'UA', 'UB'), duel_match(8, d0 + 70, 'UA', 'UB'), duel_match(9, d0 + 80, 'UA', 'UB'), duel_match(10, d1 + 10, 'UA', 'UB')]
rc = cache.Cache(ranked=ms, by_id={m.id: m for m in ms})
keep_all = lambda m: True  # noqa: E731


def go_event(*mentions):
    """游戏结束消息里的玩家(@ 的 openid,机器人为空)。"""
    return gameover.GameOverEvent('', '', '', '', gameover.Parsed(True, [(i, u, 0) for i, u in enumerate(mentions)]))


RUNTIME.multi_matches = []
multi = rematch.note_multi(rc, {8: go_event('A', 'B', ''), 9: go_event('A', 'B'), 4: go_event('A', 'B', 'C', '')})
ck.eq((multi, RUNTIME.multi_matches), ({8}, [8]), '游戏结束消息里有电脑的双人对局记下来（三人对局本来就不算，不用记）')
ck.eq(rematch.pair_of(ms[1]), frozenset({'UA', 'UB'}), '双人对局取两名玩家，不分先后')
ck.check(rematch.pair_of(ms[2]) is None and rematch.pair_of(ms[3]) is None and rematch.pair_of(ms[7], multi) is None, '人机局（库里只记一名玩家）、三人局与有电脑参与的局不算双人对局')
ck.eq(rematch.times_today(rc, ms[1], keep_all, multi), 1, '0 点前的同对手对局不算，之后的对局也不算')
ck.eq(rematch.times_today(rc, ms[5], keep_all, multi), 1, '按游戏分开计数：另一个游戏从第 1 局数起')
ck.eq(rematch.times_today(rc, ms[6], keep_all, multi), 2, '同一个游戏当天第 2 局，换对手、多人局与其他游戏不算')
ck.eq(rematch.times_today(rc, ms[8], keep_all, multi), 3, '有电脑参与的那局不计数')
ck.eq(rematch.times_today(rc, ms[6], lambda m: m.id != 2), 1, '只数消耗额度的对局')
ck.eq(rematch.times_today(rc, ms[9], keep_all, multi), 1, '过了 0 点重新计数')
RUNTIME.multi_matches = []

print('[本周游戏自动切换]')
weekly = env.m('quota.weekly')
sun = datetime(2026, 12, 6).date()      # 周日


def at_ts(*a):
    return datetime(*a).timestamp()


def dec(day):
    return period.midnight(datetime(2026, 12, day).date())


ck.eq((weekly.start_date(dict(config.get(), ranked_start='2026-12-06')), weekly.start_date(dict(config.get(), ranked_start='2026-12-06 08:00'))), (sun, sun), '只看开始日期，几点开始都算上那天')
ck.eq((weekly.next_switch(sun, at_ts(2026, 12, 6)), weekly.next_switch(sun, at_ts(2026, 12, 6, 8)), weekly.next_switch(sun, at_ts(2026, 12, 1))), (dec(13), dec(13), dec(13)), '12月6日（周日）0 点或 8 点开始：第一次切换在 12月13日（周日）0 点，开始之前也是这一次')
ck.eq((weekly.last_switch(sun, at_ts(2026, 12, 12, 23, 59)), weekly.last_switch(sun, at_ts(2026, 12, 13))), (None, dec(13)), '到 0 点才算切换')
ck.eq((weekly.next_switch(sun, at_ts(2026, 12, 13)), weekly.last_switch(sun, at_ts(2026, 12, 26, 12))), (dec(20), dec(20)), '之后每 7 天切换一次')
ck.eq(weekly.next_switch(datetime(2026, 12, 5).date(), at_ts(2026, 12, 5, 8)), dec(12), '周六开始就在下周六 0 点切换')
ck.eq(weekly.fmt_switch(dec(13)), '12月13日（周日）00:00', '切换时刻写月日、星期与 0 点')
cfg_wk = dict(config.get(), ranking_games=['数字蜂巢', 'LIE', 'Hex Chess'], ranked_start='2026-12-06 08:00', ranked_enabled=True)
ck.eq(weekly.resolve_games('数字蜂巢 lie、Hex Chess，LIE', cfg_wk), (['数字蜂巢', 'LIE', 'Hex Chess'], 0), '空格 / 顿号 / 逗号分隔，忽略大小写去重，游戏名里的空格不拆开')
ck.eq(weekly.resolve_games('数字蜂巢 未知游戏、另一个', cfg_wk), (['数字蜂巢'], 2), '数出不在比赛游戏清单里的个数')
ck.eq(weekly.notice(cfg_wk, ['数字蜂巢', 'LIE'], dec(13)), '📢 **本周游戏切换公告**\n\n本周（12月13日至12月19日）排位赛游戏：数字蜂巢、LIE。\n下次切换：12月20日（周日）00:00', '切换公告列出本周游戏与下次切换')
ck.eq(weekly.notice(cfg_wk, [], dec(13)).split('\n')[2], '赛事管理员尚未配置本周游戏，请等待后续公告。在此之前可开全部比赛游戏：数字蜂巢、LIE、Hex Chess。', '下周游戏没录入时公告说明尚未配置')
ck.eq(weekly.when(cfg_wk, at_ts(2026, 12, 11, 20)), '将于 12月13日（周日）00:00 自动切换为本周游戏', '下次切换说明')
ck.eq((weekly.when(dict(cfg_wk, ranked_enabled=False), at_ts(2026, 12, 11, 20)), weekly.when(dict(cfg_wk, ranked_start=''))), ('将于 12月13日（周日）00:00 自动切换为本周游戏（排位赛关闭期间不切换）', '未设置排位赛开始时间，暂不会自动切换'), '排位赛关闭或没设开始时间时的说明')

ck.check(os.path.normpath(env.plugin_dir) != os.path.normpath(_env.WORKSPACE)
         or not os.path.exists(os.path.join(env.plugin_dir, 'data')), '工作区没有生成 data/')
ck.done()
