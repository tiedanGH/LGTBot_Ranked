"""LGTBot 外部消息 API 客户端:让 LGTBot 在排位群执行「%中断」。

本插件机器人和 LGTBot 机器人互相屏蔽,本插件发的消息 LGTBot 收不到。LGTBot 插件提供
``POST /api/ext/lgtbot/message``(与主框架共用 HTTP 端口),引擎把请求当作 token 绑定的玩家在该群里真实
发出的消息处理。「%中断」是管理指令,引擎按绑定玩家判断权限,所以 token 要绑定 LGTBot 超级管理员。
``group_openid`` 用 LGTBot 视角的群 id(= 排位群配置里的 id)。

引擎不带比赛 id 的「%中断」会强制结束该群当前的房间(未开始的直接解散,已开始的不写库),并在群里回复
「中断成功」与「游戏已解散」。调用结果记在运行状态里供面板概览展示,失败写进框架报错记录。
"""

from __future__ import annotations

import asyncio
import time

import aiohttp

from . import config, framework
from .store.runtime import RUNTIME

PATH = '/api/ext/lgtbot/message'
INTERRUPT = '%中断'
_TIMEOUT = 10.0


def configured(cfg: dict | None = None) -> bool:
    return bool((cfg or config.get())['lgtbot_api_token'])


def base_url(cfg: dict | None = None) -> str:
    url = (cfg or config.get())['lgtbot_api_url'].rstrip('/')
    return url or f'http://127.0.0.1:{framework.server_port()}'


def _error(status: int, data) -> str:
    if isinstance(data, dict):
        code = str(data.get('code') or status)
        text = str(data.get('error') or data.get('message') or '').strip()
        return f'[{code}] {text}' if text else f'[{code}]'
    return f'HTTP {status}'


async def send(group_openid: str, content: str, cfg: dict | None = None) -> tuple[bool, str]:
    """以 token 绑定玩家的身份向 LGTBot 发一条群消息;返回 (成功, 失败原因)。成功只表示引擎已收到。"""
    cfg = cfg or config.get()
    token = cfg['lgtbot_api_token']
    if not token:
        return False, '未配置 LGTBot 消息 API token'
    if not group_openid:
        return False, '该群还没对上 LGTBot 视角的群 id'
    url = base_url(cfg) + PATH
    ok, err, status, data = False, '', 0, None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_TIMEOUT)) as session:
            async with session.post(url, json={'group_openid': group_openid, 'content': content}, headers={'Authorization': f'Bearer {token}'}) as resp:
                status = resp.status
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    data = None
        ok = isinstance(data, dict) and data.get('success') is True
        err = '' if ok else _error(status, data)
    except asyncio.TimeoutError:
        err = '请求超时'
    except aiohttp.ClientError as e:
        err = f'连接失败：{e}'
    RUNTIME.touch(lgtapi_last={'ts': time.time(), 'ok': ok, 'msg': err, 'content': content, 'group': group_openid})
    if not ok:
        framework.report(f'LGTBot 消息 API 调用失败：{err}', context={'url': url, 'group_openid': group_openid, 'content': content, 'status': status, 'response': data})
    return ok, err


async def interrupt(group_openid: str, cfg: dict | None = None) -> tuple[bool, str]:
    """强制中断 LGTBot 在该群的当前房间。"""
    return await send(group_openid, INTERRUPT, cfg)
