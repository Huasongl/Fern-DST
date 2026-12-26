# Fern-DST: Team Capabilities

在《饥荒联机版》里，你可以让温蒂独自求生，旁观四名 AI 分工建家，也可以自己当房主，带着伙伴一起玩。项目基于 [Fern-DST](https://github.com/wjc1207/Fern-DST)，由游戏模组执行采集、制作和战斗，本机控制器负责规划、分工和补给。

[安装与更新](DEPLOY.md) · [更新日志](CHANGELOG.md) · [架构与开发导航](docs/architecture.md) · [协作规范](AGENTS.md) · [直播弹幕预览](docs/broadcast.md)

## 先选玩法

在服务器模组 **Fern-DST: Team Capabilities** 的设置里，把「进世界后」设为「召唤并自主生存」，再按下表选择「自动召唤」。

| 想怎么玩 | 「自动召唤」选项 | 房主选角 | 进场后 |
| --- | --- | --- | --- |
| 旁观肥鱼单独生存 | 单人·房主肥鱼（温蒂） | 温蒂 | AI 接管温蒂，不额外召唤伙伴 |
| 旁观四人合作 | 四人·房主小克（威尔逊） | 威尔逊 | AI 接管威尔逊，另召唤肥鱼、阿吉、米妮 |
| 自己玩，带四名伙伴 | 四人（另召唤四个伙伴） | 自选 | 你控制房主，加上四名 AI，共五个角色 |
| 自己玩，带一两名伙伴 | 仅肥鱼 / 肥鱼和小克 | 自选 | 你控制房主，另召唤所选伙伴 |

**默认设置会额外召唤四名伙伴。** 想只看 AI 自己玩，请选前两行对应的房主模式。房主角色不匹配时，模组会提示并跳过托管和自动召唤。

四人局建议先用默认目标「建家种田过冬」。单人房主肥鱼会使用独立生存目标，依次准备工具、建科学机器、烧炭、起锅做饭和储粮，覆盖菜单里的通用目标。

## 第一次运行

1. **准备环境。** 房主电脑需要 Windows 10/11、Steam 版《饥荒联机版》、Git 和带 `py` 启动器的 64 位 Python 3.12。准备已登录的 Codex CLI，或 DeepSeek、千问、其他 OpenAI 兼容接口的密钥。自主规划会消耗所选服务的额度。
2. **退出游戏并安装。** 当前安装脚本要求仓库位于 `%LOCALAPPDATA%\DST-Xiaobai`。首次安装可在 PowerShell 运行下方命令。已有仓库请按[更新步骤](DEPLOY.md#更新)操作。

   ```powershell
   git clone --branch master https://github.com/Huasongl/Fern-DST.git "$env:LOCALAPPDATA\DST-Xiaobai"
   Set-Location "$env:LOCALAPPDATA\DST-Xiaobai"
   .\Setup.cmd
   ```

3. **配置模型。** 按安装提示选择服务。安装器会复制服务器模组、完成本机配对并注册登录启动助手。首次安装默认使用文字，语音可选。以后切换模型可在仓库目录运行 `.\Setup.cmd -Brain`。
4. **从 Steam 正常开局。** 在「创建游戏 → 模组 → 服务器模组」启用 **Fern-DST: Team Capabilities**，按上表设置并选角。房主进场后，模组会唤起本机控制器。其他加入者也需要同版模组。

### 进场后怎么确认

按 **Y** 打开聊天框，输入 `/buddy list` 查看伙伴。自动召唤成功后无需重复召唤。

| 操作 | 游戏内指令 |
| --- | --- |
| 停止自主行动，切回指令模式 | `/buddy auto off` |
| 开启自主行动并指定目标 | `/buddy auto 采集备料，建家做饭，储粮过冬` |
| 轮流跟看伙伴 / 恢复原视角 | `/buddy cam auto` / `/buddy cam off` |

旁观四人局时，在游戏画面按 **F8** 跟看下一位，**Shift + F8** 开关轮播，**Ctrl + F8** 回到原视角。

如果房主没有被接管，先检查「进世界后」、队伍选项和角色是否匹配。若提示后台未连接，检查[本机配对和安装路径](DEPLOY.md)，可用 [Play.cmd](Play.cmd) 手动启动控制器查看提示。更新游戏脚本后需重新加载模组和控制器，通常可以继续原存档。

## 这版能观察到什么

- **单人建家。** 肥鱼会尝试连续砍树、挖矿，回营后保留工具与应急材料，把余料分箱存放。已有科学机器或石火坑时，她会参考这些建筑的位置安排后续建设。
- **食物和移栽。** 肥鱼会尝试在火边烤熟生肉，备石砖和木炭造锅。单人营地支持成批带回浆果丛、草丛和树苗，并为需要的植株补肥。实际收成和长期供餐仍需实局验证。
- **四人协作。** 肥鱼偏向觅食，小克管理营地，阿吉采集和移栽，米妮负责护卫。四人都在自主生存、使用相同的持久 Codex 配置且开启共享规划和团队策略时，后台才会统一分工。等待模型回复时，本地可以继续执行有效任务。
- **聊天与直播。** 角色会根据经历偶尔说话，控制器会过滤待命通知和内部报错。[直播模块](docs/broadcast.md)独立运行，支持本地模拟弹幕和回复预览。弹幕不能派发游戏任务，真实直播间收发尚未验证。

## 开发导航

| 想排查什么 | 从这里开始 |
| --- | --- |
| 开局人数、房主托管 | [模组选项](Fern-DST/mods/team_capabilities/modinfo.lua) · [进场逻辑](Fern-DST/mods/team_capabilities/scripts/jev_buddy_start.lua) |
| 模型选择与团队规划 | [配置示例](team_config.example.json) · [会话装配](team_capabilities/runtime/controller.py) · [团队情报](team_capabilities/perception/buddy_strategy.py) · [后台分工](team_capabilities/planning/buddy_campaign.py) |
| 采矿、建锅和移栽 | [矿区作业](team_capabilities/expedition/buddy_quarry.py) · [营地调度](team_capabilities/camp/buddy_camp_dispatch.py) · [单人烹饪](team_capabilities/camp/solo_kitchen.py) · [单人移栽](team_capabilities/camp/solo_nursery.py) |
| 任务、聊天和游戏动作 | [任务交接](team_capabilities/execution/fern_client.py) · [台词过滤](team_capabilities/observability/dialogue.py) · [上游执行器](Fern-DST/python/executor/) · [服务器模组](Fern-DST/mods/team_capabilities/) |
| 验证改动 | [架构检查](tests/test_architecture.py) · [分工测试](tests/test_campaign.py) · [场景回放](tests/regression/) |

开发主线为 `master`。扩展代码按职责放在 [team_capabilities/](team_capabilities/)，[Fern-DST/](Fern-DST/) 保留上游结构，[autostart/](autostart/) 负责本机安装和唤醒。根目录的 Python 文件保留为兼容入口。提交前请阅读[协作规范](AGENTS.md)，本机配置、密钥、配对文件、存档和运行记录请留在本机。

## 许可

Fern-DST © 2026 wjc1207，GPL-3.0（见 [Fern-DST/LICENSE](Fern-DST/LICENSE)）。本项目是它的衍生作品，同样以 **GPL-3.0** 发布。游戏本体和第三方模型服务不随仓库提供。
