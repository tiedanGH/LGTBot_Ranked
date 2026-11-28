"""插件自更新:用本地裸仓库模拟远程,验证检查 / 拉取 / 强制更新 / 初始化仓库,以及不会误操作上层仓库。"""

import asyncio
import json
import os
import shutil
import subprocess
import time

import _env

env = _env.boot()
ck = _env.Checker()
updater = env.m('ops.updater')
update_page = env.m('webui.pages.update')
webui = env.m('webui.main')
from core.plugin import web_pages  # noqa: E402

S = env.sandbox
REMOTE = os.path.join(S, 'remote.git')


def sh(cwd, *args):
    p = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
                       cwd=cwd, capture_output=True, text=True)
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def main_py(version):
    return (f"__plugin_meta__ = {{\n    'name': '测试插件',\n    'version': '{version}',\n"
            f"    'github': 'https://github.com/example/demo',\n}}\n")


def commit_upstream(files: dict, message: str):
    for rel, text in files.items():
        write(os.path.join(SRC, rel), text)
    sh(SRC, 'add', '-A')
    sh(SRC, 'commit', '-q', '-m', message)
    sh(SRC, 'push', '-q', 'origin', 'main')


print('[元数据]')
meta = updater.plugin_meta(main_py('9.8.7'))
ck.eq((meta.get('version'), meta.get('github')), ('9.8.7', 'https://github.com/example/demo'), '从 main.py 文本解析元数据')
ck.eq(updater.plugin_meta('x = ('), {}, '语法错误时返回空')
ck.eq(updater.repo_state(), 'not_repo', '默认指向沙箱空目录，不是仓库')

print('[检查与拉取]')
sh(S, 'init', '-q', '--bare', '-b', 'main', REMOTE)
SRC = os.path.join(S, 'src')
sh(S, 'clone', '-q', REMOTE, SRC)
sh(SRC, 'checkout', '-q', '-b', 'main')
commit_upstream({'main.py': main_py('1.0.0'), 'mod.txt': 'v1\n', '.gitignore': 'data/\n'}, 'init')
DEPLOY = os.path.join(S, 'deploy')
sh(S, 'clone', '-q', REMOTE, DEPLOY)
updater.REPO_DIR = DEPLOY
info = updater.local_info()
ck.eq((info['repo'], info['version'], info['branch'], info['dirty']), ('ok', '1.0.0', 'main', []), '本地状态')
ck.eq(info['remote_url'], REMOTE, '远程地址')
r = updater.check()
ck.check(r['ok'] and r['behind'] == 0 and r['ahead'] == 0 and r['remote_version'] == '1.0.0', f'已是最新 {r.get("message")}')
commit_upstream({'main.py': main_py('1.0.1')}, 'quota: tweak notice')
r = updater.check()
ck.eq((r['behind'], r['remote_version'], [c['subject'] for c in r['incoming']]), (1, '1.0.1', ['quota: tweak notice']),
      '发现远程新提交与新版本号')
ck.eq(updater.cached_check().get('behind'), 1, '检查结果缓存在持久容器里')
view = update_page.data()
ck.check(view['check']['behind'] == 1 and view['version'] == '1.0.0', '面板数据带上次检查结果')
r = updater.pull()
ck.check(r['ok'] and r['changed'] and r['version'] == '1.0.1', f'拉取更新 {r.get("message")}')
ck.eq(updater.local_version(), '1.0.1', '拉取后读到新版本号')
ck.eq(update_page.data()['check'], {}, 'HEAD 变了就不再显示旧的对比结果')
r = updater.pull()
ck.check(r['ok'] and not r['changed'], '没有新提交时提示已是最新')

print('[本地修改与强制更新]')
write(os.path.join(DEPLOY, 'mod.txt'), 'local edit\n')
write(os.path.join(DEPLOY, 'data', 'keep.json'), '{}')
commit_upstream({'mod.txt': 'v2 upstream\n'}, 'webui: change text')
ck.eq(updater.local_info()['dirty'], ['mod.txt'], '列出已跟踪文件的本地修改')
r = updater.pull()
ck.check(not r['ok'] and r.get('suggest_force'), f'本地修改挡住快进时建议强制更新 {r.get("message")}')
r = updater.force()
ck.check(r['ok'], f'强制更新 {r.get("message")}')
with open(os.path.join(DEPLOY, 'mod.txt'), encoding='utf-8') as f:
    ck.eq(f.read(), 'v2 upstream\n', '本地修改被远程版本覆盖')
ck.check(os.path.isfile(os.path.join(DEPLOY, 'data', 'keep.json')), 'data/ 运行数据保留')

