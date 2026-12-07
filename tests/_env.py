"""测试工装:用 ElainaBot 框架的真实 core 包加载插件,数据全部落在临时沙箱。

  · 真实组件:Event 解析(core.message.event)、HookManager、@handler 装饰器、web_pages 注册表
  · 假组件:core.application(FakeApp:机器人、插件绑定、HookManager 实例)、机器人的 sender 与 log_service
  · 插件按框架 _import_plugin 的方式载入成 ``plugins.<目录名>`` 包;paths.DATA_DIR 指向沙箱,
    工作区与测试环境的 data/ 都不会被碰到

路径一律来自环境变量,仓库里不写任何本机路径:
  · FRAMEWORK_ROOT  框架根目录(含 core/ 包);只给 PLUGIN_DIR 时按 <插件目录>/../.. 推断
  · PLUGIN_DIR      被测插件目录,默认 <框架根目录>/plugins/LGTBot_Ranked(同步到测试环境的那份)

用法::

    import _env
    env = _env.boot()
    ck = _env.Checker()
    ...
    ck.done()
"""

from __future__ import annotations

import asyncio
import atexit
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import types
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.path.dirname(HERE)
PLUGIN_NAME = 'LGTBot_Ranked'


def resolve_dirs() -> tuple[str, str]:
    """(框架根目录, 被测插件目录),取自环境变量 FRAMEWORK_ROOT / PLUGIN_DIR。"""
    root = os.environ.get('FRAMEWORK_ROOT', '').strip()
    plugin = os.environ.get('PLUGIN_DIR', '').strip()
    if not root and plugin:
        guess = os.path.dirname(os.path.dirname(os.path.abspath(plugin)))
        if os.path.isdir(os.path.join(guess, 'core')):
            root = guess
    if not root or not os.path.isdir(os.path.join(root, 'core')):
        raise SystemExit('请设置 FRAMEWORK_ROOT=<ElainaBot 框架根目录>（需含 core/ 包）；'
                         f'可选 PLUGIN_DIR=<被测插件目录>，默认 <框架根目录>/plugins/{PLUGIN_NAME}')
    plugin = plugin or os.path.join(root, 'plugins', PLUGIN_NAME)
    return os.path.abspath(root), os.path.abspath(plugin)

TEST_GAMES = ['游戏甲', '游戏乙']    # write_config 默认的比赛游戏:各用例造的对局用这两个
APPID_A = '100001'     # LGTBot 机器人(lgtbot.db / 主框架用户库里的 id 属于它)
APPID_B = '200002'     # 本插件机器人
LGTBOT_IN_B = 'BOTLGTB0000000000000000000000001'   # LGTBot 在本插件机器人视角下的 openid


# ──────── 断言 ────────────────────────────────────────────────────────────

class Checker:
    def __init__(self):
        self.ok = 0
        self.fail = 0

    def check(self, cond, label):
        if cond:
            self.ok += 1
        else:
            self.fail += 1
            print(f'  ✗ {label}')
        return bool(cond)

    def eq(self, got, want, label):
        return self.check(got == want, f'{label}: got {got!r}, want {want!r}')

    def done(self):
        print(f'  {self.ok} passed, {self.fail} failed')
        sys.exit(1 if self.fail else 0)


# ──────── 假机器人 ────────────────────────────────────────────────────────

class FakeLogService:
    """LGTBot 机器人的主框架 data.db(users / groups_users / group_members)。"""

    def __init__(self, path):
        self.path = path

    def query_data(self, sql, params=()):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, tuple(params))]
        finally:
            conn.close()


