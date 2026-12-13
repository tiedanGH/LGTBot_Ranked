# Project Conventions for AI Assistants

> 本文件约束 Claude 等 AI 助手在本项目（`LGTBot_Ranked`，LGTBot 排位赛插件）下的协作行为。
> 与日常对话指令冲突时以本文件为准；用户在对话里明确改口的除外。

---

## 1. 修改边界

| 范围                                                     | 是否可改                                                           |
|--------------------------------------------------------|----------------------------------------------------------------|
| 本仓库全部文件                                                | ✅ 可改                                                           |
| ElainaBot 主框架（`core/` / `web/` / 根目录 `main.py`）        | ❌ 不可改                                                          |
| LGTBot 主插件 `plugins/LGTBot_ElainaBot/`（含 lgtbot 引擎子模块） | ❌ 不可改，也不能 import 它的模块 —— 本插件只读它产生的数据，要它执行指令时走它的外部消息 API（§5.10） |
| 原始 `lgtbot.db`                                         | ❌ 只能复制，**绝不直接查询或写入**                                           |

需要改主框架或 LGTBot 主插件时，先向用户说明并征得同意。

---

## 2. 开发流程

- **每次改完都要提交，并同步到测试环境**：`bash tools/sync_to_test.sh <测试环境框架的 plugins 目录>`（也可用环境变量 `TEST_PLUGINS`）。脚本拒绝在有未提交改动时运行、只同步 git 已跟踪文件、`tests/`、`tools/` 与 `.github/` 不同步、删除测试目录里仓库已不存在的文件、逐文件 SHA1 校验，`data/` 原样保留
- 同步测试环境不等于上线；上线与推送都由用户操作
- **本机路径、服务器地址与路径一律不写进仓库**（代码、注释、测试、文档都不行）；脚本和测试要用的目录通过命令行参数或环境变量传入
- 用户常在 IDE 里同时编辑工作区文件：动手前先看 `git diff`，用户的删改与格式调整一律保留
- 测试环境的 `data/` 与 `__pycache__/` 永不反向覆盖、不进仓库
- 新插件目录第一次放进测试环境时框架不会自动加载（文件监视只看已加载的插件），需要用户在面板「插件管理」里加载或重启框架

---

## 3. Git 提交规范

**标题英文，正文中文。**

```
<前缀>: <英文标题>

- <改动条目>
- <改动条目>

Co-Authored-By: <协作模型> <noreply@anthropic.com>
```

- 标题全英文、冒号后小写开头、祈使句、≤60 字符、不加句号；不写 `feat:` / `fix:` 这类约定式前缀
- 前缀 = 本次改动的**功能域**，与动了哪些文件无关：`listener`（游戏结束监听 / 钩子）/ `sync`（同步与配对）/ `quota`（额度、禁言、入群检查）/ `api`（查询 API）/ `webui`（面板）/ `config`（配置体系）/ `idmap`（跨机器人 id 映射）/ `command`（玩家指令）/ `ci`（测试、CI 与工具）/ `doc`（单独改文档）；跨功能域的大特性无前缀
- 正文用中文写**改了什么、怎么改的**；一条一行，不在句中换行；不写修改前的表现、不举例、不写具体数据
- 单文件小改只写标题；跨文件 / 行为有变化必须写正文
- 结尾保留 `Co-Authored-By`，署名填本次实际使用的模型
- 用 `git add <具体文件>` 显式暂存，禁用 `git add .` / `git add -A`
- **只在本地提交，不执行任何 push**（包括 `-u`、强推、推 tag），推送一律由用户操作

---

## 4. 版本号

版本号只写在 `main.py` 的 `__plugin_meta__['version']`，格式 `主.大.小`（如 `1.0.1`）；面板「更新」标签从这里读，不要在别处再写一份。

- **小版本**：提交涉及插件主逻辑时，除非用户明确说不动版本号，**把小版本 +1**（`1.0.0` → `1.0.1`），和改动放在同一个 commit 里，不单独提交；有正文时最后一条写 `- 更新版本至 v1.0.1`（只写标题的提交不为它单独加正文）
- **主逻辑**：插件运行时加载或执行的代码 —— `main.py`、`mod/`（含面板模板）；一个提交里只要有一处主逻辑改动就照常 +1
- **不动版本号**：不进入插件运行的改动 —— 测试（`tests/`）、工具脚本（`tools/`）、CI 配置（`.github/`）、文档（README / CLAUDE.md / API 文档等）与注释；修正提交（amend）也不再重复 +1
- **大版本**：用户要求时才升（`1.0.x` → `1.1.0`，小版本归零），**单独一个 commit**，只改版本号，标题 `bump version to 1.1.0`
- **发布版本不需要编写 release 文本**
- **不打 tag**：tag 一律由用户手动添加