print('[上层仓库保护]')
PARENT = os.path.join(S, 'parent')
sh(S, 'init', '-q', '-b', 'main', PARENT)
write(os.path.join(PARENT, 'core.txt'), 'framework\n')
sh(PARENT, 'add', '-A')
sh(PARENT, 'commit', '-q', '-m', 'framework')
head = sh(PARENT, 'rev-parse', 'HEAD')
NESTED = os.path.join(PARENT, 'plugins', 'demo')
write(os.path.join(NESTED, 'main.py'), main_py('1.0.0'))
updater.REPO_DIR = NESTED
ck.eq(updater.repo_state(), 'not_repo', '框架仓库里的插件目录不算仓库')
r1, r2, r3 = updater.pull(), updater.force(), updater.check()
ck.check(not (r1['ok'] or r2['ok'] or r3['ok']), '不是仓库时拒绝拉取 / 强制更新 / 检查')
ck.eq(sh(PARENT, 'rev-parse', 'HEAD'), head, '上层仓库没有被动过')
os.makedirs(os.path.join(NESTED, '.git'))
ck.eq(updater.repo_state(), 'not_repo', '空 .git 目录也不算仓库')
shutil.rmtree(os.path.join(NESTED, '.git'))

print('[初始化仓库]')
PLAIN = os.path.join(S, 'plain')
for rel in ('main.py', 'mod.txt', '.gitignore'):
    write(os.path.join(PLAIN, rel), open(os.path.join(SRC, rel), encoding='utf-8').read())
write(os.path.join(PLAIN, 'data', 'config.yaml'), 'x: 1\n')
updater.REPO_DIR = PLAIN
updater.remote_url_for_init = lambda: REMOTE
r = updater.init_repo()
ck.check(r['ok'], f'初始化为 git 仓库 {r.get("message")}')
info = updater.local_info()
ck.eq((info['repo'], info['branch'], info['dirty']), ('ok', 'main', []), '初始化后跟踪远程分支，文件与远程一致')
ck.eq(sh(PLAIN, 'rev-parse', 'HEAD'), sh(SRC, 'rev-parse', 'HEAD'), 'HEAD 指向远端最新提交')
ck.check(os.path.isfile(os.path.join(PLAIN, 'data', 'config.yaml')), '工作区文件全部保留')
ck.check(not updater.init_repo()['ok'], '已经是仓库时拒绝重复初始化')
BROKEN = os.path.join(S, 'broken')
write(os.path.join(BROKEN, 'main.py'), main_py('1.0.0'))
updater.REPO_DIR = BROKEN
updater.remote_url_for_init = lambda: os.path.join(S, 'missing.git')
r = updater.init_repo()
ck.check(not r['ok'] and not os.path.exists(os.path.join(BROKEN, '.git')), f'中途失败撤销初始化 {r.get("message")}')

print('[互斥与启动自检]')
updater.REPO_DIR = DEPLOY
lock = updater._lock()
lock.acquire()
r = updater.check()
lock.release()
ck.check(not r['ok'] and '进行中' in r['message'], '同一时间只跑一个更新操作')
calls = []
real_check = updater.check
updater.check = lambda: calls.append(1) or {'ok': True, 'behind': 0}
env.m('state').persistent().update_check = {'checked_at': time.time()}
updater.startup_check()
ck.eq(calls, [], '刚检查过就不再联网')
env.m('state').persistent().update_check = {'checked_at': 0}
updater.startup_check()
ck.eq(calls, [1], '超过间隔才在后台检查')
updater.check = real_check


async def routes():
    print('[面板路由]')
    webui.register()
    entry = web_pages.match_route('GET', webui.ROUTE + '/update')
    resp = await entry['handler'](None)
    data = json.loads(resp.text)
    ck.check(data['repo'] == 'ok' and data['version'] == '1.0.1', f'GET /update {str(data)[:120]}')

    class Req:
        def __init__(self, body):
            self.body = body

        async def json(self):
            return self.body

    post = web_pages.match_route('POST', webui.ROUTE + '/update')['handler']
    data = json.loads((await post(Req({'op': 'check'}))).text)
    ck.check(data['ok'] and data['behind'] == 0, f'POST check {data.get("message")}')
    resp = await post(Req({'op': 'nope'}))
    ck.eq(resp.status, 400, '未知操作')
    html = web_pages.get_page_html(webui.PAGE_KEY)
    ck.check('data-tab="update"' in html and 'TABS.update = ' in html and 'id="tab-update"' in html, '更新标签已拼入页面')
    webui.unregister()


asyncio.run(routes())
ck.done()
