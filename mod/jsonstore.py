"""JSON 文件原子读写。

写入先落 ``.tmp`` 再 ``os.replace``,进程在写一半时被杀也不会留下截断的文件;
读到损坏的文件时改名为 ``.corrupt_<时间戳>`` 留档并返回默认值,不让一个坏文件卡住插件加载。
"""

from __future__ import annotations

import json
import os
import time

from . import framework


def read_json(path: str, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        try:
            os.replace(path, f'{path}.corrupt_{int(time.time())}')
        except OSError:
            pass
        framework.log.warning(f'读取 {os.path.basename(path)} 失败,已改名留档并使用默认值: {e}')
        return default


def write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)