---

## 5. 关键设计约束（改代码前必读）

### 5.1 跨机器人 id

- QQ 的 openid 按机器人隔离：同一玩家 / 群在 LGTBot 机器人和本插件机器人下的 openid **不同**
- 两个机器人都开通了 union_openid，主 union_openid 绑定为 LGTBot 机器人的 appid，所以本插件机器人收到的 `author.union_openid` / `d.union_group_openid` **就是** LGTBot 视角的 id（= lgtbot.db 的 `user_id` / `group_id`）
- **对外口径统一用 LGTBot 视角的 id**：缓存、API、面板、配置里的排位群；**调用 QQ 接口用本插件机器人自己的 id**：禁言、回复、入群事件
- 两边换算只走 `store/idmap.py`；新增需要 id 的功能时先想清楚是哪一边的 id
- 机器人账号的 union_openid 为空，所以「监听的 LGTBot openid」只能填它在本插件机器人视角下的 id
- 读 union 字段要读**原始事件**（`event.raw['d']`）：主框架开了 `use_union_id_for_group` 时会把 `event.user_id` 换成 union，读原始字段两种情况都对
- 群的 union 优先取框架解析好的 `event.union_group_openid`，取不到再读 `d.union_group_openid`（兼容还没有这个字段的旧版框架）
- 群映射还可以用 `ranking.fill_group_mapping()` 主动补全：查询群资料接口（`get_group_info()`，30 QPM）读响应里的跨应用群 OpenID；只在面板手动触发，不自动批量调用

### 5.2 监听

- 主框架的「屏蔽其他机器人」（`non_at_message.ignore_bot_sender`，默认开）在插件分发之前就丢弃机器人消息，`@handler` 收不到 LGTBot 的消息 —— 游戏结束与房间消息只能在 `before_event` 钩子里识别（`listener/hook.py`）
- 钩子对**所有机器人**的事件都会触发、不经过插件绑定过滤，必须自己用 `framework.is_listener_bot()` 筛选
- 钩子只读不改、**必须原样返回 event**，内部异常全部吞掉；不能在钩子里做 I/O 或等待，重活交给 `sync.SYNC`（同步用 `request`，中断、禁言、发提示用 `spawn`）
- 钩子按 owner 注册，热重载时先 `unregister_owner` 再注册

### 5.3 游戏结束消息

- 格式完全取决于引擎 `bot_core/match/match_running.cc::ApplyChildGameOverFromScores`：开头「游戏结束，公布分数：」，只有带「游戏结果写入数据库成功」的才写了库
- 「写入数据库成功」段的行顺序 = `user_with_match` 插入顺序（都按 score_info 遍历），每行的零和 / 头名 / 等级分数用来和库里新对局逐行比对（`gameover.fingerprint_matches`），对上后按位置学 id 映射、确定提示回复到哪条消息
- 引擎这段文案若有变化，必须同步改 `listener/gameover.py` 和测试里的 `gameover_text()`
- 其他机器人收到 LGTBot 的 markdown 消息时，`content` 是 markdown 原文，@ 被 QQ 换成接收方自己的 `<@member_openid>`

### 5.4 数据读取

- lgtbot.db 只能经 `store/snapshot.copy()`（SQLite 在线备份 API，源库 `mode=ro`）复制到 `data/lgtbot_snapshot.db` 再读
- 只在收到游戏结束消息、插件启动、配置变更、面板手动时同步；API 与面板的一切查询都走内存缓存，**不许在请求路径上查库**
- 缓存对象写时复制：工作线程建好新对象，回事件循环 `cache.install()` 一次换上
- 缓存的 `matches` 是排位群全部对局（游戏结束消息配对用），`ranked` 是计入排位赛的子集：比赛游戏（名称忽略大小写）、排位赛开始时间之后结束、倍率不为 0（`cache.is_ranked`）；统计、额度、指令、面板、API 一律读 `ranked` 及其聚合，不要直接遍历 `matches`
- 额度只算排位对局里的本周游戏（`enforcer.quota_filter`，没设本周游戏时排位对局都算）；本周游戏按当前配置即时生效，不进缓存、不触发重建，统计与 API 照常包含非本周游戏的对局
- 比赛游戏与开始时间记在缓存里，配置一变就全量重建，之前的对局按新口径重新计入；和改上限一样不自动补禁
- 查询 API 只有一个接口 `GET /`，一次返回全部数据（`api/payload.py`）；要加内容就加字段，不另开接口
- LGTBot 机器人的主框架用户库（昵称 / 群名 / 群成员）可以直接只读查询，不复制；只查排位群相关的行（`store/names.py`）