class FakeSender:
    def __init__(self):
        self.members: dict[str, dict[str, str]] = {}    # 群 → {member_openid: role}
        self.unions: dict[str, str] = {}                # member_openid → union_openid
        self.member_api_error: dict | None = None       # 设置后成员接口统一返回这个错误
        self.mute_error: dict | None = None
        self.mutes: list[tuple[str, list]] = []         # 成功的禁言 / 解除
        self.mute_calls: list[tuple[str, list]] = []    # 全部禁言接口调用(含失败)
        self.sent: list[dict] = []
        self.replies: list[dict] = []
        self.member_queries: list[tuple[str, str]] = []
        self.records: dict[str, dict] = {}              # get_group_record 返回值
        self.group_infos: dict[str, dict] = {}          # get_group_info 返回值
        self.info_queries: list[str] = []
        self.bot_states: dict[str, dict] = {}           # get_group_bot_state 返回值(没有的群按查询失败)
        self.send_error: dict | None = None             # 设置后发消息统一失败

    async def get_group_bot_state(self, group_id, *, return_error=False):
        data = self.bot_states.get(group_id)
        if data is None:
            err = {'code': 11255, 'message': '查询失败'}
            return (None, err) if return_error else None
        return (dict(data), None) if return_error else dict(data)

    async def get_group_info(self, group_id, *, return_error=False):
        self.info_queries.append(group_id)
        data = self.group_infos.get(group_id)
        if data is None:
            err = {'err_code': 11253, 'message': '应用无接口访问权限'}
            return (None, err) if return_error else None
        return (dict(data), None) if return_error else dict(data)

    async def get_json(self, endpoint, **kw):
        parts = endpoint.strip('/').split('/')
        if len(parts) == 5 and parts[0] == 'v2' and parts[1] == 'groups' and parts[3] == 'members':
            gid, mid = parts[2], parts[4]
            self.member_queries.append((gid, mid))
            if self.member_api_error is not None:
                return False, dict(self.member_api_error)
            role = self.members.get(gid, {}).get(mid)
            if role is None:
                return False, {'err_code': 11298, 'message': '成员不存在'}
            return True, {'member_openid': mid, 'member_role': role, 'union_openid': self.unions.get(mid, '')}
        return False, {'message': 'unsupported', 'code': -1}

    async def get_group_record(self, group_id):
        return self.records.get(group_id)

    async def set_group_member_mute(self, group_id, members):
        call = (group_id, [dict(m) for m in members])
        self.mute_calls.append(call)
        if self.mute_error is not None:
            return False, dict(self.mute_error)
        known = self.members.get(group_id)
        if known is not None and any(m.get('op') == 'add' and m.get('member_openid') not in known for m in members):
            return False, {'err_code': 11298, 'message': '成员不存在'}     # 平台拒绝禁言不在群里的人
        self.mutes.append(call)
        return True, {}

    async def send_to_group(self, group_id, content=None, *, msg_id=None, event_id=None, msg_type=None, buttons=None, **kw):
        if self.send_error is not None:
            return False, dict(self.send_error), {}
        self.sent.append({'group': group_id, 'content': content, 'msg_id': msg_id, 'event_id': event_id, 'msg_type': msg_type, 'buttons': buttons})
        return True, {}, {}

    async def reply(self, event, content=None, *a, **kw):
        self.replies.append({'event_type': event.event_type, 'group': event.group_id, 'content': content,
                             'event_id': event.event_id, 'msg_id': event.message_id, 'buttons': kw.get('buttons', a[0] if a else None)})
        return {}


class FakeBot:
    def __init__(self, appid, name, log_service=None):
        self.appid = appid
        self.name = name
        self.sender = FakeSender()
        self.log_service = log_service


class FakePluginManager:
    def __init__(self):
        self.bindings = {PLUGIN_NAME: [APPID_B]}

    def get_plugin_bots(self):
        return dict(self.bindings)


class FakeApp:
    def __init__(self, hook_manager):
        self._bots = {}
        self.plugin_manager = FakePluginManager()
        self.hook_manager = hook_manager

    def get_bot(self, appid):
        return self._bots.get(str(appid))


# ──────── 数据构造 ────────────────────────────────────────────────────────

