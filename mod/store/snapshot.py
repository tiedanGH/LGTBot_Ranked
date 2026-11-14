"""把 lgtbot.db 复制到本插件目录。

插件从不查询 LGTBot 正在使用的原库:用 SQLite 在线备份 API 把它整库复制成
``data/lgtbot_snapshot.db``,之后所有读取都落在这份副本上。

  · 源库以 ``mode=ro`` URI 打开,连接本身就不可能写原库
  · 备份 API 只复制已提交的页,引擎正在写事务时由 busy handler 等锁(timeout),
    不会拷到半截事务;直接 ``shutil.copy`` 原文件在引擎写库时可能得到损坏的副本
  · 先写 ``.tmp`` 再 ``os.replace``,读者永远看到完整的旧副本或新副本
  · 引擎对 lgtbot.db 没有常驻连接(每个事务开关一次),备份不会长时间挡住引擎写库
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import time

_BUSY_TIMEOUT = 5.0
_RETRIES = 3


class SnapshotError(Exception):
    pass


def _ro_uri(path: str) -> str:
    return pathlib.Path(path).resolve().as_uri() + '?mode=ro'


def copy(src: str, dst: str) -> dict:
    """复制 ``src`` → ``dst``;返回 ``{size, mtime, copied_at, elapsed}``。失败抛 SnapshotError。"""
    if not src or not os.path.isfile(src):
        raise SnapshotError(f'lgtbot.db 不存在：{src or "(未配置)"}')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + '.tmp'
    started = time.monotonic()
    last_err: Exception | None = None
    for attempt in range(_RETRIES):
        try:
            source = sqlite3.connect(_ro_uri(src), uri=True, timeout=_BUSY_TIMEOUT)
            try:
                target = sqlite3.connect(tmp)
                try:
                    source.backup(target)
                finally:
                    target.close()
            finally:
                source.close()
            os.replace(tmp, dst)
            st = os.stat(src)
            return {'size': st.st_size, 'mtime': st.st_mtime, 'copied_at': time.time(),
                    'elapsed': round(time.monotonic() - started, 3)}
        except sqlite3.Error as e:
            last_err = e
            time.sleep(0.3 * (attempt + 1))
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    raise SnapshotError(f'复制 lgtbot.db 失败：{last_err}')
