# 从游戏观测到下一步动作

[四人任务队列与建锅示例](task-queues.md) · [十二个目录的职责与扩展入口](../team_capabilities/README.md)

[项目首页](../README.md) · [安装与更新](../DEPLOY.md) · [扩展源码](../team_capabilities/) · [上游源码](../Fern-DST/)

## 先判断改动属于哪里

| 层次 | 负责什么 | 新增内容举例 |
| --- | --- | --- |
| 通用动作与观察 | 游戏报告能做什么，执行并返回实际结果 | 钓鱼要知道渔具、可用水域、是否成功入包。驯牛、航行需要分别实现和验收 |
| [角色资料](character-play.md) | 按实际人物描述优势、代价、条件能力与建家机会 | 温蒂看姐姐是否参战，薇克巴顿核实个人科技 |
| AI 规划 | 结合建设缺口与伙伴状态决定目标和下一段任务 | 已有锅料时选合适的人施工，也可优先解决晚餐 |
| [队列与紧急处理](task-queues.md) | 执行已接受的任务，记住结果和中断点。必要时先救急 | 缺光先照明，补光后重新选择。普通任务不能抢占正在等待的规划结果 |

接手前的 Fern 已有模型编排任务、任务依赖、基础点火与施肥。扩展应优先补足角色资料、缺失的观测、动作和回执。凡是根据固定座位、日期或方位替模型决定下一步的改动，都应检查能否改成现场信息。

如果一个功能对只有一名伙伴、没有中文语音、没有 Codex 的用户也有用，先查 Fern-DST 现有接口。涉及游戏合法性、动作回执、任务板校验和通信协议的修复，放在上游子树对应位置，单独提交。四人分工、模型选择、中文台词和设备设置留在扩展包。

例如，小妮什么时候值得做火腿棒，由扩展里的装备策略判断。物品能否制作、能否装备和战斗时是否应保留火把，以游戏端实际检查为准。另一种例子是采矿。队伍想积累多少金子由策略给出，现场还能不能挖由采矿模块判断，矿石是否入包以执行器的观测为准。

## 一次会话经过哪些代码

1. `Play.cmd` 和 [登录助手](../autostart/buddy_wake.py) 都启动 [main.py](../main.py)。[控制器](../team_capabilities/runtime/controller.py) 组装当前会话的模型、任务客户端和可选语音，通过 [Fern 入口](../Fern-DST/python/mcp_agent/companion_agent.py) 的可选参数传入。原版单独运行时沿用原来的默认类。旧嵌入方使用的安装函数保留，正常启动不再全局替换 Fern 的类。
2. [原规划循环](../Fern-DST/python/mcp_agent/planning_client.py) 获取状态。[客户端扩展](../team_capabilities/execution/fern_client.py) 先核实伙伴归属，排除外部接管和手动任务，再协调本地动作与规划请求。
3. [团队情报](../team_capabilities/perception/buddy_strategy.py) 把已见地点、携带物、工具、建筑与风险汇总为本局状态。资源点按区域合并。人均口粮根据本人能吃到的随身食物估计，不能保证在变质、战斗或气温变化后仍精确。每日净变化只覆盖随身库存，物资入箱不等于消耗。
4. [名册识别](../team_capabilities/runtime/buddy_config.py) 的 `for_roster()` 按实际队员选择模式。[模型路由](../team_capabilities/planning/model_backend.py) 为四人局和温蒂房主双人局的每位伙伴分别维护规划会话。两种模式均关闭 `shared_codex_planner` 和 `team_strategy`。等待模型时可继续有效任务，玩家指令和危险处理仍有优先权。
5. [现场派工](../team_capabilities/execution/team_orders.py) 结合实时可见目标、工具、距离与风险提出候选。[本地仲裁](../team_capabilities/execution/buddy_forage.py) 核对占用、已有工作、装备、食物和营地约束。实际提交经过 [任务板校验](../Fern-DST/python/executor/board_contract.py)，由 [原动作系统](../Fern-DST/python/executor/companion_tasks.py) 执行。
6. 任务完成和物资到手要看回执与后续观测。游戏确认台词后才交给 [语音输出](../team_capabilities/voice/fish_game_voice.py)。语音失败不应取消采集或产生新的物资记录。

## 开发导航

| 子包 | 主要职责 | 典型入口 |
| --- | --- | --- |
| [runtime](../team_capabilities/runtime/) | 进程入口、队伍配置、角色接管 | `controller.py` · `buddy_config.py` · `buddy_roles.py` |
| [perception](../team_capabilities/perception/) | 当前世界的事实、团队账本、记忆 | `buddy_strategy.py` · `buddy_household.py` · `safety.py` |
| [planning](../team_capabilities/planning/) | 模型适配、独立会话、建议、提示预算 | `model_backend.py` · `buddy_advisor_bridge.py` |
| [execution](../team_capabilities/execution/) | 计划交接、任务归属、动作提议和回执 | `fern_client.py` · `team_orders.py` · `buddy_forage.py` |
| [expedition](../team_capabilities/expedition/) | 采集、矿区、钓鱼、取水与遗物 | `buddy_gather.py` · `buddy_quarry.py` · `buddy_ponds.py` |
| [camp](../team_capabilities/camp/) | 建设顺序、库存、预留和交接 | `buddy_camp_projects.py` · `buddy_supply.py` · `buddy_warehouse.py` |
| [food](../team_capabilities/food/) | 种植、烹饪、食谱与食物储备 | `buddy_agriculture.py` · `buddy_fields.py` · `seed_breeding.py` · `buddy_kitchen.py` |
| [combat](../team_capabilities/combat/) | 狩猎、装备、护卫与猎犬防御 | `buddy_hunts.py` · `guard_equipment.py` |
| [survival](../team_capabilities/survival/) | 三维、夜间安全、季节、生存应急 | `buddy_evening.py` · `buddy_winter.py` |
| [voice](../team_capabilities/voice/) | 语音输入输出、文字交流和试听 | `buddy_talk.py` · `fish_game_voice.py` · `speech_cost.py` · `team_room.py` |
| [broadcast](../team_capabilities/broadcast/) | 直播展示摘要、互动边界与过期处理 | `state.py` · `presenter.py` · `server.py` |
| [observability](../team_capabilities/observability/) | 运行指标、决策历史、狩猎报告 | `model_metrics.py` · `decision_history.py` · `hunt_report.py` |

