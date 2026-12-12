"""data/config.yaml 读写与校验。

字段顺序固定为 ``FIELDS`` 的顺序;写盘时每项带一行中文注释,框架「插件 → 配置」的原文编辑器里也看得懂。
读到非法值时该项回落默认值并记一条警告(面板配置页可见),不让一个手误拖垮整个插件;
面板保存走严格校验,有错就整份拒绝并逐项返回原因。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime

import yaml

from . import framework, paths


@dataclass(frozen=True)
class Field:
    key: str
    default: object
    kind: str        # str / appid / openid / path / url / secret / lines / users / games / datetime / int / hours / bool / host
    label: str
    help: str = ''
    min: int = 0
    max: int = 0


FIELDS: tuple[Field, ...] = (
    Field('ranked_enabled', True, 'bool', '排位赛总开关', '关闭即结束排位赛：之后的对局不再记录，不中断、不禁言、不发提醒，/排位 回复排位赛已结束'),
    Field('site_url', 'https://tiedan.site/pages/match/2026/lgtbot-s0/', 'url', '排位赛官网', '/排位 回复、额度用完提示、同对手连战提醒、刷新 @全体与本周游戏切换公告下方的跳转按钮；留空则不附按钮'),
    Field('lgtbot_appid', '', 'appid', 'LGTBot 机器人 appid', '读取它在主框架里的用户库（昵称 / 群名 / 群成员），生成头像链接'),
    Field('lgtbot_db_path', 'plugins/LGTBot_ElainaBot/data/engine/lgtbot.db', 'path', 'lgtbot.db 路径'),
    Field('listen_bot_openid', '', 'openid', '监听的 LGTBot openid', 'LGTBot 机器人在【本插件机器人】视角下的 openid'),
    Field('lgtbot_api_url', '', 'url', 'LGTBot 消息 API 地址', '留空即本机主框架 http://127.0.0.1:<主框架端口>'),
    Field('lgtbot_api_token', '', 'secret', 'LGTBot 消息 API token', 'LGTBot 面板「消息日志 → API 管理」新建用户生成，该用户须是 LGTBot 超级管理员；留空则只提醒、不中断对局'),
    Field('ranking_games', [], 'games', '比赛游戏', '每行一个游戏名称，只有清单里的游戏计入排位赛；不填则所有对局都不计入'),
    Field('weekly_games', [], 'games', '本周游戏', '每行一个游戏名称，排位群只能开本周游戏；每周切换时刻自动换成下周游戏'),
    Field('next_weekly_games', [], 'games', '下周游戏', '每行一个游戏名称，赛事管理员可用「/下周游戏」覆盖录入；下周自动换成本周游戏并清空'),
    Field('ranking_groups', [], 'lines', '排位群', 'LGTBot 机器人视角的 id（union_group_openid），行内 # 之后可写备注'),
    Field('event_admins', [], 'users', '赛事管理员', '每行一个玩家 openid（LGTBot 视角，与「玩家」标签一致），行内 # 之后可写备注；可用「/下周游戏」指令录入下周游戏'),
    Field('ranked_start', '', 'datetime', '排位赛开始时间', '留空统计全部对局；填写后只统计此后结束的对局，如 2026-12-01 或 2026-12-01 20:00'),
    Field('period_limit', 5, 'int', '单时段对局上限',
          '每个刷新时段内，玩家在全部排位群合计可打的排位局数', 1, 1000),
    Field('refresh_hours', [6, 18], 'hours', '每日刷新时刻',
          '整点，逗号分隔，按服务器本地时间；每到一个刷新时刻额度重置为上限'),
    Field('mute_enabled', True, 'bool', '二次开局禁言', '同一时段第二次在额度用完后开局，在全部排位群禁言到下一个刷新时刻（需要本插件机器人是群管理员）'),
    Field('at_all_enabled', True, 'bool', '刷新时 @全体', '每天最后一个刷新时刻在全部排位群 @全体成员 提醒额度已刷新（需要本插件机器人是群管理员并开启主动消息）'),
    Field('api_enabled', True, 'bool', '开启查询 API', '独立 HTTP 服务器，GET 访问，无需验证'),
    Field('api_host', '0.0.0.0', 'host', 'API 监听地址', '0.0.0.0 对外开放；只给本机用就填 127.0.0.1'),
    Field('api_port', 18090, 'int', 'API 端口', '修改后自动重启 API 服务器', 1, 65535),
)
FIELD_MAP = {f.key: f for f in FIELDS}

_APPID_RE = re.compile(r'^\d{0,20}$')
_OPENID_RE = re.compile(r'^[0-9A-Za-z_-]{0,128}$')
_ID_RE = re.compile(r'^[0-9A-Za-z_-]{6,128}$')       # 排位群 / 赛事管理员每行一个的 openid
_HOST_RE = re.compile(r'^[0-9A-Za-z.:_\-\[\]]{1,255}$')
_URL_RE = re.compile(r'^https?://\S{1,500}$')
_SECRET_RE = re.compile(r'^[\x21-\x7e]{0,256}$')
_TRUE = {'1', 'true', 'yes', 'on', '是', '开'}
_FALSE = {'0', 'false', 'no', 'off', '否', '关', ''}

_cache: dict | None = None
_mtime: int | None = None
_warnings: list[str] = []


def defaults() -> dict:
    return {f.key: (list(f.default) if isinstance(f.default, list) else f.default) for f in FIELDS}


def _path() -> str:
    return paths.data_file(paths.CONFIG_FILE)


# ──────── 单项解析:返回 (值, 错误) ────────────────────────────────────────

def game_key(name) -> str:
    """游戏名称的比较口径:去掉首尾空白、忽略大小写。"""
    return str(name or '').strip().casefold()


def game_keys(cfg: dict | None = None) -> frozenset:
    return frozenset(game_key(g) for g in (cfg or get())['ranking_games'])


def weekly_keys(cfg: dict | None = None) -> frozenset:
    """本周游戏的比较口径;为空表示没设本周游戏(所有比赛游戏都消耗额度)。"""
    return frozenset(game_key(g) for g in (cfg or get())['weekly_games'])


def parse_start(text) -> datetime | None:
    """排位赛开始时间 → 服务器本地时间的 datetime;留空或格式不对返回 None。"""
    s = re.sub(r'\s+', ' ', str(text or '').strip().replace('/', '-').replace('T', ' '))
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def start_ts(cfg: dict | None = None) -> float:
    """排位赛开始时刻的时间戳(与 lgtbot.db 的结束时间同为服务器本地时间);未设置返回 0。"""
    dt = parse_start((cfg or get())['ranked_start'])
    return dt.timestamp() if dt else 0.0


def split_lines(value) -> list[str]:
    """群号文本框 → id 列表:每行一个,行内 # 之后视为备注;也接受 YAML 列表与逗号分隔。"""
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else re.split(r'[\r\n,，]+', str(value))
    out = []
    for item in items:
        token = str(item).split('#', 1)[0].strip()
        if token:
            out.append(token)
    return out


