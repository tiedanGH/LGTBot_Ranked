"""主框架访问门面。

本插件对 ``core.*`` 的运行期依赖集中在这里:取 Application / BotInstance、插件机器人绑定、
机器人设置、主框架端口、HookManager、日志与错误上报。其余模块只 import 本模块,单测整体替换它即可脱离框架。
"""

from __future__ import annotations

import time

from core.base.logger import PLUGIN, get_logger, report_error_raw

from . import state

log = get_logger(PLUGIN, 'LGTBot排位')

_BOUND_TTL = 5.0
_bound_cache: tuple[float, frozenset | None] = (0.0, None)


def app():
    try:
        from core.application import get_app
        return get_app()
    except Exception:
        return None


def get_bot(appid):
    a = app()
    if a is None or not appid:
        return None
    try:
        return a.get_bot(str(appid))
    except Exception:
        return None


def bots() -> list[dict]:
    """框架里已配置的全部机器人:``[{'appid', 'name'}]``(配置页下拉框用)。"""
    a = app()
    if a is None:
        return []
    try:
        items = list(a._bots.items())
    except Exception:
        return []
    return [{'appid': str(appid), 'name': str(getattr(bot, 'name', '') or appid)} for appid, bot in items]


def bound_appids() -> frozenset | None:
    """本插件绑定的机器人;未绑定(或绑定列表为空)返回 None,表示对全部机器人生效。

    与框架 ``_resolve_allowed_bots`` 同口径。before_event 钩子不经过框架的绑定过滤,
    要靠它自己挑出本插件机器人的事件;每条事件都会查,短 TTL 缓存避免反复复制绑定表。
    """
    global _bound_cache
    now = time.monotonic()
    if now < _bound_cache[0]:
        return _bound_cache[1]
    result = None
    a = app()
    pm = getattr(a, 'plugin_manager', None) if a is not None else None
    if pm is not None:
        try:
            bots_ = (pm.get_plugin_bots() or {}).get(state.PLUGIN_NAME)
            result = frozenset(str(b) for b in bots_) if bots_ else None
        except Exception:
            result = None
    _bound_cache = (now + _BOUND_TTL, result)
    return result


def is_listener_bot(appid) -> bool:
    bound = bound_appids()
    return bound is None or str(appid) in bound


def bot_setting(appid, key, default=None):
    try:
        from core.base.config import cfg
        return cfg.get_bot_setting(str(appid), key, default)
    except Exception:
        return default


def server_port(default: int = 5200) -> int:
    """主框架的 HTTP 端口(面板、QQ webhook 与 LGTBot 的外部消息 API 共用)。"""
    try:
        from core.base.config import cfg
        return int(cfg.get('settings', 'server.port', default) or default)
    except Exception:
        return default


def hook_manager():
    try:
        from core.module.hook import get_hook_manager
        return get_hook_manager()
    except Exception:
        return None


def report(content: str, *, appid: str = '', context=None, tb: str = '') -> None:
    """写进框架的报错记录(面板「报错日志」可见),与框架主动消息发送失败的上报同一通道。

    框架的群管理接口(禁言 / 查成员)失败时只把 ``(False, 响应)`` 返回给调用方,
    不会自己上报,所以这里替它上报。
    """
    try:
        report_error_raw(PLUGIN, 'LGTBot排位', content=content, tb=tb,
                         context=context or '', appid=appid)
    except Exception:
        pass
    log.warning(content)
