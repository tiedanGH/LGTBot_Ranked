"""LGTBot 排位赛插件的功能模块。

    state       跨模块共享状态 + 跨热重载存活的对象容器
    paths       路径常量(data/ 下各文件、框架根目录)
    jsonstore   JSON 原子读写
    framework   主框架访问门面(Application / BotInstance / 绑定 / 日志 / 错误上报)
    config      data/config.yaml 读写与校验
    season      排位赛总开关:关闭时段记录(缓存按它过滤)、是否进行中
    lgtapi      LGTBot 外部消息 API 客户端(让 LGTBot 在排位群执行「%中断」)
    lifecycle   启停编排(钩子、面板、API 服务、后台任务、首次同步)
    sync        同步编排:复制 lgtbot.db → 刷新缓存 → 昵称 → 配对学习映射 → 额度检查
    commands    玩家指令「/排位」、赛事管理员指令「/下周游戏」与入群事件检查

    listener/   监听:gameover(游戏结束消息识别,对照引擎源码)/ lobby(房间消息识别与房间管控)/ hook(before_event 钩子)
    store/      数据:snapshot(复制 lgtbot.db)/ cache(对局缓存)/ names(主框架昵称与群名)
                     / idmap(union ↔ 本插件机器人 openid)/ stats(运行统计)/ runtime(运行状态)
    quota/      额度:period(刷新时段)/ records(本时段额度用完记录、开局中断次数与禁言日志)/ enforcer(额度判定、禁言与提示)
                     / guard(加入警告、开局中断与二次开局禁言)/ atall(刷新时 @全体)/ rematch(同对手连战提醒)
                     / weekly(本周游戏自动切换与切换公告)
    api/        外部查询 API:server(独立 HTTP 服务器)/ payload(返回数据)+ README.md / example_response.json
    webui/      Web 面板:main(页面与路由注册)/ pages/(各标签数据)/ templates/
"""