def make_lgtbot_db(path):
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS match(match_id INTEGER PRIMARY KEY AUTOINCREMENT, game_name VARCHAR(100) NOT NULL,
            finish_time DATETIME, group_id VARCHAR(100), host_user_id VARCHAR(100) NOT NULL,
            user_count BIGINT UNSIGNED NOT NULL, multiple INT UNSIGNED NOT NULL);
        CREATE TABLE IF NOT EXISTS user_with_match(user_id VARCHAR(100) NOT NULL, birth_count INT UNSIGNED NOT NULL,
            match_id BIGINT UNSIGNED NOT NULL, game_score BIGINT NOT NULL, zero_sum_score BIGINT NOT NULL,
            top_score BIGINT NOT NULL, level_score DOUBLE NOT NULL, rank_score BIGINT NOT NULL,
            PRIMARY KEY (user_id, match_id));
        CREATE INDEX IF NOT EXISTS user_id_index ON user_with_match(user_id);
        CREATE TABLE IF NOT EXISTS user(user_id VARCHAR(100) PRIMARY KEY, birth_time DATETIME,
            birth_count INT UNSIGNED DEFAULT 0, passwd VARCHAR(100));
    ''')
    conn.commit()
    conn.close()


def insert_match(path, game, group, players, *, ts=None, multiple=1):
    """players: [(uid, game_score, zero_sum, top, level)];按引擎做法以分数从高到低插入。返回 (match_id, 插入顺序)。"""
    ordered = sorted(players, key=lambda p: p[1], reverse=True)
    finish = datetime.fromtimestamp(ts or time.time()).strftime('%Y-%m-%d %H:%M:%S')
    conn = sqlite3.connect(path)
    cur = conn.execute('INSERT INTO match (game_name, finish_time, group_id, host_user_id, user_count, multiple) '
                       'VALUES (?,?,?,?,?,?)', (game, finish, group, ordered[0][0], len(ordered), multiple))
    mid = cur.lastrowid
    for uid, score, zs, top, level in ordered:
        conn.execute('INSERT INTO user_with_match VALUES (?,?,?,?,?,?,?,?)', (uid, 0, mid, score, zs, top, level, 0))
    conn.commit()
    conn.close()
    return mid, ordered


def make_framework_db(path, users: dict, groups: dict, members: dict):
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE users (user_id TEXT PRIMARY KEY, name TEXT DEFAULT '', state INTEGER DEFAULT 0);
        CREATE TABLE groups_users (group_id TEXT PRIMARY KEY, group_name TEXT DEFAULT '', group_member_num INTEGER DEFAULT 0,
            is_admin INTEGER DEFAULT 0, is_full_access INTEGER DEFAULT 0, allow_proactive_msg INTEGER DEFAULT 0,
            in_group INTEGER DEFAULT 1);
        CREATE TABLE group_members (group_id TEXT, user_id TEXT, last_active TEXT DEFAULT '', member_role TEXT DEFAULT '',
            extra TEXT DEFAULT '', PRIMARY KEY (group_id, user_id));
    ''')
    conn.executemany('INSERT INTO users (user_id, name) VALUES (?,?)', list(users.items()))
    conn.executemany('INSERT INTO groups_users (group_id, group_name) VALUES (?,?)', list(groups.items()))
    for gid, uids in members.items():
        conn.executemany('INSERT INTO group_members (group_id, user_id) VALUES (?,?)', [(gid, u) for u in uids])
    conn.commit()
    conn.close()


def engine_level(level: float) -> str:
    """引擎 show_score 的等级写法:正数带 +,std::to_string(double) 六位小数。"""
    return ('+' if level > 0 else '') + f'{level:.6f}'


def engine_int(v: int) -> str:
    return ('+' if v > 0 else '') + str(v)


