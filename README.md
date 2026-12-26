# Fern-DST: Team Capabilities

四名 AI 伙伴在《饥荒联机版》里分工探索、建家和过冬。项目沿用 [Fern-DST](https://github.com/wjc1207/Fern-DST) 的游戏模组、规划循环、任务板和动作执行器。Team Capabilities 提供团队情报、分工、供给策略和语音。

**查看版本变化**请看 [更新日志](CHANGELOG.md)。**第一次使用**看 [部署说明](DEPLOY.md)。**准备改代码**先看 [架构与开发导航](docs/architecture.md) 与 [提交与协作规范](AGENTS.md)。本地开发主线为 `master`。

| 想做什么 | 从这里开始 |
| --- | --- |
| 进入游戏、切换模型 | [安装入口](Setup.cmd) · [模型配置](team_capabilities/runtime/configure_brain.py) · [四人配置示例](team_config.example.json) |
| 理解一轮决策 | [会话装配](team_capabilities/runtime/controller.py) → [团队情报](team_capabilities/perception/buddy_strategy.py) → [后台分工](team_capabilities/planning/buddy_campaign.py) → [任务交接](team_capabilities/execution/fern_client.py) |
| 查为什么提前回家 | [采矿](team_capabilities/expedition/buddy_quarry.py) · [狩猎](team_capabilities/combat/buddy_hunts.py) · [物资交接](team_capabilities/camp/buddy_supply.py) |
| 修改游戏动作或协议 | [上游 Python](Fern-DST/python/) · [服务器模组](Fern-DST/mods/team_capabilities/) |
| 复查改动 | [架构检查](tests/test_architecture.py) · [分工测试](tests/test_campaign.py) · [场景回放](tests/regression/) |

### 根目录约定

- `team_capabilities/` 存放控制器的分层扩展。业务代码和新模块放在对应子包。
- `Fern-DST/` 保留上游目录和提交历史。这里的改动应能独立解释和验证。
- `autostart/` 负责本机唤醒与安装。`tests/` 存离线验收，`docs/` 存架构说明。
- 根目录五个 Python 文件保留原来快捷方式和安装脚本的调用路径。它们只转到包内入口。
- 本机密钥、配对文件、会话记录、模型和虚拟环境在版本控制之外。旧安装路径继续有效。

## 许可
Fern-DST © 2026 wjc1207，GPL-3.0（见 [Fern-DST/LICENSE](Fern-DST/LICENSE)）。本项目是它的衍生作品，同样以 **GPL-3.0** 发布。游戏本体和第三方模型服务不随仓库提供。