### 5.5 额度与禁言

- 额度用完只提示、不禁言（`enforcer.process_new_matches`）；额度用完的玩家加入排位游戏时警告、开局时中断（`quota/guard.py`），开局次数记在 `RECORDS` 该玩家条目的 `interrupts`，同一时段第 `SENTENCE_AT`（2）次起判禁言（`is_sentenced`），在全部排位群禁言到下一个刷新时刻；没配 token 或中断失败也照样计次、照样禁言
- 入群禁言、面板补禁、游戏结束时的补禁只针对已判禁言、且没被手动解除过（`pardoned`：任一群状态为 `unmuted`）的玩家；只中断过一次的不禁言
- 官方接口 `POST /v2/groups/{group_openid}/restrict_chat_setting`：op=add，`mute_expire_at` 为 RFC3339 绝对时刻，最长 30 天，60 QPM，机器人须是群管理员，只能禁言普通成员
- 到期时刻**每次调用前**按当下重算到下一个刷新时刻（`quota/period.py`），不用「禁言 N 分钟」
- 开局所在群直接禁言；其他排位群先查成员（`GET /v2/groups/{g}/members/{m}`，30 QPM，内测能力，多数机器人返回 11253 / 40012010 无权限，无权限当天不再调，次日 0 点后再试）；查不到时读主框架记录（本插件机器人的 `get_group_record`，member_openid 和 union 两种 id 都比，再加 LGTBot 库的排位群成员），记录只能证明在群里；都没有就直接尝试禁言，失败记「不在群内」、不 report
- 主框架的禁言接口失败时只返回 `(False, 响应)` 不上报，失败要自己 `framework.report()`；**消息发送**失败时框架按机器人配置 `message.send_error_response`（默认开）自动回发 api_error 模板，不需要再处理
- 首次运行以当时最大对局 id 为基线不追溯；`runtime.last_processed` 之后的对局才做额度检查，热重载不会重复提示
- 刷新时刻与「今日」一律按服务器本地时间，与 lgtbot.db 的 `finish_time`（引擎写入时的服务器本地时间）同一时区，不提供时区配置

### 5.6 热重载

- 框架热重载会销毁重建 `plugins.LGTBot_Ranked.*` 全部模块；需要跨重载清理的对象（API 服务器 runner）挂在 `state.persistent()` 上
- `on_load` 时框架已把 PluginContext 复位，`register_route` 记不到 owner，卸载时框架不会代清路由 —— `webui.unregister()` 必须逐条注销
- 持久数据（映射、记录、统计、运行状态）在内存里改、由后台任务每 30 秒落盘，卸载时强制落盘

### 5.7 在线更新

- 面板「更新」标签在插件目录里跑 git（`ops/updater.py`）：检查（fetch 后对比 `origin/<分支>`）、拉取（`pull --ff-only`）、强制更新（`fetch` + `reset --hard`）、给非 git 部署的目录「初始化为 git 仓库」（远程取 `__plugin_meta__['github']`）
- **插件目录必须自己就是仓库根**（`.git` 存在且 `rev-parse --show-toplevel` 就是插件目录）才允许操作：插件放在框架目录里时框架本身可能也是 git 仓库，否则 git 命令会作用到框架仓库上
- git 命令一律在工作线程里跑、带超时、关掉交互提示；更新操作互斥，锁挂在 `state.persistent()`
- 拉取成功后不需要额外处理：`.py` 文件变化会触发框架热重载；新版本号从 `main.py` 文件读，热重载前面板就能看到
- 插件加载后在后台低频检查一次（距上次检查不足半小时就不联网），只点亮标签红点、不自动更新
- 测试工装默认把 `updater.REPO_DIR` 指向沙箱空目录，**测试绝不能对工作区或测试环境跑 git fetch / pull**；更新相关用例用本地裸仓库模拟远程

### 5.8 房间管控与开局检查

