# 从游戏观测到下一步动作

[项目首页](../README.md) · [安装与更新](../DEPLOY.md) · [扩展源码](../team_capabilities/) · [上游源码](../Fern-DST/)

## 先判断改动属于哪里

如果一个功能对只有一名伙伴、没有中文语音、没有 Codex 的用户也有用，先查 Fern-DST 现有接口。涉及游戏合法性、动作回执、任务板校验和通信协议的修复，放在上游子树对应位置，单独提交。四人分工、模型选择、中文台词和设备设置留在扩展包。

例如，米妮什么时候值得做火腿棒，由扩展里的装备策略判断。物品能否制作、能否装备和战斗时是否应保留火把，以游戏端实际检查为准。另一种例子是采矿。队伍想积累多少金子由策略给出，现场还能不能挖由采矿模块判断，矿石是否入包以执行器的观测为准。

## 一次会话经过哪些代码

1. [控制器入口](../team_capabilities/runtime/controller.py) 组装当前会话的模型、任务客户端和可选语音，通过 [Fern 入口](../Fern-DST/python/mcp_agent/companion_agent.py) 的可选参数传入。原版单独运行时沿用原来的默认类。旧嵌入方使用的安装函数保留，正常启动不再全局替换 Fern 的类。
2. [原规划循环](../Fern-DST/python/mcp_agent/planning_client.py) 获取状态。[客户端扩展](../team_capabilities/execution/fern_client.py) 先核实伙伴归属，排除外部接管和手动任务，再协调本地动作与规划请求。
3. [团队情报](../team_capabilities/perception/buddy_strategy.py) 把已见地点、携带物、工具、建筑与风险汇总为本局状态。资源点按区域合并。人均口粮根据本人能吃到的随身食物估计，不能保证在变质、战斗或气温变化后仍精确。每日净变化只覆盖随身库存，物资入箱不等于消耗。
4. [后台规划](../team_capabilities/planning/buddy_campaign.py) 根据新资源类型、缺粮、风险、阻塞、换日等变化请求四人分工。模型只返回每个槽位的工作类型和可选区域。模型尚未返回时沿用有效任务，错误会退避。意图或角色已经改变的回复不接管对应角色。玩家指令和危险处理仍有优先权。
5. [现场派工](../team_capabilities/execution/team_orders.py) 结合实时可见目标、工具、距离与风险提出候选。[本地仲裁](../team_capabilities/execution/buddy_forage.py) 核对占用、已有工作、装备、食物和营地约束。实际提交经过 [任务板校验](../Fern-DST/python/executor/board_contract.py)，由 [原动作系统](../Fern-DST/python/executor/companion_tasks.py) 执行。
6. 任务完成和物资到手要看回执与后续观测。游戏确认台词后才交给 [语音输出](../team_capabilities/voice/fish_game_voice.py)。语音失败不应取消采集或产生新的物资记录。

## 开发导航

| 子包 | 主要职责 | 典型入口 |
| --- | --- | --- |
| [runtime](../team_capabilities/runtime/) | 进程入口、四人配置、角色接管 | `controller.py` · `buddy_config.py` · `buddy_roles.py` |
| [perception](../team_capabilities/perception/) | 当前世界的事实、团队账本、记忆 | `buddy_strategy.py` · `buddy_household.py` · `safety.py` |
| [planning](../team_capabilities/planning/) | 模型适配、分工、建议、提示预算 | `model_backend.py` · `buddy_campaign.py` · `buddy_advisor_bridge.py` |
| [execution](../team_capabilities/execution/) | 计划交接、任务归属、动作提议和回执 | `fern_client.py` · `team_orders.py` · `buddy_forage.py` |
| [expedition](../team_capabilities/expedition/) | 采集、矿区、钓鱼、取水与遗物 | `buddy_gather.py` · `buddy_quarry.py` · `buddy_ponds.py` |
| [camp](../team_capabilities/camp/) | 建设顺序、库存、预留和交接 | `buddy_camp_projects.py` · `buddy_supply.py` · `buddy_warehouse.py` |
| [food](../team_capabilities/food/) | 种植、烹饪、食谱与食物储备 | `buddy_fields.py` · `buddy_kitchen.py` |
| [combat](../team_capabilities/combat/) | 狩猎、装备、护卫与猎犬防御 | `buddy_hunts.py` · `guard_equipment.py` |
| [survival](../team_capabilities/survival/) | 三维、夜间安全、季节、生存应急 | `buddy_evening.py` · `buddy_winter.py` |
| [voice](../team_capabilities/voice/) | 语音输入输出、文字交流和试听 | `buddy_talk.py` · `fish_game_voice.py` · `team_room.py` |
| [observability](../team_capabilities/observability/) | 运行指标、决策历史、狩猎报告 | `model_metrics.py` · `decision_history.py` · `hunt_report.py` |

[路径定义](../team_capabilities/paths.py) 提供安装目录和上游目录。快捷方式仍可调用原来的五个入口。旧版根目录里的业务模块已移到包内，新的导入写完整包路径。工具可以从项目根目录使用 `python -m team_capabilities.observability.model_metrics` 这类方式运行。

## 如何调整行为

- **持续作业**。20 金、40 木是首趟全队参考。挖够造科学机器的一金不自动结束采矿。站在近处、能带货的队友可通过原生交付接一金。交付前检查预留和距离。缺光、背包空间、饥饿、危险与返程时间继续约束作业。
- **后续建设**。科学机器更新科技状态，锅、木炭、食材和帐篷仍有各自的需求。已知建筑、在途任务和人物背包应分别判断。不要把“做得起”记为“已建成”。
- **分工**。肥鱼倾向蛛丝、蛙腿和钓鱼，小克负责营地，阿吉倾向矿木，米妮优先武器和防具。职业、装备和原生动作限制仍有效。部分烹饪、点火和战斗权限保留原有的角色限制。
- **上下文**。四位伙伴使用相同持久 Codex 配置，且处于自主生存模式时，才启用团队规划。基线之后优先发送变化，情报正文上限为 6200 字符，指令另计。普通拾取不单独触发重排。当前规划会话成功十次后从摘要重建。角色换世界后清掉本局区域。原任务板的兜底调用独立统计。
- **回退**。在本机 `team_config.json` 的最外层设置 `"team_strategy": false`，可单独停用新分工并沿用旧的任务调度。外部模型不再附写全量重复快照。传输和模型日志分别在 32 MiB、8 MiB 左右轮转，各留一份上期文件。旧历史文件不会被批量清除。

## 离线验证

在仓库根目录的 PowerShell 中运行以下命令。测试使用合成观测，不启动 Steam，也不会请求付费模型。

```powershell
$python = ".\venv\Scripts\python.exe"
& $python -B xiaobai.py --check
& $python -B -m unittest discover -s tests
$env:PYTHONPATH = "$PWD;$PWD\Fern-DST\python;$PWD\Fern-DST\python\tests"
& $python -B -m unittest discover -s Fern-DST/python/tests -p "test_companion*.py"
```

可选的 Lua 5.1 回放使用 `lupa`。缺少它时，测试会标出跳过的场景。主仓库不依赖旧开发目录。旧项目的全量兼容回放仍需旧版测试夹具，不计入干净检出的测试数。

新增一项能力时，先确认上游是否已有动作，再添加生存期间的提议条件、停止条件、失败后的处理和一项反例。对比多张随机地图时，记录第五天的科技、实际起锅、成餐、死亡、离矿时载量和每游戏日模型用量。离线测试只能证明给定条件下的行为。
