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
ok, errors, _ = config.save({'site_url': 'tiedan.site/pages/match/'})
ck.check(not ok and 'site_url' in errors, '官网网址要带 http(s)://')
ck.eq(config.save({'site_url': ''})[2]['site_url'], '', '官网可以留空')
config.save({'site_url': config.FIELD_MAP['site_url'].default})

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
ck.check(kind == 'unlisted' and warn.startswith('❌') and warn.endswith('比赛游戏列表：数字蜂巢 LIE'), f'清单外的游戏红叉提醒；没设本周游戏时列比赛游戏 {warn}')
kind, warn = lobby.check(lobby.Room('lie', 0, True), cfg_g)
ck.check(kind == 'zero' and '无倍率游戏不会被计入排位赛' in warn, f'倍率 0（游戏名忽略大小写）{warn}')
ck.eq(lobby.check(lobby.Room('数字蜂巢', 2, True), cfg_g), ('', ''), '会计入的房间不提醒')
ck.check(lobby.check(lobby.Room('LIE', 1, True), dict(cfg_g, ranking_games=[]))[1].endswith('比赛游戏列表：未设置'), '清单为空')
cfg_w = dict(cfg_g, weekly_games=['数字蜂巢'])
kind, warn = lobby.check(lobby.Room('猜拳游戏', 1, True), cfg_w)
ck.check(kind == 'unlisted' and warn.startswith('❌ 此游戏不在排位赛比赛游戏清单') and warn.endswith('本周游戏：数字蜂巢'), f'非排位赛游戏红叉提醒并列出本周游戏 {warn}')
kind, warn = lobby.check(lobby.Room('LIE', 1, True), cfg_w)
ck.check(kind == 'offweek' and warn.startswith('⚠️ 此游戏不是本周游戏') and warn.endswith('本周游戏：数字蜂巢'), f'非本周游戏警告并列出本周游戏 {warn}')
ck.eq(lobby.check(lobby.Room('lie', 0, True), cfg_w)[0], 'zero', '倍率 0 优先于非本周游戏')
ck.eq(lobby.check(lobby.Room('数字蜂巢', 2, True), cfg_w), ('', ''), '本周游戏不提醒')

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

ck.check(os.path.normpath(env.plugin_dir) != os.path.normpath(_env.WORKSPACE)
         or not os.path.exists(os.path.join(env.plugin_dir, 'data')), '工作区没有生成 data/')
ck.done()
