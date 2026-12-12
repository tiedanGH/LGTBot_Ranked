"""玩家指令「/排位」、赛事管理员指令「/下周游戏」与入群事件检查。

都是普通 @handler,受框架的插件机器人绑定约束,只在本插件机器人上生效。

玩家身份:事件里的 openid 是本插件机器人视角的,与 lgtbot.db 对不上;这里一律取原始事件里的
``author.union_openid``(= LGTBot 视角的 openid)。主框架开了 use_union_id_for_group 时 event.user_id
已被换成 union_openid,读原始字段两种情况都正确。没有 union_openid 时再查已学到的映射。
"""

from __future__ import annotations

from core.plugin.decorators import handler

from . import config, framework, season
from .quota import enforcer, weekly
from .quota import period as period_mod
from .store import cache as cache_mod
from .store.idmap import IDMAP
from .store.stats import STATS


def _identity(event) -> tuple[str, str]:
    """返回 (LGTBot 视角 openid, 本插件机器人视角 openid)。"""
    author = event.get('d/author') if hasattr(event, 'get') else None
    author = author if isinstance(author, dict) else {}
    local = str(author.get('member_openid') or author.get('user_openid') or author.get('id')
                or getattr(event, 'raw_user_id', '') or event.user_id or '')
    union = str(author.get('union_openid') or '')
    if union and local:
        IDMAP.learn_user(event.appid, local, union)
    return union or IDMAP.union_of_member(event.appid, local), local


def render_profile(uid: str, *, mention: str = '') -> str:
    cfg = config.get()
    c = cache_mod.current()
    agg = c.players.get(uid)
    title = f'📊 **排位数据**{" · " + mention if mention else ""}'
    if not season.is_open(cfg):
        # 排位赛已结束:只给结束时间与结束前的对局、一位数据(缓存停在关闭那一刻),不再显示额度
        lines = [title, '', season.ended_text()]
        if agg is None or not agg.total:
            lines.append('没有排位对局记录。')
        else:
            lines += [f'排位对局：共 {agg.total} 局', f'一位次数：{agg.firsts} 次，一位率 {agg.firsts * 100.0 / agg.total:.1f}%']
        return '\n'.join(lines)
    q = enforcer.quota_of(uid, cfg)
    day_start, day_end = period_mod.day_range()
    today = sum(1 for m in cache_mod.iter_since(c, day_start) if m.ts < day_end and any(x.uid == uid for x in m.players))
    refresh = f'下次刷新：{period_mod.fmt_clock(q["period"].end)}'
    if agg is None or not agg.total:
        return '\n'.join([title, '', '还没有排位对局记录。', f'本时段额度：{q["remaining"]} / {q["limit"]} 局', refresh])
    rate = agg.firsts * 100.0 / agg.total
    if q['capped']:
        quota_line = f'本时段：{q["count"]} / {q["limit"]} 局，额度已用完'
    else:
        quota_line = f'本时段：{q["count"]} / {q["limit"]} 局，剩余 {q["remaining"]} 局'
    lines = [
        title, '',
        f'排位对局：共 {agg.total} 局',
        f'今日对局：{today} 局',
        quota_line,
        refresh,
        f'一位次数：{agg.firsts} 次，一位率 {rate:.1f}%',
    ]
    return '\n'.join(lines)


# 框架先按原文匹配，不中再去掉或补上开头的 / 重试一次，所以只写「排位」，「/排位」同样触发
@handler(r'^排位$', name='排位', desc='查看自己的排位总对局、今日对局、本时段剩余额度与一位率')
async def my_rank(event, match):
    STATS.incr('commands')
    buttons = enforcer.site_buttons()
    uid, local = _identity(event)
    if not uid:
        await event.reply(season.ended_text() if not season.is_open() else '未能识别你的身份：本机器人需要开通 union_openid 权限才能对应 LGTBot 的对局记录。', buttons)
        return
    mention = f'<@{local}>' if event.is_group and local else ''
    await event.reply(render_profile(uid, mention=mention), buttons)


def is_event_admin(uid: str, local: str, cfg: dict | None = None) -> bool:
    """赛事管理员:配置里的 openid 按 LGTBot 视角或本插件机器人视角都认。"""
    admins = set((cfg or config.get())['event_admins'])
    return bool(uid and uid in admins) or bool(local and local in admins)


# 指令和游戏之间要有空白，「下周游戏是什么」之类的聊天不会触发
@handler(r'^下周游戏(?:\s+(?P<games>.+))?$', name='下周游戏', desc='赛事管理员录入下周游戏（覆盖录入），到切换时刻自动换成本周游戏')
async def next_week_games(event, match):
    uid, local = _identity(event)
    cfg = config.get()
    if not is_event_admin(uid, local, cfg):
        await event.reply('此指令仅限赛事管理员使用。')
        return
    names, unknown = weekly.resolve_games((match.group('games') if match else '') or '', cfg)
    if unknown:
        # 不回显输入的内容，只说个数并列出可选的游戏
        await event.reply(f'有 {unknown} 个游戏不在比赛游戏清单里，本次没有录入，请检查后重新发送。比赛游戏列表：{"、".join(cfg["ranking_games"]) or "未设置"}')
        return
    if not names:
        await event.reply(weekly.status_text(cfg))
        return
    ok, errors, new = config.save({'next_weekly_games': names})
    if not ok:
        await event.reply('录入失败：' + '；'.join(errors.values()))
        return
    framework.log.info(f'[本周游戏] 赛事管理员 {uid or local} 录入下周游戏：{"、".join(names)}')
    await event.reply(weekly.recorded_text(new))


@handler(r'', name='排位入群检查', event_types=['GROUP_MEMBER_ADD'], group_only=True,
         desc='新成员本时段已打满排位上限时入群即禁言')
async def on_member_add(event, match):
    try:
        await enforcer.on_member_join(event)
    except Exception as e:
        framework.report(f'入群额度检查出错：{type(e).__name__}: {e}', appid=str(event.appid or ''))
