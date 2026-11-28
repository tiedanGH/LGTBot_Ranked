"""Web 面板入口:注册「LGTBot 排位赛」侧边栏页面与 /api/ext/lgtbot-ranked/ 下的数据路由。

页面是一份静态外壳(templates/ 下各标签的 HTML / JS 在 import 时拼好),各标签打开时再 fetch 对应的
JSON 路由取数据。框架用 iframe 加载页面并在 src 上带 ``?token=``,前端 fetch 时原样带上;
路由注册为需要登录(auth=True)。

on_load 时框架已把 PluginContext 复位,register_route 记不到 owner,卸载时框架不会替我们清路由,
所以 ``unregister`` 里逐条注销。
"""

from __future__ import annotations

import asyncio
import json
import os

from aiohttp import web

from core.plugin import web_pages

from .. import config, framework, ranking, state, sync
from ..quota import enforcer
from ..store import cache as cache_mod
from ..store import names as names_mod
from .pages import mute, overview, players, settings, stats, update

PAGE_KEY = 'lgtbot_ranked'
ROUTE = '/api/ext/lgtbot-ranked'
_TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
_TABS = ('overview', 'players', 'stats', 'mute', 'config', 'update')
_ICON = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" '
         'stroke-linecap="round" stroke-linejoin="round"><path d="M8 21h8"/><path d="M12 17v4"/>'
         '<path d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M17 5h3v2a3 3 0 0 1-3 3"/><path d="M7 5H4v2a3 3 0 0 0 3 3"/></svg>')


def _load(rel: str) -> str:
    with open(os.path.join(_TEMPLATE_DIR, rel), encoding='utf-8') as f:
        return f.read()


def _render() -> str:
    html = _load('main/main.html')
    html = html.replace('__MAIN_CSS__', _load('main/main.css'))
    html = html.replace('__ICON__', _ICON)
    html = html.replace('__ROUTE__', ROUTE)
    for tab in _TABS:
        html = html.replace(f'__{tab.upper()}_HTML__', _load(f'{tab}/{tab}.html'))
    scripts = [_load('main/main.js')] + [_load(f'{tab}/{tab}.js') for tab in _TABS]
    return html.replace('__SCRIPTS__', '\n'.join(scripts))


def _json(data, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


def _getter(builder):
    # 在事件循环线程里直接组装:数据都在内存,毫秒级;放进工作线程反而要和钩子并发改字典赛跑
    async def handler(request: web.Request) -> web.Response:
        try:
            return _json(builder())
        except Exception as e:
            framework.log.warning(f'[面板] 生成数据出错: {e}')
            return _json({'error': f'{type(e).__name__}: {e}'}, 500)
    return handler


async def _save_config(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        return _json({'ok': False, 'errors': {'_': '请求体不是合法的 JSON'}}, 400)
    values = body.get('values') if isinstance(body, dict) else None
    if not isinstance(values, dict):
        return _json({'ok': False, 'errors': {'_': '缺少 values'}}, 400)
    old = config.get()
    ok, errors, new = config.save(values)
    if not ok:
        return _json({'ok': False, 'errors': errors})
    from .. import lifecycle     # lifecycle 顶层 import 了本模块,函数内导入避免环
    await lifecycle.apply_config(old, new)
    return _json({'ok': True, 'values': new})


async def _action(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str((body or {}).get('action') or '')
    if action in ('sync', 'rebuild'):
        result = await sync.SYNC.run('manual', full=(action == 'rebuild'))
        if result.get('error'):
            return _json({'ok': False, 'msg': result['error']})
        return _json({'ok': True, 'msg': f'同步完成：新增 {result.get("new", 0)} 局，用时 {result.get("elapsed", 0)} 秒'})
    if action == 'names':
        cfg = config.get()
        n = await asyncio.to_thread(names_mod.refresh, cfg['lgtbot_appid'], ranking.resolved(cfg),
                                    list(cache_mod.current().players))
        if n.error:
            return _json({'ok': False, 'msg': n.error})
        return _json({'ok': True, 'msg': f'已刷新：昵称 {len(n.players)} 个、群名 {len(n.groups)} 个'})
    if action == 'enforce':
        return _json(await enforcer.enforce_period())
    if action == 'fill_groups':
        result = await ranking.fill_group_mapping()
        if result.get('ok'):
            sync.SYNC.request('config', delay=0.2)    # 误填成本机器人群 id 的排位群换算后要重建缓存
        return _json(result)
    if action == 'unmute':
        uid = str((body or {}).get('uid') or '')
        if not uid:
            return _json({'ok': False, 'msg': '缺少玩家 openid'}, 400)
        return _json(await enforcer.unmute(uid))
    return _json({'ok': False, 'msg': '未知操作'}, 400)


async def _update_status(request: web.Request) -> web.Response:
    # git 子进程会阻塞,放进工作线程;update.data 只读,不和钩子抢写共享字典
    try:
        return _json(await asyncio.to_thread(update.data))
    except Exception as e:
        framework.log.warning(f'[面板] 读取更新状态出错: {e}')
        return _json({'error': f'{type(e).__name__}: {e}'}, 500)


async def _update_op(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}
    fn = update.OPS.get(str((body or {}).get('op') or ''))
    if fn is None:
        return _json({'ok': False, 'message': '未知操作'}, 400)
    return _json(await asyncio.to_thread(fn))


_ROUTES = (
    ('GET', '/overview', _getter(overview.data)),
    ('GET', '/players', _getter(players.data)),
    ('GET', '/stats', _getter(stats.data)),
    ('GET', '/mute', _getter(mute.data)),
    ('GET', '/config', _getter(settings.data)),
    ('POST', '/config', _save_config),
    ('POST', '/action', _action),
    ('GET', '/update', _update_status),
    ('POST', '/update', _update_op),
)


def register() -> None:
    web_pages.register_page(PAGE_KEY, 'LGTBot 排位赛', source='plugin', source_name=state.PLUGIN_NAME,
                            html=_render(), icon=_ICON)
    for method, path, fn in _ROUTES:
        web_pages.register_route(method, ROUTE + path, fn)


def unregister() -> None:
    web_pages.unregister_page(PAGE_KEY)
    for method, path, _fn in _ROUTES:
        web_pages.unregister_route(method, ROUTE + path)