[路径定义](../team_capabilities/paths.py) 提供安装目录和上游目录。业务模块使用完整包路径导入。工具可以从项目根目录使用 `python -m team_capabilities.observability.model_metrics` 这类方式运行。

## 如何调整行为

- **持续作业**。20 金、40 木是首趟全队参考。挖够造科学机器的一金不自动结束采矿。站在近处、能带货的队友可通过原生交付接一金。交付前检查预留和距离。缺光、背包空间、饥饿、危险与返程时间继续约束作业。
- **后续建设**。科学机器更新科技状态，锅、木炭、食材和帐篷仍有各自的需求。已知建筑、在途任务和人物背包应分别判断。不要把“做得起”记为“已建成”。
- **分工**。肥鱼倾向蛛丝、蛙腿和钓鱼，小克负责营地，阿吉倾向矿木，小妮优先武器和防具。职业、装备和原生动作限制仍有效。部分烹饪、点火和战斗权限保留原有的角色限制。
- **共同营地**。四人局和温蒂房主双人局各自规划，共享已探索地图、物资账本和营地。查物资不足先看 `buddy_household.py` 中的可用量和预留，再核对实际交接或存取回执。锅的占用和建造协调见 `buddy_camp_dispatch.py`。
- **春秋开田**。默认四人局的薇克巴顿可在石火坑和锅建成前开第一块田。`buddy_agriculture.py` 检查安全、口粮、种子、耕地机和地块。`buddy_fields.py` 按单块田的作物和养分安排浇水、施肥和照料。条件合适时同块种四株番茄、四株土豆，留一空位。
- **试种与留种**。`seed_breeding.py` 处理农具、捕鸟、入笼和喂作物换种。园艺书只用于普通种子的试种田，读书前还要检查理智、水分和照料状态。游戏端会再次检查作用范围内是否有已知品种，避免影响其他地块的巨大作物。
- **池塘回访**。[游戏观测](../Fern-DST/mods/team_capabilities/scripts/jev_companion_perception.lua) 上报余鱼和可见的补鱼倒计时。[世界地图](../Fern-DST/python/executor/world_graph.py) 按坐标记录 `fish_due`。没有计时器时，30 秒是回访间隔，届时仍需确认鱼量。
- **可选语音**。千问实时语音的 `speech_cost.py` 按世界重置计量，分角色记录用量估算并按小时汇总。缺少完整用量的请求单列，估算金额以服务商账单为准。

## 离线验证

在仓库根目录的 PowerShell 中运行以下命令。测试使用合成观测，不启动 Steam，也不会请求付费模型。

```powershell
$python = ".\venv\Scripts\python.exe"
& $python -B main.py --check
& $python -B -m unittest discover -s tests
$env:PYTHONPATH = "$PWD;$PWD\Fern-DST\python;$PWD\Fern-DST\python\tests"
& $python -B -m unittest discover -s Fern-DST/python/tests -p "test_companion*.py"
```

可选的 Lua 5.1 回放使用 `lupa`。缺少它时，测试会标出跳过的场景。主仓库不依赖旧开发目录。旧项目的全量兼容回放仍需旧版测试夹具，不计入干净检出的测试数。

新增一项能力时，先确认上游是否已有动作，再添加生存期间的提议条件、停止条件、失败后的处理和一项反例。对比多张随机地图时，记录第五天的科技、实际起锅、成餐、死亡、离矿时载量和每游戏日模型用量。离线测试只能证明给定条件下的行为。

## 营地布局与房主托管

服务器模组的 `scripts/jev_buddy_start.lua` 负责房主绑定和补齐队员。新房间默认 `host_wicker_squad`，由小克接管薇克巴顿房主，另召唤肥鱼（温蒂）、阿吉（薇诺娜）、小妮（薇格弗德）。四人托管只有这一项，过期预设不自动接管。`host_duo` 是温蒂房主和威尔逊小克，`host_duo_wicker` 配对温蒂和薇克巴顿。这两种预设可独立启用 `duo_review` 进行前 20 夜复盘。`duo` 保留手动房主。托管四人局默认每三分钟轮换附近已加载的伙伴视角，间隔见 [modinfo.lua](../Fern-DST/mods/team_capabilities/modinfo.lua)。

位置判定在 `Fern-DST/mods/team_capabilities/scripts/jev_layout/`。服务器能在落地前检查地皮、火源、实体和原生放置条件，所以控制器只决定建什么、目标区域及资源预算。

- `space.lua` 汇总可见物体，计算避让、通道和间距。
- `buildings.lua` 给候选建筑位置排序，原生动作再检查能否建造。
- `planting/rows.lua` 给浆果丛、草和树苗排布，`planting/plots.lua` 选择农田地块。旧植物不搬迁。
- `tests/regression/duo_layout.lua` 覆盖双人绑定、重连、入口通道、地形和种植对齐。
