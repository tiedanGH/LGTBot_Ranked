"""端到端:钩子监听 → 同步 → 配对学习映射 → 额度用完合并提示 → 入群检查 → 玩家指令 → 房间提醒 → 重启续接。

开局中断、二次开局禁言、刷新 @全体 见 test_guard.py。
"""

import asyncio
import math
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
framework = env.m('framework')
IDMAP = env.m('store.idmap').IDMAP
RECORDS = env.m('quota.records').RECORDS
RUNTIME = env.m('store.runtime').RUNTIME
STATS = env.m('store.stats').STATS
cache_mod = env.m('store.cache')
from core.plugin import decorators  # noqa: E402

GA1, GA2, GX = 'GA1000000000000000000000000000001', 'GA2000000000000000000000000000002', 'GX0000000000000000000000000000009'
GB1, GB2, GBX = 'GB1000000000000000000000000000001', 'GB2000000000000000000000000000002', 'GBX000000000000000000000000000009'
PA = {i: f'PA{i}00000000000000000000000000000{i}' for i in range(1, 10)}
PB = {i: f'PB{i}00000000000000000000000000000{i}' for i in range(1, 10)}
B_OF = {PA[i]: PB[i] for i in PA}

reports = []
_orig_report = framework.report
framework.report = lambda content, **kw: (reports.append(content), _orig_report(content, **kw))
sync.DEBOUNCE = 0.05
sync.RETRY_DELAY = 0.05
env.m('quota.atall').POLL = 3600      # 刷新 @全体 的后台检查不在用例中途触发
env.m('quota.weekly').POLL = 3600     # 本周游戏自动切换同样不在用例中途触发

_env.write_config(env, ranking_groups=[GA1, GA2])
_env.make_framework_db(env.fw_db,
                       users={PA[1]: '玩家一', PA[2]: '玩家二', PA[3]: '玩家三', PA[4]: '玩家四'},
                       groups={GA1: '排位一群', GA2: '排位二群'},
                       members={GA1: [PA[1], PA[2], PA[3], PA[4]], GA2: [PA[2], PA[3]]})
sender = env.bot_b.sender
sender.members = {GB1: {PB[1]: 'member', PB[2]: 'member', PB[3]: 'member'}, GB2: {PB[2]: 'member', PB[9]: 'member'}}
sender.unions = {PB[9]: PA[9]}

cfg = config.get()
p = period.current(cfg)
base = max(p.start_ts + 5, time.time() - 600)
_env.insert_match(env.lgtbot_db, '游戏乙', GA1, [(PA[5], 9, 7, 7, 0.7), (PA[6], 1, -7, -7, -0.7)], ts=period.day_range()[0] - 60)      # 昨天的对局(连战提醒不算);和真库一样越早的对局 id 越小
for k in range(4):
    _env.insert_match(env.lgtbot_db, '游戏甲', GA1, [(PA[1], 10 + k, 1, 1, 0.1), (PA[3], 5, -1, -1, -0.1)], ts=base + k)
_env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(PA[2], 3, 0, 0, 0.0), (PA[3], 3, 0, 0, 0.0)], ts=base + 5)
_env.insert_match(env.lgtbot_db, '游戏乙', GX, [(PA[2], 3, 0, 0, 0.0), (PA[4], 1, 0, 0, 0.0)], ts=base + 6)