def _parse(f: Field, value):
    if f.kind == 'url':
        text = '' if value is None else str(value).strip()
        if text and not _URL_RE.match(text):
            return f.default, '需要以 http:// 或 https:// 开头，不能有空格'
        return text, ''
    if f.kind == 'secret':
        text = '' if value is None else str(value).strip()
        if not _SECRET_RE.match(text):
            return f.default, '只能是不含空格的字母、数字与符号，最长 256 个字符'
        return text, ''
    if f.kind in ('str', 'path', 'appid', 'openid', 'host'):
        text = '' if value is None else str(value).strip()
        if f.kind == 'appid' and not _APPID_RE.match(text):
            return f.default, '只能是数字'
        if f.kind == 'openid' and not _OPENID_RE.match(text):
            return f.default, '只能包含字母、数字、下划线和短横线'
        if f.kind == 'host' and not _HOST_RE.match(text):
            return f.default, '不是合法的监听地址'
        if f.kind == 'path' and not text:
            return f.default, '不能为空'
        return text, ''
    if f.kind in ('lines', 'users'):
        ids, bad = [], []
        for token in split_lines(value):
            if not _ID_RE.match(token):
                bad.append(token[:40])
            elif token not in ids:
                ids.append(token)
        if bad:
            return ids, f'以下内容不是合法的{"群" if f.kind == "lines" else ""} openid：' + '、'.join(bad)
        return ids, ''
    if f.kind == 'games':
        names, seen, bad = [], set(), []
        for token in split_lines(value):
            if len(token) > 40:
                bad.append(token[:20] + '…')
            elif game_key(token) not in seen:
                seen.add(game_key(token))
                names.append(token)
        if bad:
            return names, '游戏名称过长：' + '、'.join(bad)
        return names, ''
    if f.kind == 'datetime':
        text = '' if value is None else str(value).strip()
        if not text:
            return '', ''
        dt = parse_start(text)
        if dt is None:
            return f.default, '格式应为 2026-12-01 或 2026-12-01 20:00'
        if ':' not in text:
            return dt.strftime('%Y-%m-%d'), ''
        return dt.strftime('%Y-%m-%d %H:%M:%S' if dt.second else '%Y-%m-%d %H:%M'), ''
    if f.kind == 'int':
        try:
            n = int(str(value).strip())
        except (TypeError, ValueError):
            return f.default, '必须是整数'
        if not f.min <= n <= f.max:
            return f.default, f'范围 {f.min} ~ {f.max}'
        return n, ''
    if f.kind == 'hours':
        items = value if isinstance(value, (list, tuple)) else re.split(r'[\s,，、]+', str(value or ''))
        hours = set()
        for item in items:
            s = str(item).strip()
            if not s:
                continue
            try:
                h = int(s)
            except ValueError:
                return list(f.default), '只能填 0~23 的整点，逗号分隔'
            if not 0 <= h <= 23:
                return list(f.default), '只能填 0~23 的整点，逗号分隔'
            hours.add(h)
        if not hours:
            return list(f.default), '至少填一个刷新时刻'
        return sorted(hours), ''
    if f.kind == 'bool':
        if isinstance(value, bool):
            return value, ''
        s = str(value).strip().lower()
        if s in _TRUE:
            return True, ''
        if s in _FALSE:
            return False, ''
        return f.default, '只能是 true / false'
    return value, ''