- LGTBot 建房、加入 / 退出、改设置的回复末尾带 `BriefInfo`：「游戏名称：X」「- 倍率：N」（引擎 `match_phase_base.cc`；试玩局显示「倍率：0（开启计分后为 N）」）；建房那条含「报名比赛」（`match_manager.cc::StartGame`），加入那条以「玩家 <@X> 加入了游戏」开头（`match_lobby.cc::Join`）
- 开局时 `match.cc` 用 BoardcastAtAll 先 @ 全部玩家再写「游戏开始，您可以使用「帮助」命令」，不带游戏名称；房间解散 / 中断写「游戏已解散」「游戏已中断」，所有人退出写「所有玩家都退出了游戏，游戏解散」。一个群同一时刻只有一个房间，`listener/lobby.py` 按群记住最近一次的房间信息（`remember` / `room_of`），解散、中断、游戏结束时 `forget`；开局前没见过房间信息的（插件刚重启）跳过
- 判定顺序 `unlisted`（不在比赛游戏清单）→ `offweek`（设了本周游戏而它不是本周游戏）→ `zero`（倍率 0）；前两种是 `BLOCKED`，`lobby.can_interrupt()`（排位赛进行中、配了 token、比赛游戏清单不为空）时经消息 API 中断并说明只能开哪些游戏，否则只提醒；`zero` 只提醒。提醒与说明都回复在 LGTBot 那条消息下，同一房间只在判定变化时处理一次，建房或房间结束后重新判定；开局时房间仍是 `BLOCKED` 就再中断一次
- 额度用完的玩家：加入警告只针对消耗额度的房间（`check` 返回空）；开局消息的 @ 列表里有额度用完的就中断、记次、警告，第二次起禁言（`quota/guard.py`）。@ 里是本插件机器人视角的 openid，经 id 映射换成 LGTBot 视角
- 非本周游戏的提醒对玩家说「不会计入排位赛」，指 API 调用方（官方排位统计）不计入；本插件仍把它记作排位对局，统计与 API 照常包含，调用方按 `weekly_games` 过滤
- LGTBot 桥接层编译引擎时把指令前缀 `META_COMMAND_SIGN` 设成 `/`（引擎默认 `#`）：识别引擎文案不依赖前缀，给玩家的提示里写指令一律用 `/`（如「/退出」）
- 引擎这几段文案若有变化，必须同步改 `listener/lobby.py` 和测试里的 `room_text()` / `start_text()` / `closed_text()`

### 5.9 排位赛总开关

- `ranked_enabled`（`season.py`）：关闭时在运行状态记下 `closed_since`，重新开启时收进 `closed_windows`；缓存按这些时段过滤（`cache.closed`），关闭期间结束的对局永不计入，重启、重新开启都不补算；插件没运行时改的开关在启动时由 `season.reconcile()` 补记
- `season.in_progress()`：开关开启且过了开始时间（没设开始时间算已开始）；房间中断、加入警告、开局检查与刷新 @全体 只在这时做，开始时间之前房间只提醒
- 关闭期间：钩子不处理游戏结束与房间消息（不中断、不提醒），同步不做额度检查与连战提醒（处理进度照常推进），入群不检查，补禁拒绝，不发刷新 @全体、不自动切换本周游戏，`/排位` 回复「排位赛已结束」、结束时间与结束前的对局数 / 一位数据（不含额度）；id 映射照常学习
- 「🏆 排位赛数据查询」按钮（跳转排位赛官网）统一由 `enforcer.site_buttons()` 生成：按钮写 `{'text', 'link'}`，框架转成跳转链接（action type 0）；`/排位` 用框架 `event.reply(内容, 按钮)` 附上，额度用完提示、同对手连战提醒、刷新 @全体与本周游戏切换公告用 `send_to_group(..., buttons=)`；网址取配置 `site_url`，换赛季改配置即可，留空不附
- lgtbot.db 的结束时间只精确到秒：关闭 / 重新开启的同一秒内结束的对局归属可能差一秒，测试里造对局要跨过那一秒

### 5.10 LGTBot 消息 API

