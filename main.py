#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LGTBot 排位赛插件 —— 入口文件

挂在与 LGTBot 不同的机器人上,负责排位赛的数据与比赛管理:监听 LGTBot 在排位群发出的「游戏结束」
消息,把 lgtbot.db 复制到本插件目录后刷新缓存,按时段限制对局数并自动禁言,提供玩家指令、Web 面板
与外部查询 API。
各功能拆在 mod/ 子包(详见 mod/__init__.py),本文件只负责:

  1. 声明插件元数据
  2. 在 module top-level 捕获 PluginContext(框架只在加载窗口期暴露)
  3. 触发子模块加载(@handler 注册)
  4. 实现 @on_load / @on_unload 生命周期
"""

__plugin_meta__ = {
    'name': 'LGTBot 排位赛',
    'author': '铁蛋',
    'description': 'LGTBot 排位赛管理：监听游戏结束缓存排位数据，按时段限制对局并自动禁言，提供玩家指令、Web 面板与查询 API',
    'version': '1.0.10',
    'github': 'https://github.com/tiedanGH/LGTBot_Ranked',
}

from core.plugin import context as _ctx_mod
from core.plugin.decorators import on_load, on_unload

# 框架执行完本文件顶层代码就把 _ctx_mod.ctx 复位为 None,必须在这里捕获
from .mod import state as _state
_state.capture_ctx(_ctx_mod.ctx)

from .mod import commands  # noqa: E402,F401  玩家指令 + 入群检查(@handler 注册)
from .mod import lifecycle  # noqa: E402


@on_load
async def _setup():
    await lifecycle.start()


@on_unload
async def _teardown():
    await lifecycle.stop()
