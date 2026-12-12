"""启停编排:载入配置与持久数据 → 挂监听钩子 → 注册面板 → 启动 API 服务器 → 后台任务(落盘、配置轮询、
检查更新、刷新 @全体、本周游戏自动切换) → 首次同步。

热重载时框架先调 on_unload(``stop``)再载入新代码(``start``):钩子按 owner 摘挂、API 服务器先关后开、
后台任务取消、持久数据强制落盘,新旧代码不会同时生效。
"""

from __future__ import annotations

import asyncio

from . import config, framework, season, sync
from .api import server as api_server
from .listener import hook
from .ops import updater
from .quota import atall, weekly
from .quota.records import RECORDS
from .store.idmap import IDMAP
from .store.runtime import RUNTIME
from .store.stats import STATS
from .webui import main as webui

_CONFIG_POLL = 3.0
_FLUSH_EVERY = 30.0
_UPDATE_CHECK_DELAY = 10.0     # 避开启动 / 热重载时的抖动再联网检查
_tasks: list[asyncio.Task] = []


def flush(force: bool = False) -> None:
    for store in (IDMAP, RECORDS, STATS, RUNTIME):
        try:
            store.save(force=force)
        except Exception as e:
            framework.log.warning(f'保存 {type(store).__name__} 失败: {e}')


async def _flush_loop() -> None:
    while True:
        await asyncio.sleep(_FLUSH_EVERY)
        flush()


async def _config_loop() -> None:
    while True:
        await asyncio.sleep(_CONFIG_POLL)
        try:
            changed = config.check_reload()
            if changed:
                framework.log.info('检测到 config.yaml 变更，已重新载入')
                await apply_config(*changed)
        except Exception as e:
            framework.log.warning(f'重新载入配置失败: {e}')


async def _update_check_later() -> None:
    """加载后在后台检查一次远程更新,只提示不动手;距上次检查不足半小时就不联网(见 updater.startup_check)。"""
    await asyncio.sleep(_UPDATE_CHECK_DELAY)
    try:
        await asyncio.to_thread(updater.startup_check)
    except Exception as e:
        framework.log.debug(f'后台检查更新失败: {e}')


async def apply_config(old: dict, new: dict) -> None:
    """配置变化后的连带动作;额度上限 / 刷新时刻每次都按当下计算,不需要额外处理。

    比赛游戏 / 开始时间变了要重建缓存,已有对局按新口径重新计入;和改上限一样不自动补禁,
    需要时在面板「禁言管理」点「检查本时段并补禁」。排位赛总开关变了先记下关闭 / 重新开启的时刻,再重建缓存。
    """
    if any(old.get(k) != new.get(k) for k in ('api_enabled', 'api_host', 'api_port')):
        await api_server.start()
    if old.get('ranked_enabled') != new.get('ranked_enabled'):
        season.reconcile(new)
    if any(old.get(k) != new.get(k) for k in ('ranking_groups', 'lgtbot_db_path', 'lgtbot_appid', 'ranking_games', 'ranked_start', 'ranked_enabled')):
        sync.SYNC.request('config', delay=0.2)


async def start() -> None:
    config.load()
    for store in (IDMAP, RECORDS, STATS, RUNTIME):
        store.load()
    season.reconcile()      # 插件没运行时改过总开关,也按当前配置补记关闭时段
    hook.register()
    webui.register()
    await api_server.start()
    loop = asyncio.get_running_loop()
    _tasks.append(loop.create_task(_flush_loop()))
    _tasks.append(loop.create_task(_config_loop()))
    _tasks.append(loop.create_task(_update_check_later()))
    _tasks.append(loop.create_task(atall.loop()))
    _tasks.append(loop.create_task(weekly.loop()))
    sync.SYNC.spawn(sync.SYNC.run('startup', full=True))
    cfg = config.get()
    framework.log.info(f'LGTBot 排位赛已加载：排位群 {len(cfg["ranking_groups"])} 个，'
                       f'监听对象 {"已配置" if cfg["listen_bot_openid"] else "未配置"}')


async def stop() -> None:
    for task in _tasks:
        task.cancel()
    _tasks.clear()
    sync.SYNC.cancel()
    hook.unregister()
    webui.unregister()
    await api_server.stop()
    flush(force=True)