def gameover_text(ordered, mention_of, *, recorded=True, ai=0):
    """按 match_running.cc 拼一条游戏结束消息;mention_of(uid) 给出接收方视角的 @。"""
    lines = ['游戏结束，公布分数：']
    for i, (uid, score, *_rest) in enumerate(ordered):
        lines.append(f'[{i}号：<@{mention_of(uid)}>] {score}')
    for j in range(ai):
        lines.append(f'[{len(ordered) + j}号：机器人{j}号] 0')
    text = '\n'.join(lines) + '\n感谢诸位参与！'
    if not recorded:
        return text + '\n\n游戏结果不记录：因为该游戏为非正式游戏'
    text += '\n\n游戏结果写入数据库成功：'
    for uid, _score, zs, top, level in ordered:
        text += (f'\n<@{mention_of(uid)}>：[零和{engine_int(zs)}] [头名{engine_int(top)}] '
                 f'[等级{engine_level(level)}] ')
    return text


def room_text(game: str, multiple: str = '1', *, head: str = 'new', who: str = 'SOMEONE') -> str:
    """按 match_manager.cc / match_lobby.cc 拼一条带 BriefInfo 的房间消息(指令前缀按桥接层编译的 /);head: new 建房 / join 加入 / set 改设置。"""
    heads = {'new': '现在玩家可以在群里通过「/加入」报名比赛，房主也可以通过「帮助」（不带/号）查看所有支持的游戏设置',
             'join': f'玩家 <@{who}> 加入了游戏', 'set': '设置成功！'}
    return f'{heads[head]}\n\n游戏名称：{game}\n- 倍率：{multiple}\n- 当前用户数：1\n- 当前电脑数：0'


def start_text(members) -> str:
    """按 match.cc 拼开局消息:BoardcastAtAll 先 @ 全部玩家再换行。"""
    return ''.join(f'<@{m}>' for m in members) + '\n游戏开始，您可以使用「帮助」命令（不带/号），查看可执行命令'


def closed_text(members) -> str:
    """按 match_lobby.cc / match_running.cc 拼房间被中断后的解散消息。"""
    return ''.join(f'<@{m}>' for m in members) + '\n游戏已解散，谢谢大家参与'


