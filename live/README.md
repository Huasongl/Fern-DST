# 直播浏览器源

直播姬添加一个透明浏览器源，地址填 `http://127.0.0.1:18963/`，画布建议用 1920 × 1080。游戏画面另用游戏窗口采集。页面只显示四人行动、饱食、今日任务、修复进度和房主立绘。它不采集桌面或音频，也不收发弹幕或控制游戏。

## 前十天的复盘

在本轮配置开启 `daily_plan` 后，主线跟随游戏日。看板按角色显示饱食、生命和理智。点树成功和木炭入包分别统计，派单不计入成功。每晚暂停后核对四人的行动回执、物资与生存状态，再决定是否通过。

| 天数 | 主线 | 重点核对 |
| --- | --- | --- |
| 1 | 探矿备火，顺路点树 | 夜里每人有光，记录点火位置 |
| 2 | 收炭采石，起锅 | 六炭、三石砖、六树枝，确认锅已落地 |
| 3 | 稳住肉源 | 小克黄昏留意绿菇，夜里有光再采蓝菇 |
| 4 | 建石火坑 | 小克有需要时烤菇，核对理智变化 |
| 5 | 开田播种 | 确认小克有可再次获取的理智补给和备用采集点 |
| 6 | 建二本 | 补工具、背包 |
| 7 | 分区移栽 | 确认种植区、通道和雪球机预留位 |
| 8 | 备战猎犬 | 检查武器护甲 |
| 9 | 建帐篷 | 其他三人先备口粮，小克不依赖睡眠 |
| 10 | 盘点越冬物资 | 核对食物、柴火和保暖缺口 |

## 预览

在仓库根目录运行以下命令。预览使用固定的复盘示例，不读取游戏存档。按 Ctrl+C 结束预览。

```powershell
.\venv\Scripts\python.exe -B live\live_board.py --preview
```

预览只从可选的 `live_round.json` 读取房主设置。预览和实播都可用 `http://127.0.0.1:18963/?host=wendy` 临时切换到温蒂，用 `?host=wickerbottom` 切回小克。地址参数只覆盖当前页面。

## 接入本地对局

首次使用时复制示例，按当前存档编辑 `live/live_round.json`。文件只保存在本机，服务每次读取状态都会重新加载它。

```powershell
Copy-Item live\live_round.example.json live\live_round.json
```

| 字段 | 填写方式 |
| --- | --- |
| `cluster`、`session` | 当前 `Cluster_*` 目录名和 `Master/save/session/` 下的会话目录名。以文档目录中最近更新的地表服务器日志和快照为准。 |
| `world` | 控制器在 `decision_history/decisions.sqlite3` 中记录的 `events.world`。它和游戏会话目录名是两个值。 |
| `start` | 本轮首条事件的 `events.id`。同一个世界回档后也要更新，避免沿用上一轮的物资和建造回执。 |
| `run` | 当天第几次尝试，从 1 开始。 |
| `host` | 可选。省略或填 `"wickerbottom"` 显示「小克·房主」。`"wendy"` 显示「肥鱼·房主」，`"winona"` 显示「阿吉·房主」，`"wathgrithr"` 显示「小妮·房主」。这些值也可用于地址参数 `?host=`。 |
| `phase` | `live` 进行中、`review` 复盘、`retry` 重跑、`pass` 已通过。服务器实际暂停后才显示复盘状态。 |
| `goal` | 可公开展示的目标，最多显示 18 个字符。复盘时可用 `正在改代码… · 补齐生火材料` 或 `验证中… · 采石路线`。重跑时可用 `MOD故障 · 重连` 或 `重新连接 · 读档`。 |
| `patch` | 可选。仅在 `day`、`start`、`run` 都与当前轮次一致时展示。按 `live_board.py` 中的 `fix_labels` 选取条目，最多显示三条。 |

准备好配置后启动正式服务。

```powershell
.\venv\Scripts\python.exe -B live\live_board.py
```

默认只需要一个服务。浏览器每秒从同一地址的 `/state` 读取一次状态。配置不匹配、存档缺失或状态不可用时隐藏叠加层。第四天在四人的背包记录齐全后显示本轮起锅、木炭和锅与火坑的折石进度，其他日子显示配置的目标。状态服务只读，推进轮次仍需由本地复盘流程更新配置。

需要单独重启状态服务时，可另开终端加 `--progress-only` 启动 18964，并把浏览器源改为 `http://127.0.0.1:18963/?progress=1`。该端口不可用时页面回到同源读取。

## 素材和检查

- 小克的游戏、暂停立绘分别为 `assets/host.png` 和 `assets/host-coding.png`。
- 温蒂与阿比盖尔的游戏、暂停立绘分别为 `assets/wendy-host.png` 和 `assets/wendy-coding.png`。
- 阿吉（Winona）的游戏、暂停立绘分别为 `assets/winona-host.png` 和 `assets/winona-coding.png`。
- 小妮（Wigfrid）的游戏、暂停立绘分别为 `assets/wathgrithr-host.png` 和 `assets/wathgrithr-coding.png`。
- 早期鼠标和敲键盘的 SVG 片段保存在 `archive/`，页面不会加载，服务也不提供访问。
- 页面没有浏览器写入接口。请勿把密钥、私聊、观众输入或本机路径写进公开目标。
- 在仓库根目录运行 `.\venv\Scripts\python.exe -B -m unittest discover -s live -q`，用临时存档和临时数据库检查状态读取。


### 温蒂单人 40 夜

沿用相同的浏览器源。配置文件 live_round.json 需绑定新局的 cluster、session、world 和 start，另设 host 为 wendy、solo 为 true、phase 为 ready、daily_plan 为 true、run 为 1。出发前显示等待入场，收到本局第一份温蒂状态后才显示实际数据。任务文案只供观众参考，不向角色派单。关闭 daily_plan 后可用 goal 指定当天目标。

仅在此局的本地 jev_local_review_settings.lua 中填入实际地表 session 和 days=40。没配置天数时仍按 20 夜处理。房主进入游戏后核实客户端的 FernDailyReview armed。入夜 15 秒自动请求暂停，验收和回档由操作者处理。失败时按清晨快照的 cycles 和 phase 核对目标，回到同一天清晨后增加 run，并把 start 设为这次尝试的首条事件编号，避免累计上一轮数据。
