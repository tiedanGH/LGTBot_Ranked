# LGTBot 排位赛 · 查询 API

插件启动时另开一个简易 HTTP 服务器（与主框架面板不是同一个端口），**只有一个接口 `GET /`、无需验证**，一次返回全部数据（UTF-8 JSON），并带 `Access-Control-Allow-Origin: *`，网页前端可以直接跨域请求。

- 地址：`http://<服务器>:<api_port>/`，默认 `http://0.0.0.0:18090/`（配置项 `api_host` / `api_port`，面板「配置」标签可改，保存后自动重启服务器）
- 关闭：配置项 `api_enabled: false`
- 数据全部来自插件内存缓存，**请求不会触发任何数据库查询**；缓存只在 LGTBot 排位对局结束（收到游戏结束消息）或配置变更后刷新，频繁轮询也没有额外开销
- 完整返回示例见同目录 [`example_response.json`](example_response.json)

### openid 口径

所有 openid（玩家、群）都是 **LGTBot 机器人视角**的 openid，与 lgtbot.db、LGTBot 机器人在主框架里的用户库一致，三份数据可以直接互相关联。QQ 的 openid 按机器人隔离，这套 id 与本插件所挂机器人看到的 id 不同（插件内部靠 union_openid 换算，调用方不需要关心）。

## GET /

```json
{
  "updated_at": "2026-11-15T20:26:47+08:00",
  "start_time": "2026-11-01 00:00:00",
  "start_ts": 1793462400,
  "games": ["LIE", "示例游戏"],
  "weekly_games": ["LIE"],
  "players": {"0A1B2C3D4E5F60718293A4B5C6D7E8F9": "玩家甲", "4E5F60718293A4B5C6D7E8F90A1B2C3D": ""},
  "groups": {"9F8E7D6C5B4A39281706F5E4D3C2B1A0": "LGTBot 排位一群"},
  "count": 1,
  "matches": [
    {
      "match_id": 1024,
      "end_time": "2026-11-15 19:58:12",
      "end_ts": 1794743892,
      "group_openid": "9F8E7D6C5B4A39281706F5E4D3C2B1A0",
      "game": "LIE",
      "multiple": 1,
      "players": [
        {"openid": "0A1B2C3D4E5F60718293A4B5C6D7E8F9", "score": 30, "rank": 1},
        {"openid": "1B2C3D4E5F60718293A4B5C6D7E8F90A", "score": 12, "rank": 2},
        {"openid": "2C3D4E5F60718293A4B5C6D7E8F90A1B", "score": 12, "rank": 2},
        {"openid": "3D4E5F60718293A4B5C6D7E8F90A1B2C", "score": -4, "rank": 4}
      ]
    }
  ]
}
```

| 字段             | 说明                                                                                                                                                              |
|----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `updated_at`   | 缓存最近一次刷新的时间（服务器本地时间，RFC3339）；插件还没完成首次同步时为空串                                                                                                                     |
| `start_time`   | 排位赛开始时间（服务器本地时间，`YYYY-MM-DD HH:MM:SS`）；未设置时为 `null`，统计排位群全部对局                                                                                                   |
| `start_ts`     | 开始时间的 Unix 时间戳（秒）；未设置时为 `null`                                                                                                                                  |
| `games`        | 比赛游戏列表（按配置顺序）；只有这些游戏的对局计入排位赛，为空时没有对局计入                                                                                                                          |
| `weekly_games` | 本周游戏列表（按配置顺序）；只有这些游戏的对局消耗额度。排位群开非本周游戏时插件会中断房间或提醒玩家「不会计入排位赛」，但打完的这类对局照常出现在 `matches` 里，排位统计是否计入由调用方按此列表过滤；为空表示没设本周游戏，所有比赛游戏都消耗额度；插件每周按排位赛开始日期自动切换本周游戏，以每次返回的列表为准 |
| `players`      | `openid → 昵称`。范围 = 在排位群打过排位的玩家 ∪ LGTBot 主框架库记录到的排位群成员；昵称取自 LGTBot 机器人的主框架用户库，查不到时为空串                                                                            |
| `groups`       | `群 openid → 群名`，覆盖配置里的全部排位群；查不到群名时为空串                                                                                                                           |
| `count`        | `matches` 里的对局数                                                                                                                                                 |
| `matches`      | 计入排位赛的对局，按 `match_id` 升序（即结束先后），字段见下表                                                                                                                           |

### 对局字段

| 字段                 | 说明                                              |
|--------------------|-------------------------------------------------|
| `match_id`         | lgtbot.db 里的对局 id，自增、不重复                        |
| `end_time`         | 结束时间，LGTBot 所在服务器的本地时间，格式 `YYYY-MM-DD HH:MM:SS` |
| `end_ts`           | 结束时间的 Unix 时间戳（秒），不受时区影响，跨时区使用请以它为准             |
| `group_openid`     | 对局所在的排位群                                        |
| `game`             | 游戏名称                                            |
| `multiple`         | 对局倍率（LGTBot 正式游戏的计分倍数）                          |
| `players`          | 参与玩家，按名次排列；只含真人玩家（AI 不入库）                       |
| `players[].openid` | 玩家 openid                                       |
| `players[].score`  | 本局游戏得分                                          |
| `players[].rank`   | 名次：按得分从高到低，同分同名次，下一名跳过并列人数（如 `1 1 3 4 4`）       |

计入排位赛的对局：写入了 lgtbot.db（正式游戏、真人玩家不少于 2 人）、在排位群里结束、游戏在比赛游戏清单里（名称忽略大小写）、倍率不为 0、在排位赛开始时间之后结束。比赛游戏后来才加进清单时，之前在排位群打的这个游戏的对局也会出现在这里。排位赛总开关关闭期间结束的对局不计入：关闭后 `matches` 停在关闭那一刻，重新开启也不补上。

## 错误

出错时同样返回 JSON：`{"error": "说明"}`。

| 状态码 | 场景               |
|-----|------------------|
| 404 | 路径不是 `/`         |
| 405 | 用了 GET 以外的方法     |
| 500 | 服务器内部错误（详情见插件日志） |

## 调用示例

```bash
curl http://127.0.0.1:18090/
```

```python
import requests

data = requests.get('http://127.0.0.1:18090/', timeout=5).json()
names = data['players']
print('比赛游戏：', ' '.join(data['games']), '开始时间：', data['start_time'] or '不限')
for m in data['matches']:
    ranking = ', '.join(f"{p['rank']}. {names.get(p['openid']) or p['openid'][:8]}({p['score']})" for p in m['players'])
    print(m['end_time'], data['groups'].get(m['group_openid'], ''), m['game'], ranking)
```

```javascript
const res = await fetch('http://127.0.0.1:18090/');
const {games, matches} = await res.json();
// 只要某个群或某局之后的对局时，在调用方按 group_openid / match_id 过滤
const recent = matches.filter(m => m.match_id > 1024);
```

API 调用次数（总计 / 按天）在面板「统计」标签里查看。