class FakeLgtApi:
    """LGTBot 外部消息 API 的替身(本机真实 HTTP 服务):记下收到的请求,按 ``reply`` 返回。"""

    def __init__(self):
        self.calls: list[dict] = []
        self.reply = (200, {'success': True, 'message': '已转发给引擎', 'scene': 'group'})
        self.port = free_port()
        self._runner = None

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.port}'

    async def start(self):
        from aiohttp import web

        async def handle(request):
            try:
                body = await request.json()
            except Exception:
                body = None
            self.calls.append({'path': request.path, 'auth': request.headers.get('Authorization', ''), 'body': body})
            status, data = self.reply
            return web.json_response(data, status=status)

        app = web.Application()
        app.router.add_post('/api/ext/lgtbot/message', handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        await web.TCPSite(self._runner, '127.0.0.1', self.port).start()

    async def stop(self):
        if self._runner is not None:
            await self._runner.cleanup()


def free_port() -> int:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ──────── 载入插件 ────────────────────────────────────────────────────────

class Env:
    pass


def _register_pkg(name, path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
    spec.submodule_search_locations = [path]
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    return mod


def boot(plugin_dir: str | None = None) -> Env:
    framework_root, default_plugin = resolve_dirs()
    plugin_dir = os.path.abspath(plugin_dir or default_plugin)
    if not os.path.isfile(os.path.join(plugin_dir, 'main.py')):
        raise SystemExit(f'插件目录不存在：{plugin_dir}')
    sys.dont_write_bytecode = True
    if framework_root not in sys.path:
        sys.path.insert(0, framework_root)

    from core.module.hook import HookManager
    hook_manager = HookManager()
    app = FakeApp(hook_manager)
    fake_app_mod = types.ModuleType('core.application')
    fake_app_mod.get_app = lambda: app
    sys.modules['core.application'] = fake_app_mod

    from core.plugin import context as ctx_mod
    ctx_mod.ctx = types.SimpleNamespace(name=PLUGIN_NAME, plugin_dir=plugin_dir)

    sandbox = tempfile.mkdtemp(prefix='lgtbot_ranked_test_')
    atexit.register(shutil.rmtree, sandbox, True)

    # 先把 paths 模块单独载入并改指沙箱,之后 main.py 里的一切落盘都进沙箱
    pkg_name = f'plugins.{PLUGIN_NAME}'
    _register_pkg('plugins', os.path.dirname(plugin_dir))
    spec = importlib.util.spec_from_file_location(pkg_name, os.path.join(plugin_dir, 'main.py'),
                                                  submodule_search_locations=[plugin_dir])
    main_mod = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = main_mod
    paths = importlib.import_module(f'{pkg_name}.mod.paths')
    paths.DATA_DIR = os.path.join(sandbox, 'data')
    spec.loader.exec_module(main_mod)
    ctx_mod.ctx = None
    # 更新模块默认操作插件目录本身(工作区就是 git 仓库):改指沙箱里的空目录,
    # 测试绝不能对真实仓库跑 git fetch / pull;需要仓库的用例自己再改指
    updater = importlib.import_module(f'{pkg_name}.mod.ops.updater')
    updater.REPO_DIR = os.path.join(sandbox, 'no_repo')
    os.makedirs(updater.REPO_DIR, exist_ok=True)

    env = Env()
    env.plugin_dir = plugin_dir
    env.sandbox = sandbox
    env.app = app
    env.hooks = hook_manager
    env.main = main_mod
    env.pkg = pkg_name
    env.m = lambda name: importlib.import_module(f'{pkg_name}.mod.{name}')

    # 两个机器人
    env.fw_db = os.path.join(sandbox, 'fw_A.db')
    env.bot_a = FakeBot(APPID_A, 'LGTBot', FakeLogService(env.fw_db))
    env.bot_b = FakeBot(APPID_B, '排位管家')
    app._bots[APPID_A] = env.bot_a
    app._bots[APPID_B] = env.bot_b
    env.lgtbot_db = os.path.join(sandbox, 'lgtbot.db')
    make_lgtbot_db(env.lgtbot_db)
    return env


def write_config(env, **values):
    config = env.m('config')
    base = config.defaults()
    base.update({'lgtbot_appid': APPID_A, 'lgtbot_db_path': env.lgtbot_db, 'listen_bot_openid': LGTBOT_IN_B,
                 'ranking_games': list(TEST_GAMES), 'api_port': free_port(), 'api_host': '127.0.0.1'})
    base.update(values)
    ok, errors, _clean = config.save(base)
    assert ok, errors


def event(payload: dict, appid: str = APPID_B, sender=None):
    from core.message.event import Event
    ev = Event.from_websocket(appid, payload)
    if sender is not None:
        ev._sender = sender
    return ev


def group_msg(env, *, b_gid, union_group, author_id, union='', content='', bot=False, username='玩家',
              mentions=None, msg_id=None, et='GROUP_MESSAGE_CREATE'):
    d = {
        'author': {'id': author_id, 'member_openid': author_id, 'bot': bot, 'username': username,
                   'union_openid': union, 'member_role': 'member'},
        'content': content, 'group_id': b_gid, 'group_openid': b_gid,
        'id': msg_id or f'ROBOT1.0_{int(time.time() * 1000)}', 'message_type': 0,
        'timestamp': datetime.now().astimezone().isoformat(timespec='seconds'),
        'mentions': mentions or [],
    }
    if union_group:
        d['union_group_openid'] = union_group
    return event({'op': 0, 's': 1, 't': et, 'id': f'{et}:x', 'd': d}, sender=env.bot_b.sender)


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, default=str)