- 本插件机器人和 LGTBot 机器人互相屏蔽，本插件发的消息 LGTBot 收不到；要 LGTBot 执行指令只能调 LGTBot 插件的外部消息 API（`mod/lgtapi.py`）：`POST /api/ext/lgtbot/message`，`Authorization: Bearer <token>`，请求体 `{"group_openid", "content"}`，与主框架共用 HTTP 端口（`lgtbot_api_url` 留空时取 `framework.server_port()`）
- 引擎把请求当作 token 绑定玩家在该群真实发出的消息处理：「%中断」是管理指令，按绑定玩家判断权限，token 必须绑定 LGTBot 超级管理员（外部消息没有群身份，群主 / 群管理员代理不生效）；`group_openid` 用 LGTBot 视角的群 id
- 不带比赛 id 的「%中断」强制结束该群当前的房间（未开始的解散，已开始的不写库），引擎回复「中断成功」并 @ 全部玩家「游戏已解散」，这条消息会让 lobby 清掉房间信息
- 返回成功只代表引擎已收到；失败要 `framework.report()`，最近一次结果记在 `RUNTIME.lgtapi_last`，面板概览展示
- token 是密钥：配置类型 `secret`，面板用密码框，不写进日志与报错上下文
- 只用这枚用户 token；LGTBot 的自动化 token 还能编译、重启 LGTBot，不要让本插件持有（刷新 @全体 因此由本插件机器人自己发）

### 5.11 刷新 @全体

- 由本插件机器人自己发主动消息（`quota/atall.py`），不经 LGTBot：官方 markdown 标签 `<qqbot-at-everyone />`，必须用 markdown 发（`msg_type=2`）；要求机器人是该群管理员 / 群主且该群开了主动消息，发之前查 `get_group_bot_state`（`member_role` / `allow_proactive_msg`），不满足的群记下原因不发
- 每天只在最后一个刷新时刻（`period.last_point()`，取 `max(refresh_hours)`）发一批；后台每 `POLL` 秒检查，刷新时刻后 `GRACE` 秒内补发；批次标识（刷新时刻）记在 `RUNTIME.at_all`，先占批次再发，重启 / 热重载不重发
- 排位赛不在进行中（关闭或还没到开始时间）不发；测试把 `atall.POLL` 调大，直接调 `due()` / `send_all()`

### 5.12 同对手连战提醒

- `quota/rematch.py`：同步在额度检查之后调 `rematch.remind()`，只回复本次新增、配上了游戏结束消息的对局（先发额度提示再发连战提醒），停机补检的对局不提醒；出错只记日志，不影响处理进度
- 双人对局 = 对局里正好记了两名不同玩家，且不在 `RUNTIME.multi_matches` 里（`pair_of`）：引擎只要真人不少于 2 人就写库、电脑不写进库，两名真人加电脑的多人对局在库里也是两名玩家；`note_multi()` 按游戏结束消息里的座位数（`parsed.scores` 含电脑）认出这类对局，记下 id（只留最近 `KEEP_MULTI` 局），不提醒也不计数；停机补检的对局没有消息，按库里的人数算
- 按游戏分开计数（`config.game_key`）；只数消耗额度的排位对局（`enforcer.quota_filter`），全部排位群合计
- 「当天」= 这局结束那天的服务器本地 0 点起（`period.day_range(m.ts)`），与 `refresh_hours` 无关；数 id 不大于当前局的对局，官方排位统计从第 `DECAY_FROM`（3）局起（含这一局）递减，所以同一游戏第 `REMIND_FROM` = `DECAY_FROM` - 1（2）局结束起就提醒，文案带游戏名并写「从第 3 把开始排位赛分数会递减」
- `cache.iter_since()` 倒序扫到比起点早一小时就停，前提是 id 越大结束越晚：测试里造早于今天的对局要先插入（id 更小），否则会截断其他统计

### 5.13 本周游戏自动切换与赛事管理员

- `quota/weekly.py`：周阶段从 `ranked_start` 那天算起（只看日期），第 k 次切换在开始日期之后第 7k 天的 0 点（`switch_at`），即开始那天算第 1 天、每 7 天一周；例：12月6日（周日）0 点或 8 点开始 → 12月13日（周日）0 点第一次切换
- 切换 = `next_weekly_games` 换成 `weekly_games` 并清空下周游戏（下周游戏为空时本周游戏同样换成空），再经 `atall.broadcast()` 在全部排位群发切换公告：主动消息、不 @全体，只要求该群开了主动消息、不要求管理员，附官网按钮
- 进度记在 `RUNTIME.week_switch`（开始日期 `start` + 最近一次切换的日期 `key`）：`due()` 发现没有进度或开始日期变了只记下当前进度、不切换；`switch()` 先写进度并强制落盘再改配置，重启不会二次切换（二次切换会把本周游戏换成已清空的下周游戏）；停机错过切换时刻时启动后补做一次
- 排位赛关闭或没设开始时间时不切换；后台每 `POLL` 秒检查，测试把 `weekly.POLL` 调大，直接调 `due()` / `switch()`
- 赛事管理员 `event_admins`（配置类型 `users`，每行一个 openid，校验同排位群）：`/下周游戏` 只认这些人，LGTBot 视角或本插件机器人视角的 openid 都认；指令和游戏之间要有空白，游戏按顿号 / 逗号 / 空白拆分，只认比赛游戏清单里的游戏，有不认识的整条不录入，回复只说个数、不回显输入

