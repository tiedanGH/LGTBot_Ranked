"""逐个子进程跑 tests/test_*.py,最后确认工作区没有被测试造出 data/。

用能 import 框架 core 包的 Python 3.11+(框架自己的运行环境)执行:
    FRAMEWORK_ROOT=<框架根目录> python tests/run_all.py
默认测试 <框架根目录>/plugins/LGTBot_Ranked(同步到测试环境的那份,证明部署副本是好的);
开发中想直接测工作区就加 PLUGIN_DIR=<工作区目录>。可带子串过滤:python tests/run_all.py flow
"""

import glob
import hashlib
import os
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import _env  # noqa: E402

framework_root, target = _env.resolve_dirs()


def _sha1(path):
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


if os.path.normpath(target) != os.path.normpath(WORKSPACE):
    drift = []
    for path in glob.glob(os.path.join(WORKSPACE, '**', '*'), recursive=True):
        rel = os.path.relpath(path, WORKSPACE)
        top = rel.split(os.sep)[0]
        if os.path.isdir(path) or top in ('.git', '.github', 'tests', 'tools', 'data', '.idea') or '__pycache__' in rel:
            continue
        other = os.path.join(target, rel)
        if not os.path.isfile(other) or _sha1(other) != _sha1(path):
            drift.append(rel)
    if drift:
        print(f'⚠ 测试环境副本与工作区不一致（{len(drift)} 个文件，如 {drift[0]}），结果反映的是测试环境那份')

filters = sys.argv[1:]
failed = []
for test in sorted(glob.glob(os.path.join(HERE, 'test_*.py'))):
    name = os.path.basename(test)
    if filters and not any(f in name for f in filters):
        continue
    print(f'== {name}')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', FRAMEWORK_ROOT=framework_root, PLUGIN_DIR=target)
    proc = subprocess.run([sys.executable, test], cwd=HERE, env=env, capture_output=True, text=True)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith(('[', '  '))]
    print('\n'.join(lines))
    if proc.returncode != 0:
        failed.append(name)
        print(proc.stderr[-3000:])

if os.path.isdir(os.path.join(WORKSPACE, 'data')):
    print('✗ 工作区出现了 data/ 目录')
    failed.append('workspace-data')
print('全部通过' if not failed else f'失败：{", ".join(failed)}')
sys.exit(1 if failed else 0)
