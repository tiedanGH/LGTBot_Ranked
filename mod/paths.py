"""路径常量。

其余模块一律以 ``paths.data_file(...)`` / ``paths.DATA_DIR`` 的属性形式在调用时取值,
不要 from-import 成本地常量 —— 单测只需改这里的 ``DATA_DIR`` 就能把全部落盘重定向到沙箱。
data/ 目录在第一次写文件时才创建,import 本模块不会在磁盘上留下任何东西。
"""

from __future__ import annotations

import os

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PLUGIN_DIR, 'data')

CONFIG_FILE = 'config.yaml'
SNAPSHOT_FILE = 'lgtbot_snapshot.db'   # lgtbot.db 的副本,插件只查询这一份
IDMAP_FILE = 'idmap.json'
RECORDS_FILE = 'mutes.json'
STATS_FILE = 'stats.json'
RUNTIME_FILE = 'runtime.json'


def _framework_root() -> str:
    """主框架根目录:以 core 包的位置为准,插件目录被挪到别处也能找对。"""
    try:
        import core
        return os.path.dirname(os.path.dirname(os.path.abspath(core.__file__)))
    except Exception:
        return os.path.dirname(os.path.dirname(PLUGIN_DIR))


FRAMEWORK_ROOT = _framework_root()


def data_file(name: str) -> str:
    return os.path.join(DATA_DIR, name)


def resolve(path: str) -> str:
    """配置里的路径:绝对路径原样返回,相对路径按框架根目录解析。"""
    path = os.path.expanduser(str(path or '').strip())
    if not path:
        return ''
    if os.path.isabs(path):
        return os.path.normpath(path)
    return os.path.normpath(os.path.join(FRAMEWORK_ROOT, path))