---

## 6. 代码风格

- 入口 `main.py` 只做四件事：元数据、捕获 PluginContext、注册 handler、`on_load` / `on_unload`；逻辑一律放 `mod/`
- 按功能拆子包：`listener/` 监听、`store/` 数据、`quota/` 额度、开局检查、禁言、连战提醒、刷新提醒与本周游戏切换、`api/` 查询 API、`webui/` 面板、`ops/` 运维（在线更新）；新功能先放进最契合的子包，职责明显独立才新建文件
- 对 `core.*` 的运行期依赖集中在 `mod/framework.py`（`@handler` 装饰器与 `web_pages` 注册除外）
- 语法与标准库用法要兼容框架支持的最低版本 Python 3.11（CI 同时在 3.11 与 3.13 上跑测试）
- 路径一律 `paths.data_file(...)` / `paths.DATA_DIR` 属性访问，不要 from-import 成常量（测试靠改 `paths.DATA_DIR` 重定向）；import 时不落盘
- 每个 `.py` 顶部有简明 docstring 说明职责；注释只写代码看不出来的原因，不保留排查过程，不提旧版本行为
- 面向玩家 / 面板的中文文案用全角标点；不在任何回复里回显用户输入
- 面板模板按标签放在 `webui/templates/<标签>/`，所有动态文本经 `esc()` 转义（昵称是不可信内容）
- Markdown 表格保持列对齐（按字符数补空格，与 IDE 格式化一致），改动表格时整表重新对齐

---

## 7. 测试

- 测试在 `tests/`（提交进仓库，但不同步到运行目录），用能 import 框架 `core` 包的 Python 3.11+（框架自己的运行环境）执行：
  ```bash
  FRAMEWORK_ROOT=<框架根目录> python tests/run_all.py
  ```
- 默认测试 `<框架根目录>/plugins/LGTBot_Ranked`，即**同步到测试环境的那份**（证明部署副本是好的）；开发中可加 `PLUGIN_DIR=<工作区目录>` 测工作区
- 工装 `tests/_env.py` 复用框架真实 `core` 包，只把 `core.application` 换成假应用；全部落盘进临时目录，**绝不能在工作区或测试环境生成 `data/`**
- `_env.write_config()` 默认把 `TEST_GAMES` 设为比赛游戏：用例造对局要用这些游戏名，测「不计入」时用清单外的名字
- `tests/test_guard.py` 测房间管控、开局中断、二次禁言、刷新 @全体、本周游戏自动切换与赛事管理员指令：LGTBot 消息 API 用 `_env.FakeLgtApi`（本机 aiohttp 服务）替身，记录收到的请求、可设返回，**绝不连真实 LGTBot**
- **CI**：`.github/workflows/tests.yml` 在推送到 main、向 main 发 PR 时自动跑全部测试，也可在 Actions 页手动触发（框架更新后用来确认兼容）：检出框架仓库 `ElainaCore/ElainaBot_v2` 最新的 main，把本仓库放到它的 `plugins/LGTBot_Ranked`，装框架的 `requirements.txt` 后分别用 Python 3.11 与 3.13 执行 `tests/run_all.py`
- CI 里只有干净的框架检出（配置只有示例文件）和框架依赖：测试不能依赖框架配置文件、真实数据、外网或 secrets；测试要用到框架依赖以外的第三方包时，同步在 workflow 里安装
- 改动行为时同步补测试

---

## 8. 文档

| 文件                              | 内容                                                                |
|---------------------------------|-------------------------------------------------------------------|
| `README.md`                     | 功能、工作原理、部署、配置项、额度与禁言规则、房间管控、本周游戏自动切换、同对手连战提醒、刷新提醒、指令、数据文件、文件结构、测试 |
| `mod/api/README.md`             | 查询 API 调用说明（接口、参数、字段、错误、示例）                                       |
| `mod/api/example_response.json` | `GET /` 返回示例（示例数据一律用虚构 id，不放真实玩家数据）                               |

- 仓库是公开的：文档只写开发细节与要求，不写本机 / 服务器路径与具体部署环境
- 功能、配置项、文件结构、API 字段有变化时，在同一个 commit 里同步更新对应文档