async def wait_sync(prev_ts, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        await asyncio.sleep(0.05)
        last = RUNTIME.last_sync or {}
        if last.get('ts', 0) > prev_ts and not sync.SYNC.running and not sync.SYNC._handle:
            return last
    return RUNTIME.last_sync or {}


async def feed(ev):
    out = await env.hooks.pipeline('before_event', ev)
    ck.check(out is ev, 'before_event 钩子原样返回事件')


def gameover_event(ordered, b_gid, union_group, msg_id, mention_map=None, recorded=True, author=_env.LGTBOT_IN_B, ai=0):
    mm = mention_map or B_OF
    text = _env.gameover_text(ordered, lambda u: mm.get(u, u), recorded=recorded, ai=ai)
    mentions = [{'id': mm.get(u, u), 'member_openid': mm.get(u, u), 'bot': False, 'member_role': 'member',
                 'username': 'x', 'scope': 'single'} for u, *_ in ordered]
    return _env.group_msg(env, b_gid=b_gid, union_group=union_group, author_id=author, bot=True,
                          username='LGTBot', content=text, mentions=mentions, msg_id=msg_id)


async def main():
    t0 = time.time()
    await lifecycle.start()
    last = await wait_sync(t0)
    print('[启动与基线]')
    ck.eq(last.get('error'), '', f'首次同步成功 {last}')
    ck.eq(RUNTIME.last_processed, 7, '首次运行以最大对局 id 为基线')
    ck.eq(len(sender.mutes), 0, '基线不追溯禁言')
    ck.check(env.hooks.has('before_event'), '已挂 before_event 钩子')

    print('[映射学习]')
    await feed(_env.group_msg(env, b_gid=GB2, union_group=GA2, author_id=PB[2], union=PA[2], content='来一把'))
    ck.eq(IDMAP.group_of(B, GA2), GB2, '从 union_group_openid 学到群映射')
    ck.eq(IDMAP.member_of(B, PA[2]), PB[2], '从 author.union_openid 学到玩家映射')
    other_bot = _env.event({'op': 0, 't': 'GROUP_MESSAGE_CREATE', 'id': 'x', 'd': {
        'author': {'id': 'ZZ', 'member_openid': 'ZZ', 'union_openid': 'UZ'}, 'group_openid': 'GZ', 'content': 'hi',
        'union_group_openid': 'UGZ', 'id': 'm1'}}, appid=_env.APPID_A)
    await feed(other_bot)
    ck.eq(IDMAP.group_of(_env.APPID_A, 'UGZ'), '', '不学习未绑定机器人的事件')
    weird = _env.event({'op': 0, 't': 'GROUP_MESSAGE_CREATE', 'id': 'x', 'd': {'author': None, 'content': None}})
    await feed(weird)

    print('[游戏结束 → 同步 → 额度提示]')
    mid, ordered = _env.insert_match(env.lgtbot_db, '游戏甲', GA1, [(PA[1], 30, 5, 3, 1.25), (PA[2], 10, -5, -3, -1.25)],
                                     ts=time.time())
    prev = RUNTIME.last_sync.get('ts', 0)
    await feed(gameover_event(ordered, GB1, GA1, 'MSG-GO-1'))
    last = await wait_sync(prev)
    ck.eq((last.get('error'), last.get('new')), ('', 1), f'同步拿到新对局 {last}')
    ck.eq(IDMAP.member_of(B, PA[1]), PB[1], '按写库段顺序学到只点按钮参赛的玩家')
    ck.eq(IDMAP.group_of(B, GA1), GB1, '游戏结束消息带来群映射')
    ck.eq((len(sender.mute_calls), len(sender.member_queries)), (0, 0), '额度用完不禁言，也不查成员')
    ck.check(PA[1] in RECORDS.capped and not RECORDS.capped[PA[1]]['groups'], '记下本时段用完额度，没有禁言结果')
    ck.check(PA[2] not in RECORDS.capped, '未达上限的玩家不记录')
    ck.eq(len(sender.sent), 1, '合并成一条提示')
    note = sender.sent[0] if sender.sent else {}
    ck.eq((note.get('group'), note.get('msg_id')), (GB1, 'MSG-GO-1'), '提示回复到游戏结束消息')
    content = note.get('content') or ''
    ck.check(content.startswith('⏳ **排位额度已用完**') and f'<@{PB[1]}> 本时段排位已达 5 局上限，请在 ' in content and '禁言' not in content, f'提示内容 {note}')
    ck.check('强制中断' not in content, '额度用完提示不提中断')
    ck.check(f'<@{PB[2]}>' not in content, '未达上限的玩家不出现在提示里')
    ck.eq(note.get('buttons'), [[{'text': '🏆 排位赛数据查询', 'link': config.get()['site_url']}]], '额度用完提示附排位赛官网按钮')
    ck.check(not any(s['content'].startswith('⚔️') for s in sender.sent), '两人今天第一次对战不发连战提醒')
    ck.eq(STATS.get('mutes'), 0, '没有禁言')

    print('[监听过滤]')
    before = len(sender.sent), STATS.get('gameovers')
    await feed(gameover_event(ordered, GBX, 'UNKNOWN_GROUP_X', 'MSG-X'))
    await feed(gameover_event(ordered, GB1, GA1, 'MSG-Y', author='SOME_OTHER_BOT'))
    await feed(gameover_event(ordered, GB1, GA1, 'MSG-Z', recorded=False))
    await asyncio.sleep(0.3)
    ck.eq(STATS.get('gameovers'), before[1] + 1, '非排位群 / 其他机器人不计，不记录的对局只计数')
    ck.eq(len(sender.sent), before[0], '以上都不触发提示')

    print('[入群检查]')
    sender.members[GB2][PB[1]] = sender.members[GB2][PB[3]] = 'member'     # 入群后平台上就有这两个成员
    n_replies = len(sender.replies)
    join = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:abc',
                       'd': {'group_openid': GB2, 'member_openid': PB[1], 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join, None)
    ck.eq((len(sender.mute_calls), len(sender.replies)), (0, n_replies), '额度用完但没判禁言的玩家入群不禁言、不提示')
    join2 = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:def',
                        'd': {'group_openid': GB2, 'member_openid': PB[3], 'union_openid': PA[3], 'timestamp': 1}},
                       sender=sender)
    await commands.on_member_add(join2, None)
    ck.eq(IDMAP.member_of(B, PA[3]), PB[3], '入群事件的 union_openid 学进映射')
    join3 = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:ghi',
                        'd': {'group_openid': GB2, 'member_openid': PB[9], 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join3, None)
    ck.eq(IDMAP.member_of(B, PA[9]), PB[9], '没有 union 时用成员接口补查')
    n_q = len(sender.member_queries)
    join4 = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:jkl',
                        'd': {'group_openid': GBX, 'member_openid': 'PBX_UNKNOWN', 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join4, None)
    ck.eq((len(sender.member_queries), len(sender.mute_calls)), (n_q, 0), '非排位群入群不处理')

    print('[玩家指令]')
    entry = next(h for h in decorators._pending_handlers if h['func'] is commands.my_rank)

    def triggers(text):
        # 同框架分发：先按原文匹配，不中再去掉或补上开头的 / 重试一次
        alt = text[1:] if text[:1] == '/' else '/' + text
        return bool(entry['compiled'].search(text) or entry['compiled'].search(alt))

    ck.check(triggers('/排位') and triggers('排位'), '「/排位」触发查询')
    ck.check(not any(triggers(t) for t in ('我的排位', '排位信息', '排位额度', '排位赛', '/排位 1')), '只认「/排位」，旧别名与其他文本不触发')
    cmd = _env.group_msg(env, b_gid=GB1, union_group=GA1, author_id=PB[1], union=PA[1], content='/排位', et='GROUP_AT_MESSAGE_CREATE')
    await commands.my_rank(cmd, None)
    reply = sender.replies[-1]['content']
    ck.check('排位对局：共 5 局' in reply and '额度已用完' in reply and '一位次数：5 次，一位率 100.0%' in reply,
             f'个人数据 {reply!r}')
    ck.check(f'<@{PB[1]}>' in reply, '群里回复 @ 本人')
    site = config.get()['site_url']
    ck.eq(site, 'https://tiedan.site/pages/match/2026/lgtbot-s0/', '官网默认指向本赛季页面')
    ck.eq(sender.replies[-1]['buttons'], [[{'text': '🏆 排位赛数据查询', 'link': site}]], '回复下方附排位赛数据查询按钮，跳转官网')
    lines = reply.split('\n')
    i = next((k for k, ln in enumerate(lines) if ln.startswith('本时段：')), -1)
    ck.check(0 <= i < len(lines) - 1 and '刷新' not in lines[i] and lines[i + 1].startswith('下次刷新：'), f'下次刷新时间单独一行，放在本时段后面 {lines}')
    ck.check('全部对局' not in commands.render_profile(PA[2]), '只显示排位总局数，不显示含非排位群的全部对局')
    cmd2 = _env.group_msg(env, b_gid=GB1, union_group=GA1, author_id='NOBODY', union='', content='/排位')
    await commands.my_rank(cmd2, None)
    ck.check('未能识别你的身份' in sender.replies[-1]['content'], '没有 union 也没映射时说明原因')
    cmd3 = _env.group_msg(env, b_gid=GB1, union_group=GA1, author_id=PB[4], union=PA[4], content='/排位')
    await commands.my_rank(cmd3, None)
    ck.check('还没有排位对局记录' in sender.replies[-1]['content'], '没打过排位的玩家')
    ck.check(sender.replies[-1]['content'].split('\n')[-1].startswith('下次刷新：'), '没打过排位时也单独一行写下次刷新')
    config.save({'site_url': ''})
    await commands.my_rank(cmd3, None)
    ck.eq(sender.replies[-1]['buttons'], None, '官网留空时不附按钮')
    config.save({'site_url': site})

    print('[房间提醒]')

    def room_event(text, msg_id, b_gid=GB1, union_group=GA1, author=_env.LGTBOT_IN_B):
        return _env.group_msg(env, b_gid=b_gid, union_group=union_group, author_id=author, bot=True, username='LGTBot', content=text, msg_id=msg_id)

    n_sent = len(sender.sent)
    rooms = [(_env.room_text('游戏丙'), 'MSG-R1'),                          # 清单外的游戏建房 → 提醒
             (_env.room_text('游戏丙', head='join'), 'MSG-R2'),             # 同一房间有人加入 → 不再提醒
             (_env.room_text('游戏甲', '0（开启计分后为 2）'), 'MSG-R3'),    # 新房间倍率 0 → 提醒
             (_env.room_text('游戏甲', '2', head='set'), 'MSG-R4'),         # 改设置后有倍率 → 不提醒
             (_env.room_text('游戏甲', '0', head='set'), 'MSG-R5'),         # 又改回 0 → 再提醒
             (_env.room_text('游戏乙'), 'MSG-R6')]                          # 会计入的游戏 → 不提醒
    for text, msg_id in rooms:
        await feed(room_event(text, msg_id))
    await feed(room_event(_env.room_text('游戏丙'), 'MSG-R7', b_gid=GBX, union_group='UNKNOWN_GROUP_X'))
    await feed(room_event(_env.room_text('游戏丙'), 'MSG-R8', author='SOME_OTHER_BOT'))
    await asyncio.sleep(0.1)
    warns = sender.sent[n_sent:]
    ck.eq([(w['group'], w['msg_id']) for w in warns], [(GB1, 'MSG-R1'), (GB1, 'MSG-R3'), (GB1, 'MSG-R5')], '只在开局与倍率变成 0 时提醒，回复到 LGTBot 的消息')
    ck.check(warns and warns[0]['content'].startswith('❌ 此游戏不在排位赛比赛游戏清单') and warns[0]['content'].endswith('比赛游戏列表：游戏甲、游戏乙'), f'清单外红叉提醒，没设本周游戏时列比赛游戏 {warns[:1]}')
    ck.check(len(warns) > 1 and '无倍率游戏不会被计入排位赛' in warns[1]['content'], '倍率 0 提醒')
    ck.eq(STATS.get('game_warnings'), 3, '房间提醒计数')

    print('[没配上的游戏结束消息]')
    bogus = [(PA[3], 99, 9, 9, 9.0), (PA[4], 1, -9, -9, -9.0)]
    prev = RUNTIME.last_sync.get('ts', 0)
    await feed(gameover_event(bogus, GB1, GA1, 'MSG-BOGUS'))
    for _ in range(60):
        await asyncio.sleep(0.05)
        if not sync.SYNC.pending and not sync.SYNC.running and not sync.SYNC._handle:
            break
    ck.eq(sync.SYNC.pending, 0, '重试几次后放弃')
    ck.check(all(s['msg_id'] != 'MSG-BOGUS' for s in sender.sent), '配不上的消息不发提示')

    print('[比赛游戏过滤与补算]')

    async def reconfigure(**values):
        old = config.get()
        config.save(values)
        prev_ts = RUNTIME.last_sync.get('ts', 0)
        await lifecycle.apply_config(old, config.get())
        return await wait_sync(prev_ts)

    n_sent, n_mutes = len(sender.sent), len(sender.mutes)
    mid3, ordered3 = _env.insert_match(env.lgtbot_db, '游戏丙', GA1, [(PA[4], 7, 3, 3, 0.7), (PA[3], 1, -3, -3, -0.7)], ts=time.time())
    prev = RUNTIME.last_sync.get('ts', 0)
    await feed(gameover_event(ordered3, GB1, GA1, 'MSG-GO-3'))
    last = await wait_sync(prev)
    ck.eq((last.get('error'), last.get('new')), ('', 1), f'清单外的对局照常同步 {last}')
    c = cache_mod.current()
    ck.check(mid3 in c.by_id and mid3 not in {m.id for m in c.ranked}, '清单外的对局不计入排位')
    ck.eq(enforcer.quota_of(PA[4])['count'], 0, '清单外的对局不消耗额度')
    ck.eq((len(sender.sent), len(sender.mutes)), (n_sent, n_mutes), '不触发禁言与提示')
    last = await reconfigure(ranking_games=_env.TEST_GAMES + ['游戏丙'])
    ck.check(last.get('full') and mid3 in {m.id for m in cache_mod.current().ranked}, f'加进比赛游戏后重建缓存，之前的对局补算进来 {last}')
    ck.eq(enforcer.quota_of(PA[4])['count'], 1, '补算的对局计入额度')
    ck.eq((len(sender.sent), len(sender.mutes)), (n_sent, n_mutes), '补算不自动补禁')
    await reconfigure(ranked_start=(datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d'))
    ck.eq((len(cache_mod.current().ranked), enforcer.quota_of(PA[1])['count']), (0, 0), '开始时间之前结束的对局都不计入')
    ck.check('还没有排位对局记录' in commands.render_profile(PA[1]), '玩家指令同样只算开始时间之后的对局')
    await reconfigure(ranked_start='')
    ck.eq(enforcer.quota_of(PA[1])['count'], 5, '清空开始时间后恢复统计')

    print('[本周游戏]')
    config.save({'weekly_games': ['游戏乙']})
    ck.eq((enforcer.quota_of(PA[1])['count'], enforcer.quota_of(PA[2])['count']), (0, 1), '只有本周游戏消耗额度')
    profile = commands.render_profile(PA[1])
    ck.check('排位对局：共 5 局' in profile and '本时段：0 / 5 局' in profile, f'非本周游戏照常计入排位统计，但不占本时段额度 {profile!r}')
    ck.check(any(m.game == '游戏甲' for m in cache_mod.current().ranked), '非本周游戏的对局仍是排位对局（API 照常返回）')
    res = await enforcer.enforce_period()
    ck.check(res['ok'] and '判禁言 0 人' in res['msg'], f'补禁只看已判禁言的玩家 {res}')
    n_sent = len(sender.sent)
    for text, msg_id in ((_env.room_text('游戏甲'), 'MSG-W1'), (_env.room_text('游戏丁'), 'MSG-W2'), (_env.room_text('游戏乙'), 'MSG-W3')):
        await feed(room_event(text, msg_id))
    await asyncio.sleep(0.1)
    warns = sender.sent[n_sent:]
    ck.eq([w['msg_id'] for w in warns], ['MSG-W1', 'MSG-W2'], '非本周游戏与非排位赛游戏分别提醒，本周游戏不提醒')
    ck.check(len(warns) == 2 and warns[0]['content'].startswith('⚠️ 此游戏不是本周游戏') and warns[0]['content'].endswith('本周游戏：游戏乙'), f'非本周游戏警告并列出本周游戏 {warns[:1]}')
    ck.check(len(warns) == 2 and warns[1]['content'].startswith('❌') and warns[1]['content'].endswith('本周游戏：游戏乙'), f'非排位赛游戏红叉提醒并列出本周游戏 {warns[1:]}')
    config.save({'weekly_games': []})

    print('[多人同时用完额度]')
    config.save({'period_limit': 1})
    mid2, ordered2 = _env.insert_match(env.lgtbot_db, '游戏丙', GA1, [(PA[3], 8, 2, 2, 0.5), (PA[4], 2, -2, -2, -0.5)],
                                       ts=time.time())
    prev, n_sent = RUNTIME.last_sync.get('ts', 0), len(sender.sent)
    await feed(gameover_event(ordered2, GB1, GA1, 'MSG-GO-2'))
    await wait_sync(prev)
    notes = sender.sent[n_sent:]
    ck.eq([s['msg_id'] for s in notes], ['MSG-GO-2', 'MSG-GO-2'], '额度提示与连战提醒都回复到这局的游戏结束消息')
    content = notes[0]['content'] if notes else ''
    ck.check(f'<@{PB[3]}> <@{PB[4]}> 本时段排位已达 1 局上限' in content, f'同一局多人用完额度合并成一行 {content!r}')
    ck.eq(notes[1]['content'] if len(notes) > 1 else '', f'⚔️ **同对手连战提醒**\n\n<@{PB[3]}> <@{PB[4]}> 今日双方在「游戏丙」已对战 2 场，第 3 把后排位赛分数会开始递减。', '补算进排位的那局也算今天的对战；先发额度提示再发连战提醒')
    ck.eq(len(sender.mute_calls), 0, '仍然不禁言')

    print('[同对手连战提醒]')
    config.save({'period_limit': 50})
    site_btn = [[{'text': '🏆 排位赛数据查询', 'link': config.get()['site_url']}]]
    ck.check(any(m.ts < period.day_range()[0] and {x.uid for x in m.players} == {PA[5], PA[6]} for m in cache_mod.current().ranked), '两人 0 点前的对局在排位缓存里')

    async def finish(game, players, msg_id, b_gid=GB1, a_gid=GA1, ai=0):
        """在排位群结束一局(写库 + 游戏结束消息,ai 个电脑只出现在消息里),返回回复到这条消息的提示。"""
        _mid, ordered_ = _env.insert_match(env.lgtbot_db, game, a_gid, players, ts=time.time())
        prev_ts, n = RUNTIME.last_sync.get('ts', 0), len(sender.sent)
        await feed(gameover_event(ordered_, b_gid, a_gid, msg_id, ai=ai))
        await wait_sync(prev_ts)
        return [s for s in sender.sent[n:] if s['msg_id'] == msg_id]

    def duel(w, l, s=1):
        return [(PA[w], 9, s, s, 0.1 * s), (PA[l], 1, -s, -s, -0.1 * s)]

    def rematch_text(a, b, game, n):
        return f'⚔️ **同对手连战提醒**\n\n<@{PB[a]}> <@{PB[b]}> 今日双方在「{game}」已对战 {n} 场，第 3 把后排位赛分数会开始递减。'

    ck.eq(await finish('游戏乙', duel(5, 6), 'MSG-RM-1'), [], '两人今天第一场不提醒（0 点前的对局不算）')
    ck.eq(await finish('游戏甲', duel(6, 5), 'MSG-RM-2'), [], '换了游戏，这个游戏今天的第一场不提醒')
    ck.eq(await finish('游戏乙', [(PA[5], 9, 2, 2, 0.2), (PA[6], 5, 0, 0, 0.0), (PA[7], 1, -2, -2, -0.2)], 'MSG-RM-3'), [], '三人对局不提醒')
    notes = await finish('游戏乙', duel(5, 6, 2), 'MSG-RM-4', b_gid=GB2, a_gid=GA2)
    ck.eq([(s['group'], s['content'], s['buttons']) for s in notes], [(GB2, rematch_text(5, 6, '游戏乙', 2), site_btn)], '同一个游戏第二场：回复游戏结束消息，@ 双方提醒在这个游戏已对战场数与分数递减，附官网按钮；全部排位群合计，三人对局与其他游戏不算')
    notes = await finish('游戏甲', duel(5, 6, 3), 'MSG-RM-5')
    ck.eq([s['content'] for s in notes], [rematch_text(5, 6, '游戏甲', 2)], '另一个游戏同样打到第二场才提醒')
    ck.eq(await finish('游戏乙', duel(5, 7, 4), 'MSG-RM-6'), [], '换了对手重新计数')
    ck.eq(await finish('游戏乙', duel(5, 6, 5), 'MSG-RM-7', ai=1), [], '有电脑参与的多人对局（库里只记两名真人）不提醒')
    ck.eq(RUNTIME.multi_matches[-1:], [cache_mod.current().max_id], '记下有电脑参与的对局')
    config.save({'weekly_games': ['游戏乙']})
    ck.eq(await finish('游戏甲', duel(5, 6, 6), 'MSG-RM-8'), [], '设了本周游戏时非本周游戏的对局不提醒')
    notes = await finish('游戏乙', duel(6, 5, 8), 'MSG-RM-9')
    ck.eq([s['content'] for s in notes], [rematch_text(6, 5, '游戏乙', 3)], '设了本周游戏时只数本周游戏的对局；有电脑参与的那局不计数')
    config.save({'weekly_games': [], 'site_url': ''})
    notes = await finish('游戏乙', duel(5, 6, 9), 'MSG-RM-10')
    ck.eq([(s['content'], s['buttons']) for s in notes], [(rematch_text(5, 6, '游戏乙', 4), None)], '官网留空时不附按钮')
    config.save({'site_url': site_btn[0][0]['link']})
    ck.eq(STATS.get('rematch_notices'), 5, '连战提醒计数')

    print('[面板动作]')
    res = await enforcer.enforce_period()
    ck.check(res['ok'] and '判禁言 0 人，补做禁言 0 次' in res['msg'], f'没有判禁言的玩家时补禁什么也不做 {res}')

    print('[排位赛总开关]')
    n_sent, n_mutes, n_go = len(sender.sent), len(sender.mutes), STATS.get('gameovers')
    t_off = time.time()
    last = await reconfigure(ranked_enabled=False)
    ck.check(RUNTIME.closed_since is not None and abs(RUNTIME.closed_since - t_off) < 5 and last.get('full'), f'关闭时记下结束时刻并重建缓存 {last}')
    ts5 = math.ceil(RUNTIME.closed_since)   # 结束时间按整秒写库:取关闭后的第一个整秒,保证落在关闭时段里
    mid5, ordered5 = _env.insert_match(env.lgtbot_db, '游戏甲', GA1, [(PA[2], 9, 1, 1, 0.1), (PA[1], 1, -1, -1, -0.1)], ts=ts5)
    await feed(gameover_event(ordered5, GB1, GA1, 'MSG-GO-OFF'))
    await feed(room_event(_env.room_text('游戏丁'), 'MSG-R-OFF'))
    await asyncio.sleep(0.3)
    ck.eq((STATS.get('gameovers'), len(sender.sent)), (n_go, n_sent), '关闭后不处理游戏结束消息，也不发房间提醒')
    await sync.SYNC.run('manual')
    c = cache_mod.current()
    ck.check(mid5 in c.by_id and mid5 not in {m.id for m in c.ranked}, '关闭后结束的对局不计入，手动同步也一样')
    await commands.my_rank(_env.group_msg(env, b_gid=GB1, union_group=GA1, author_id=PB[1], union=PA[1], content='/排位'), None)
    reply = sender.replies[-1]['content']
    end = datetime.fromtimestamp(RUNTIME.closed_since).strftime('%Y-%m-%d %H:%M')
    ck.check(f'排位赛已结束，结束时间：{end}' in reply and '排位对局：共 5 局' in reply and '一位次数：5 次，一位率 100.0%' in reply, f'排位指令回复排位赛已结束、结束时间与结束前的数据 {reply!r}')
    ck.check(not any(k in reply for k in ('本时段', '今日对局', '下次刷新')), '结束后不再显示额度与今日对局')
    await commands.my_rank(_env.group_msg(env, b_gid=GB1, union_group=GA1, author_id=PB[9], union=PA[9], content='/排位'), None)
    ck.check(sender.replies[-1]['content'].endswith(f'排位赛已结束，结束时间：{end}\n没有排位对局记录。'), f'没有记录的玩家也给结束时间 {sender.replies[-1]["content"]!r}')
    res = await enforcer.enforce_period()
    ck.check(not res['ok'] and '已关闭' in res['msg'], f'关闭后不补禁 {res}')
    join_off = _env.event({'op': 0, 't': 'GROUP_MEMBER_ADD', 'id': 'GROUP_MEMBER_ADD:off', 'd': {'group_openid': GB2, 'member_openid': PB[1], 'union_openid': PA[1], 'timestamp': 1}}, sender=sender)
    await commands.on_member_add(join_off, None)
    ck.eq(len(sender.mutes), n_mutes, '关闭后入群不检查也不禁言')
    ov = env.m('webui.pages.overview').data()
    ck.check(ov['checks'][0]['title'] == '排位赛' and ov['checks'][0]['level'] == 'warn', '概览最上面提示排位赛已关闭')
    await asyncio.sleep(max(0.0, ts5 + 0.05 - time.time()))
    await reconfigure(ranked_enabled=True)
    w = RUNTIME.closed_windows[-1] if RUNTIME.closed_windows else [0, 0]
    ck.check(RUNTIME.closed_since is None and w[0] <= cache_mod.current().by_id[mid5].ts < w[1], f'重新开启时把关闭时段收起来 {RUNTIME.closed_windows}')
    ck.check(mid5 not in {m.id for m in cache_mod.current().ranked}, '关闭期间的对局重新开启后也不补算')
    ck.eq((len(sender.sent), len(sender.mutes)), (n_sent, n_mutes), '重新开启不会因为关闭期间的对局补禁或提醒')
    await asyncio.sleep(max(0.0, math.ceil(w[1]) - time.time() + 0.01))   # 后面的对局按整秒写库,跨过重新开启那一秒再继续

    print('[重启续接]')
    await lifecycle.stop()
    ck.check(not env.hooks.has('before_event'), '卸载时摘掉钩子')
    config.save({'period_limit': 5})
    for k in range(3):
        _env.insert_match(env.lgtbot_db, '游戏乙', GA2, [(PA[2], 6, 1, 1, 0.3), (PA[3], 1, -1, -1, -0.3)],
                          ts=time.time() + k * 0.01)
    IDMAP.users.clear()
    RECORDS.capped.clear()
    n_sent = len(sender.sent)
    t1 = time.time()
    await lifecycle.start()
    last = await wait_sync(t1)
    ck.eq(last.get('new'), 3, f'补检停机期间结束的对局 {last}')
    ck.eq(IDMAP.member_of(B, PA[1]), PB[1], '映射从磁盘恢复')
    ck.check(PA[1] in RECORDS.capped, '达上限记录从磁盘恢复')
    ck.check(PA[2] in RECORDS.capped and RECORDS.capped[PA[2]]['source'] == 'catchup', '停机期间用完额度的玩家记入本时段，来源记为补检')
    ck.eq((len(sender.sent), len(sender.mute_calls)), (n_sent, 0), '补检没有游戏结束消息可回复：不发提示，也不禁言')
    await lifecycle.stop()

    print('[成员接口无权限]')
    sender.member_api_error = {'err_code': 40012010, 'message': '应用无接口访问权限'}
    enforcer._member_api_off.clear()
    n_q, n_r = len(sender.member_queries), len(reports)
    sender.records[GB1] = {'users': [{'userid': PB[4], 'member_role': 'member'}]}
    sender.members[GB1][PB[4]] = 'member'
    r = (await enforcer.mute_in_group(env.bot_b, B, [PA[4]], GA1, source='manual'))[PA[4]]
    ck.check(r['status'] == 'muted' and '本插件机器人的主框架成员记录' in r['msg'], f'成员接口无权限时按本插件机器人的群成员记录判断 {r}')
    ck.check(enforcer.member_api_denied(B) and len(sender.member_queries) == n_q + 1, '记住成员接口无权限')
    ck.eq(enforcer._member_api_off[B], period.day_range()[1], '无权限当天不再调用，次日 0 点后再试')
    r = (await enforcer.mute_in_group(env.bot_b, B, [PA[3]], GA2, source='manual'))[PA[3]]
    ck.check(r['status'] == 'muted' and 'LGTBot 机器人的主框架成员记录' in r['msg'], f'也查 LGTBot 机器人库里的排位群成员 {r}')
    r = (await enforcer.mute_in_group(env.bot_b, B, [PA[9]], GA2, source='manual'))[PA[9]]
    ck.check(r['status'] == 'muted' and '直接尝试禁言' in r['msg'], f'记录里都没有时直接尝试禁言 {r}')
    r = (await enforcer.mute_in_group(env.bot_b, B, [PA[4]], GA2, source='manual'))[PA[4]]
    ck.check(r['status'] == 'not_member' and '直接尝试禁言' in r['msg'] and '禁言接口返回' in r['msg'], f'直接尝试失败按不在群内记录 {r}')
    ck.eq((len(sender.member_queries), len(reports)), (n_q + 1, n_r), '无权限期间不再调成员接口，直接尝试失败也不上报')
    ov = env.m('webui.pages.overview').data()
    ck.check(any(c['title'] == '群成员接口' and c['level'] == 'warn' for c in ov['checks']), '概览提示成员接口无权限')
    sender.member_api_error = None
    enforcer._member_api_off.clear()


asyncio.run(main())
ck.done()
