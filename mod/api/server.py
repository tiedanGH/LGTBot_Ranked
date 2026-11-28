"""外部查询 API:独立的简易 HTTP 服务器(aiohttp),只读 GET,无需验证,数据全部来自内存缓存。

跟主框架面板不是同一个端口:框架的 /api/ext/ 路由要面板登录,对外服务另开端口更干净。
服务器随插件启停;热重载时旧模块在 on_unload 里关掉它,万一没关成(旧模块异常退出),
新模块启动前也会按 state.persistent() 里留的 runner 先关掉旧实例,端口不会被占住。

路由:
  GET /              接口索引
  GET /api/names     排位群玩家 openid → 昵称、排位群 openid → 群名
  GET /api/matches   排位群全部对局(可选 ?group= ?since_id= ?limit=)
  GET /api/all       上面两者合并
"""

from __future__ import annotations

import sys

from aiohttp import web

from .. import config, framework, state
from ..ops import updater
from ..store.runtime import RUNTIME
from ..store.stats import STATS
from . import payload

_CORS = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Methods': 'GET, OPTIONS',
         'Access-Control-Allow-Headers': '*'}


def _version() -> str:
    """正在运行的版本:取已加载的入口模块里的 __plugin_meta__,版本号只在 main.py 写一处。"""
    meta = getattr(sys.modules.get(f'plugins.{state.PLUGIN_NAME}'), '__plugin_meta__', None)
    if isinstance(meta, dict) and meta.get('version'):
        return str(meta['version'])
    return updater.local_version()


def _resp(body: bytes, status: int = 200) -> web.Response:
    return web.Response(body=body, status=status, content_type='application/json', charset='utf-8',
                        headers=_CORS)


def _error(status: int, message: str) -> web.Response:
    return _resp(payload.dumps({'error': message}), status)


def _int_arg(request, name: str) -> int:
    raw = request.query.get(name, '').strip()
    if not raw:
        return 0
    value = int(raw)
    if value < 0:
        raise ValueError
    return value


async def _index(request: web.Request) -> web.Response:
    STATS.api_hit('/')
    return _resp(payload.dumps({
        'name': 'LGTBot 排位赛 API',
        'version': _version(),
        'updated_at': payload._updated_at(),
        'endpoints': {
            '/api/names': '排位群玩家 openid → 昵称、排位群 openid → 群名',
            '/api/matches': '排位群全部对局；可选参数 group=<群openid>、since_id=<对局id>、limit=<最近N局>',
            '/api/all': 'names 与 matches 合并返回',
        },
    }))


async def _names(request: web.Request) -> web.Response:
    STATS.api_hit('/api/names')
    return _resp(payload.cached('names', payload.names_payload))


async def _matches(request: web.Request) -> web.Response:
    STATS.api_hit('/api/matches')
    try:
        group = request.query.get('group', '').strip()
        since_id = _int_arg(request, 'since_id')
        limit = _int_arg(request, 'limit')
    except ValueError:
        return _error(400, 'since_id / limit 必须是非负整数')
    if not group and not since_id and not limit:
        return _resp(payload.cached('matches', payload.matches_payload))
    return _resp(payload.dumps(payload.matches_payload(group, since_id, limit)))


async def _all(request: web.Request) -> web.Response:
    STATS.api_hit('/api/all')
    return _resp(payload.cached('all', payload.all_payload))


@web.middleware
async def _middleware(request: web.Request, handler):
    if request.method == 'OPTIONS':
        return web.Response(status=204, headers=_CORS)
    try:
        return await handler(request)
    except web.HTTPNotFound:
        return _error(404, '接口不存在，可用接口见 GET /')
    except web.HTTPMethodNotAllowed:
        return _error(405, '只支持 GET')
    except web.HTTPException:
        raise
    except Exception as e:
        framework.log.warning(f'[API] 处理请求出错: {e}')
        return _error(500, '服务器内部错误')


def _build_app() -> web.Application:
    app = web.Application(middlewares=[_middleware])
    app.router.add_get('/', _index)
    app.router.add_get('/api/names', _names)
    app.router.add_get('/api/matches', _matches)
    app.router.add_get('/api/all', _all)
    return app


async def stop() -> None:
    persist = state.persistent()
    runner = getattr(persist, 'api_runner', None)
    persist.api_runner = None
    if runner is not None:
        try:
            await runner.cleanup()
        except Exception as e:
            framework.log.warning(f'[API] 关闭服务器出错: {e}')
    RUNTIME.api = {'running': False}


async def start() -> None:
    """按当前配置启动(会先关掉已有实例);关闭 API 时只做关闭。"""
    await stop()
    cfg = config.get()
    if not cfg['api_enabled']:
        RUNTIME.api = {'running': False, 'disabled': True}
        return
    host, port = cfg['api_host'], int(cfg['api_port'])
    runner = web.AppRunner(_build_app(), access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner, host, port).start()
    except Exception as e:
        try:
            await runner.cleanup()
        except Exception:
            pass
        RUNTIME.api = {'running': False, 'host': host, 'port': port, 'error': str(e)}
        framework.report(f'排位赛 API 启动失败（{host}:{port}）：{e}')
        return
    state.persistent().api_runner = runner
    RUNTIME.api = {'running': True, 'host': host, 'port': port}
    framework.log.info(f'[API] 查询接口已启动：http://{host}:{port}/')
