# LGTBot 排位赛 · 查询 API

插件启动时另开一个简易 HTTP 服务器（与主框架面板不是同一个端口），**只支持 GET、无需验证**，返回 UTF-8 JSON，并带 `Access-Control-Allow-Origin: *`，网页前端可以直接跨域请求。

- 地址：`http://<服务器>:<api_port>/`，默认 `http://0.0.0.0:18090/`（配置项 `api_host` / `api_port`，面板「配置」标签可改，保存后自动重启服务器）
- 关闭：配置项 `api_enabled: false`
- 数据全部来自插件内存缓存，**请求不会触发任何数据库查询**；缓存只在 LGTBot 排位对局结束（收到游戏结束消息）后刷新，频繁轮询也没有额外开销
- 完整返回示例见同目录 [`example_response.json`](example_response.json)（`/api/all` 的返回）

## 接口一览

| 接口                 | 说明                                |
|--------------------|-----------------------------------|
| `GET /`            | 接口索引（名称、版本、更新时间、可用接口）             |
| `GET /api/names`   | 排位群玩家 openid → 昵称、排位群 openid → 群名 |
| `GET /api/matches` | 排位群内计入排位赛的对局                      |
| `GET /api/all`     | `names` 与 `matches` 合并返回          |

### openid 口径

所有 openid（玩家、群）都是 **LGTBot 机器人视角**的 openid，与 lgtbot.db、LGTBot 机器人在主框架里的用户库一致，三份数据可以直接互相关联。QQ 的 openid 按机器人隔离，这套 id 与本插件所挂机器人看到的 id 不同（插件内部靠 union_openid 换算，调用方不需要关心）。

## GET /api/names

```json
{
  "updated_at": "2026-11-15T20:26:47+08:00",
  "players": {"0A1B2C3D4E5F60718293A4B5C6D7E8F9": "玩家甲", "4E5F60718293A4B5C6D7E8F90A1B2C3D": ""},
  "groups": {"9F8E7D6C5B4A39281706F5E4D3C2B1A0": "LGTBot 排位一群"}
}
```

| 字段           | 说明                                                                                   |
|--------------|--------------------------------------------------------------------------------------|
| `updated_at` | 缓存最近一次刷新的时间（服务器本地时间，RFC3339）；插件还没完成首次同步时为空串                                          |
| `players`    | `openid → 昵称`。范围 = 在排位群打过排位的玩家 ∪ LGTBot 主框架库记录到的排位群成员；昵称取自 LGTBot 机器人的主框架用户库，查不到时为空串 |
| `groups`     | `群 openid → 群名`，覆盖配置里的全部排位群；查不到群名时为空串                                                |

## GET /api/matches

可选查询参数（可组合）：

| 参数                | 说明                                                |
|-------------------|---------------------------------------------------|
| `group=<群openid>` | 只返回该排位群的对局                                        |
| `since_id=<对局id>` | 只返回 `match_id` 大于该值的对局（增量拉取：记下上次拿到的最大 `match_id`） |
| `limit=<N>`       | 只返回最近 N 局（在其他条件之后生效，结果仍按时间先后排列）                   |

`since_id` / `limit` 不是非负整数时返回 `400`。

```json
{
  "updated_at": "2026-11-15T20:26:47+08:00",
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

| 字段                 | 说明                                              |
|--------------------|-------------------------------------------------|
| `count`            | 本次返回的对局数                                        |
| `matches`          | 按 `match_id` 升序（即结束先后）                          |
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

只返回计入排位赛的对局：写入了 lgtbot.db（正式游戏、真人玩家不少于 2 人）、游戏在比赛游戏清单里、倍率不为 0、在排位赛开始时间之后结束。

## GET /api/all

`/api/names` 与 `/api/matches`（不带参数）的字段合并在同一个对象里：`updated_at`、`players`、`groups`、`count`、`matches`。

## 错误

出错时同样返回 JSON：`{"error": "说明"}`。

| 状态码 | 场景               |
|-----|------------------|
| 400 | 查询参数不合法          |
| 404 | 接口不存在            |
| 405 | 用了 GET 以外的方法     |
| 500 | 服务器内部错误（详情见插件日志） |

## 调用示例

```bash
# 昵称表 + 群名表
curl http://127.0.0.1:18090/api/names

# 某个排位群最近 20 局
curl "http://127.0.0.1:18090/api/matches?group=9F8E7D6C5B4A39281706F5E4D3C2B1A0&limit=20"

# 增量拉取：只要 1024 号之后的新对局
curl "http://127.0.0.1:18090/api/matches?since_id=1024"
```

```python
import requests

base = 'http://127.0.0.1:18090'
data = requests.get(f'{base}/api/all', timeout=5).json()
names = data['players']
for m in data['matches']:
    ranking = ', '.join(f"{p['rank']}. {names.get(p['openid']) or p['openid'][:8]}({p['score']})" for p in m['players'])
    print(m['end_time'], data['groups'].get(m['group_openid'], ''), m['game'], ranking)
```

```javascript
const res = await fetch('http://127.0.0.1:18090/api/matches?limit=10');
const {matches} = await res.json();
```

API 调用次数（总计 / 按接口 / 按天）在面板「统计」标签里查看。
