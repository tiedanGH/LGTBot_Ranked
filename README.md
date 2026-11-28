# LGTBot 排位赛

[![tests](https://github.com/tiedanGH/LGTBot_Ranked/actions/workflows/tests.yml/badge.svg)](https://github.com/tiedanGH/LGTBot_Ranked/actions/workflows/tests.yml)

ElainaBot 插件。挂在**与 LGTBot 不同的机器人**上，负责 LGTBot 排位赛的数据与比赛管理：监听 LGTBot 在排位群发出的「游戏结束」消息，复制 lgtbot.db 后刷新缓存，按时段限制每位玩家的排位局数并自动禁言，同时提供玩家指令、Web 面板与对外查询 API。

不依赖、也不修改 LGTBot 主插件，只读取它产生的数据。

## 功能

| 功能      | 说明                                                                              |
|---------|---------------------------------------------------------------------------------|
| 游戏结束监听  | 只有 LGTBot 在排位群发出「游戏结果写入数据库成功」的结算消息时才同步（lgtbot.db 只在这时变化），平时不读库                  |
| 数据安全    | lgtbot.db 先用 SQLite 在线备份复制成 `data/lgtbot_snapshot.db`，插件只查询这份副本；之后的一切查询都走内存缓存   |
| 单时段对局上限 | 默认每个时段 5 局，每天 6:00 / 18:00（服务器本地时间）刷新；打满后在**全部排位群**禁言到下一个刷新时刻，并在对局所在群合并发一条提示    |
| 入群检查    | 已打满上限的玩家加入（或退群再加入）任一排位群时立即禁言并提示，每次重新计算到期时刻                                      |
| 玩家指令    | `我的排位`：排位总对局、今日对局、本时段剩余额度、一位次数与一位率                                              |
| Web 面板  | 概览 / 玩家 / 统计 / 禁言管理 / 配置 / 更新六个标签，配置可视化编辑                                       |
| 在线更新    | 面板「更新」标签用 git 检查并拉取远程新版本，拉取后框架自动热重载本插件                                          |
| 查询 API  | 独立 HTTP 服务器，GET、无需验证：玩家昵称表、群名表、排位群全部对局，见 [mod/api/README.md](mod/api/README.md) |

## 工作原理

```
LGTBot 机器人在排位群发出游戏结束消息
        │（QQ 推给开启「接收全部消息」的本插件机器人）
        ▼
before_event 钩子 ── 只看本插件机器人的事件；学习 union ↔ 本机器人 openid 映射
        │ 作者是配置里的 LGTBot、群是排位群、消息写库成功
        ▼
同步（防抖合并同时结束的多局）
  复制 lgtbot.db → 增量刷新对局缓存 → 刷新昵称 / 群名 → 消息与新对局逐行配对
        ▼
额度检查：按对局顺序累加本时段局数 → 打满的玩家在全部排位群禁言 → 对局群合并提示
```

- **为什么用钩子**：主框架的「屏蔽其他机器人」（`non_at_message.ignore_bot_sender`，默认开启）在插件分发之前就丢掉了机器人发的消息，普通 `@handler` 收不到 LGTBot 的消息；`before_event` 钩子在这道过滤之前执行，开关开不开都能监听。
- **游戏结束的判定**：对照引擎 `bot_core/match/match_running.cc::ApplyChildGameOverFromScores`，结算是一条以「游戏结束，公布分数：」开头的消息，只有带「游戏结果写入数据库成功」的那种写了 lgtbot.db；「游戏结果不记录」「写入数据库失败」都不计。引擎先提交事务再发消息，收到消息时库里一定已有这一局。
- **跨机器人 id**：QQ 的 openid 按机器人隔离，同一玩家 / 群在两个机器人下 id 不同。两个机器人都开通 union_openid 并把主 union_openid 绑定为 LGTBot 机器人的 appid 后，本插件机器人收到的 `author.union_openid` / `union_group_openid` 就是 LGTBot 视角的 id（= lgtbot.db 的 id）。数据、API、面板用 LGTBot 这套 id；禁言、回复、入群用本插件机器人自己的 id，插件自动维护两者的映射（来源：群消息作者与 @ 列表、游戏结束消息与新对局的按序配对、入群事件、成员查询接口、群资料接口）。

## 部署

1. 把插件放到框架的 `plugins/LGTBot_Ranked/`，推荐直接 `git clone` 本仓库到这个位置，之后可以在面板「更新」标签一键拉取新版本；框架自动加载 `main.py`（新目录需要在面板「插件管理」里加载一次，或重启框架）。
2. 在框架「插件管理」里把本插件**只绑定**到排位管理机器人（不要绑 LGTBot 机器人；未绑定时对全部机器人生效）。
3. 本插件机器人需要：
   - 是全部排位群的**群管理员**（禁言接口要求，只能禁言普通成员）
   - 在排位群开启**接收全部消息**（否则 QQ 不会把 LGTBot 的消息推给它）
   - 开通 **union_openid**，主 union_openid 绑定为 LGTBot 机器人的 appid（LGTBot 机器人同样开通）
4. LGTBot 与本插件运行在同一个框架实例里（插件要读取 lgtbot.db 与 LGTBot 机器人在主框架里的用户库）。
5. 打开面板「LGTBot 排位赛 → 配置」：
   - **LGTBot 机器人 appid**：从框架机器人列表里点选
   - **lgtbot.db 路径**：默认 `plugins/LGTBot_ElainaBot/data/engine/lgtbot.db`，页面会显示是否存在
   - **监听的 LGTBot openid**：在「最近看到的机器人」里点「填入」（LGTBot 在本插件机器人视角下的 id）
   - **排位群**：在「最近看到的群」里点「加入排位群」，或每行手填一个 LGTBot 视角的群 openid
6. 「概览」标签的运行检查全绿即可。排位群显示「未映射」时，等群里出现一条消息会自动对上，也可以点「补全群映射」主动查询群资料。

首次运行会以当时 lgtbot.db 的最大对局 id 为基线，不追溯插件安装前的对局。

## 在线更新

面板「更新」标签在插件目录里调用 git：

| 操作          | 说明                                                                  |
|-------------|---------------------------------------------------------------------|
| 检查更新        | `git fetch` 后与远程分支对比，显示远端版本号、待拉取的提交和本地改动                            |
| 拉取更新        | `git pull --ff-only`：只做快进，不产生合并提交，也不会覆盖本地修改                         |
| 强制更新        | `git fetch` + `git reset --hard`：丢弃已跟踪文件的本地修改后对齐远程；`data/` 运行数据不受影响 |
| 初始化为 git 仓库 | 插件目录不是 git 仓库时（如解压部署），按 `__plugin_meta__` 的 github 地址关联远程，现有文件全部保留  |

- 拉取或强制更新成功后，框架的文件监视会在几秒内热重载本插件，刷新面板即可看到新版本
- 只有插件目录**自己就是** git 仓库时才会执行（插件放在框架目录里、框架本身是 git 仓库时不会误操作框架仓库）
- 插件加载后会在后台检查一次远程更新（最多半小时一次），有新提交时「更新」标签亮起红点，不会自动更新
- 服务器需要安装 git，并能访问远程仓库

## 配置项（data/config.yaml）

| 配置项                 | 默认值                                              | 说明                                                   |
|---------------------|--------------------------------------------------|------------------------------------------------------|
| `lgtbot_appid`      | 空                                                | LGTBot 机器人 appid：读取它的主框架用户库（昵称 / 群名 / 群成员），头像链接也按它生成 |
| `lgtbot_db_path`    | `plugins/LGTBot_ElainaBot/data/engine/lgtbot.db` | 相对框架根目录或绝对路径                                         |
| `listen_bot_openid` | 空                                                | LGTBot 机器人在本插件机器人视角下的 openid（机器人没有 union_openid）     |
| `ranking_groups`    | `[]`                                             | 排位群，LGTBot 视角的群 openid；面板里每行一个，`#` 之后是备注             |
| `period_limit`      | `5`                                              | 单时段对局上限（全部排位群合计）                                     |
| `refresh_hours`     | `[6, 18]`                                        | 每日刷新时刻（整点，服务器本地时间）                                   |
| `mute_enabled`      | `true`                                           | 打满上限自动禁言                                             |
| `notice_enabled`    | `true`                                           | 禁言后发提示                                               |
| `api_enabled`       | `true`                                           | 开启查询 API                                             |
| `api_host`          | `0.0.0.0`                                        | API 监听地址（只给本机用填 `127.0.0.1`）                         |
| `api_port`          | `18090`                                          | API 端口                                               |

面板保存或直接改文件都会在几秒内生效；改端口会自动重启 API 服务器，改排位群 / 数据库路径会自动重建缓存。

## 额度与禁言规则

- **计数口径**：只算写入了 lgtbot.db 的、在排位群里结束的对局；全部排位群合计。时段 = [上一个刷新时刻, 下一个刷新时刻)，按对局结束时间归属。
- **打满上限**：本局结束后局数 ≥ 上限的玩家，在全部排位群禁言到**下一个刷新时刻**（官方 `restrict_chat_setting` 接口，`mute_expire_at` 为 RFC3339 绝对时刻，每次调用前重新计算）。QQ 到点自动解禁，插件不做解除操作。
- **成员检查**：对局所在群直接禁言；其他排位群先查询该玩家是否在群里，不在就跳过并记警告，等他入群时由入群检查补上。成员查询接口无权限时退回框架记录的群成员判断。群主 / 管理员无法禁言，只记录。
- **提示**：一局结束可能多人同时打满，合并成一条，回复在这局的游戏结束消息下；禁言失败的玩家会在提示里写明原因。
- **入群检查**：已打满的玩家加入任一排位群（包括退群再进）即禁言并提示。
- **停机补检**：插件重启 / 热重载后，停机期间结束的对局会补做额度检查（没有对应的游戏结束消息，所以只禁言不发提示）。
- **失败处理**：主框架的禁言接口失败时只返回结果、不会上报，插件会把失败写进框架报错日志与面板禁言日志。
- 面板「禁言管理」可以手动解除某位玩家的禁言，或「检查本时段并补禁」；手动解除过的不会被补禁。

## 玩家指令

| 指令                         | 说明                                                    |
|----------------------------|-------------------------------------------------------|
| `我的排位`（别名 `排位信息` / `排位额度`） | 任何人可用，群聊 / 私聊均可：排位总对局、今日对局、本时段已用 / 剩余额度与刷新时刻、一位次数与一位率 |

## 数据文件（data/，不进仓库）

| 文件                   | 内容                                      |
|----------------------|-----------------------------------------|
| `config.yaml`        | 插件配置                                    |
| `lgtbot_snapshot.db` | lgtbot.db 副本，插件只查询这一份                   |
| `idmap.json`         | union ↔ 本插件机器人 openid 映射，以及最近看到的机器人 / 群 |
| `mutes.json`         | 本时段达上限记录与禁言日志                           |
| `stats.json`         | API 调用、同步、禁言等运行计数                       |
| `runtime.json`       | 额度处理进度、最近一次同步与游戏结束消息                    |

## 文件结构

```
LGTBot_Ranked/
├── main.py                 入口：元数据、捕获 PluginContext、注册 handler、on_load / on_unload
├── mod/
│   ├── state.py            共享状态 + 跨热重载存活的对象容器
│   ├── paths.py            路径常量
│   ├── jsonstore.py        JSON 原子读写
│   ├── framework.py        主框架访问门面（机器人、绑定、钩子、日志、错误上报）
│   ├── config.py           配置读写与校验
│   ├── ranking.py          排位群集合（误填成本机器人视角的群 id 时自动换算）
│   ├── lifecycle.py        启停编排
│   ├── sync.py             同步编排与游戏结束消息配对
│   ├── commands.py         玩家指令与入群检查
│   ├── listener/           gameover.py 游戏结束消息解析 / hook.py before_event 钩子
│   ├── store/              snapshot / cache / names / idmap / stats / runtime
│   ├── quota/              period 刷新时段 / records 达上限记录 / enforcer 禁言与提示
│   ├── api/                server.py HTTP 服务器 / payload.py 返回数据 / README.md / example_response.json
│   ├── ops/                updater.py 在线更新（git 检查 / 拉取 / 强制更新 / 初始化仓库）
│   └── webui/              main.py 页面与路由 / pages/ 各标签数据 / templates/ 页面模板
├── .github/workflows/      tests.yml：推送与 PR 时自动跑测试
├── tests/                  测试（不同步到运行目录）
└── tools/sync_to_test.sh   同步到测试环境并校验 SHA1
```

## 测试

测试复用 ElainaBot 框架的真实 `core` 包（Event 解析、HookManager、装饰器、面板注册表），机器人与应用为假对象，数据全部落在临时目录。用能 import 框架 `core` 包的 Python 3.11+（框架自己的运行环境即可）执行：

```bash
FRAMEWORK_ROOT=<框架根目录> python tests/run_all.py
```

默认测试 `<框架根目录>/plugins/LGTBot_Ranked`（同步过去的那份）；加 `PLUGIN_DIR=<插件目录>` 可直接测工作区，带子串参数可只跑部分用例（如 `python tests/run_all.py flow`）。

推送到 main 或向 main 发 PR 时，GitHub Actions 会检出框架仓库最新的 main，把插件放进它的 `plugins/LGTBot_Ranked`，分别用 Python 3.11 与 3.13 跑全部测试（`.github/workflows/tests.yml`）；也可以在 Actions 页手动运行。

把已提交的改动同步到测试环境：`bash tools/sync_to_test.sh <测试环境框架的 plugins 目录>`（也可用环境变量 `TEST_PLUGINS`）。