def validate(raw: dict) -> tuple[dict, dict]:
    """逐项解析;返回 (清洗后的完整配置, {字段: 错误})。缺的字段用默认值且不算错误。"""
    raw = raw if isinstance(raw, dict) else {}
    clean, errors = defaults(), {}
    for f in FIELDS:
        if f.key not in raw:
            continue
        value, err = _parse(f, raw[f.key])
        clean[f.key] = value
        if err:
            errors[f.key] = err
    return clean, errors


# ──────── 读 / 写 ────────────────────────────────────────────────────────

def _scalar(value) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def render(clean: dict) -> str:
    lines = ['# LGTBot 排位赛 · 插件配置',
             '# 面板「配置」标签可视化编辑；直接改本文件保存后几秒内自动生效', '']
    for f in FIELDS:
        value = clean.get(f.key, f.default)
        lines.append(f'# {f.label}：{f.help}' if f.help else f'# {f.label}')
        if f.kind in ('lines', 'users', 'games'):
            if value:
                lines.append(f'{f.key}:')
                lines.extend(f'  - {_scalar(v)}' for v in value)
            else:
                lines.append(f'{f.key}: []')
        elif f.kind == 'hours':
            lines.append(f'{f.key}: [{", ".join(str(h) for h in value)}]')
        else:
            lines.append(f'{f.key}: {_scalar(value)}')
        lines.append('')
    return '\n'.join(lines)


def _write(clean: dict) -> None:
    global _mtime
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(render(clean))
    os.replace(tmp, path)
    try:
        _mtime = os.stat(path).st_mtime_ns
    except OSError:
        _mtime = None


def load() -> dict:
    """读盘(不存在就写一份默认配置),非法项回落默认值并记警告。"""
    global _cache, _mtime, _warnings
    path = _path()
    raw = None
    try:
        with open(path, encoding='utf-8') as f:
            raw = yaml.safe_load(f)
        _mtime = os.stat(path).st_mtime_ns
    except FileNotFoundError:
        clean = defaults()
        try:
            _write(clean)
        except OSError as e:
            framework.log.warning(f'写入默认配置失败: {e}')
        _cache, _warnings = clean, []
        return dict(clean)
    except (OSError, yaml.YAMLError) as e:
        # 记下这一版的修改时间,否则配置轮询每隔几秒就会重读一次坏文件、刷一条警告
        try:
            _mtime = os.stat(path).st_mtime_ns
        except OSError:
            pass
        # 手改时写坏了语法:沿用上一次的有效配置,不让排位群等设置被清空
        kept = _cache is not None
        _warnings = [f'config.yaml 解析失败，{"继续使用上一次的有效配置" if kept else "全部使用默认值"}：{e}']
        framework.log.warning(_warnings[0])
        if not kept:
            _cache = defaults()
        return dict(_cache)
    clean, errors = validate(raw if isinstance(raw, dict) else {})
    _warnings = [f'{FIELD_MAP[k].label}：{msg}，已使用默认值' for k, msg in errors.items()]
    for w in _warnings:
        framework.log.warning(f'配置项有误 — {w}')
    _cache = clean
    return dict(clean)


def get() -> dict:
    if _cache is None:
        load()
    return dict(_cache)


def warnings() -> list[str]:
    return list(_warnings)


def check_reload() -> tuple[dict, dict] | None:
    """文件被外部改过就重读;返回 (旧配置, 新配置),没变返回 None。"""
    try:
        mtime = os.stat(_path()).st_mtime_ns
    except OSError:
        return None
    if mtime == _mtime:
        return None
    old = get()
    new = load()
    return old, new


def save(raw: dict) -> tuple[bool, dict, dict]:
    """面板保存:严格校验,全部通过才写盘。返回 (成功, 错误, 新配置)。"""
    global _cache, _warnings
    merged = get()
    merged.update(raw if isinstance(raw, dict) else {})
    clean, errors = validate(merged)
    if errors:
        return False, errors, clean
    _write(clean)
    _cache, _warnings = clean, []
    return True, {}, dict(clean)


def schema() -> list[dict]:
    return [{'key': f.key, 'kind': f.kind, 'label': f.label, 'help': f.help,
             'default': f.default, 'min': f.min, 'max': f.max} for f in FIELDS]
