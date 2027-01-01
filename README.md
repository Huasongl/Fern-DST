# Fern-DST: Team Capabilities

当前开发版为 **0.15.0**，尚未正式发布。四人开局、备炭与分区移栽的改动见[更新日志](CHANGELOG.md)。

在《饥荒联机版》里，你可以让温蒂独自求生，旁观两名或四名 AI 分工建家，也可以自己当房主，带着伙伴一起玩。项目基于 [Fern-DST](https://github.com/wjc1207/Fern-DST)，由游戏模组执行采集、制作和战斗，本机控制器负责规划、分工和补给。

[安装与更新](DEPLOY.md) · [更新日志](CHANGELOG.md) · [架构与开发导航](docs/architecture.md) · [协作规范](AGENTS.md) · [直播弹幕预览](docs/broadcast.md)

## 把仓库链接发给 Agent 安装

把 [https://github.com/Huasongl/Fern-DST](https://github.com/Huasongl/Fern-DST) 发给能操作房主电脑的 Agent。已说好要安装时，只发链接即可。新对话可以加一句「帮我安装并检查能不能用」。能读网页但不能运行本机命令的 Agent 无法代装。

**给 Agent**　用户要求安装时，按 [Windows 自动安装步骤](DEPLOY.md#agent-install) 操作。优先复用现有仓库，首次安装可自选可写目录。在仓库根目录运行 `py -3.12 -X utf8 -B -m autostart.agent_install`。这个入口会找 Steam、装依赖、复制 MOD 和 `play-dst` 攻略、配对、注册本机登录启动助手并自检。它不需要在终端选择模型。已有配置保持不变。

首次需要 Windows、Git、64 位 Python 3.12、Steam 版《饥荒联机版》和已登录的规划 CLI。请先退出游戏。安装成功后在 **创建游戏 → 模组 → 服务器模组** 启用 **Fern-DST: Team Capabilities**。进世界才开始规划并消耗模型额度。游戏内的技能树加点默认手动，按需在本次角色会话输入 `/buddy skill auto on` 开启。

## 先选玩法

在服务器模组 **Fern-DST: Team Capabilities** 的设置里，把「进世界后」设为「召唤并自主生存」，再按下表选择「自动召唤」。

| 想怎么玩 | 「自动召唤」选项 | 房主选角 | 进场后 |
| --- | --- | --- | --- |
| 旁观四人合作（新房间默认） | 四人·房主小克（薇克巴顿） | 薇克巴顿 | 小克接管房主，另召唤肥鱼（温蒂）、阿吉（薇诺娜）、小妮（薇格弗德） |
| 三人合作 | 三人·房主小克＋温蒂＋女武神 | 薇克巴顿 | 小克接管房主，召唤肥鱼（温蒂）和小妮（薇格弗德）。镜头跟随小克 |
| 双人合作 | 双人·温蒂＋薇克巴顿（任选房主） | 温蒂或薇克巴顿 | 托管所选房主，自动召唤另一位。镜头跟随房主，玩法按实际角色加载 |
| 双人合作 | 双人·温蒂＋威尔逊 | 温蒂 | 房主肥鱼，伙伴小克使用威尔逊 |
| 旁观肥鱼单独生存 | 单人·房主肥鱼（温蒂） | 温蒂 | AI 接管温蒂，不额外召唤伙伴 |
| 自己玩，带四名伙伴 | 四人（另召唤四个伙伴） | 自选 | 你控制房主，加上四名 AI，共五个角色 |
| 自己玩，带一两名伙伴 | 仅肥鱼 / 手动房主·另召唤肥鱼和小克 | 自选 | 你控制房主，另召唤所选伙伴 |

**四人托管仅支持薇克巴顿房主。** 旧房间若使用已移除的四人选项，请先在服务器模组设置中重新选择。温蒂和薇克巴顿的双人组合可互换房主。房主角色不匹配时，模组会提示并跳过托管和自动召唤。

**四人局和温蒂房主双人局都共用一个家。** 每个角色有独立的规划会话和任务板，队友共享已探索地图、营地和物资信息。背包里的物品仍需当面交接或通过箱子转移。双人局由肥鱼优先采集和狩猎，小克优先建家、种田与料理。

新建筑、移栽和开田依据周围实物选择位置，避开重生门和已有耕地，尽量留下通道。旧营地不会自动拆除重排。

四人局建议先用默认目标「建家种田过冬」。单人房主肥鱼会使用独立生存目标，依次准备工具、建科学机器、烧炭、起锅做饭和储粮，覆盖菜单里的通用目标。

## 第一次运行

1. **准备环境。** 房主电脑需要 Windows 10/11、Steam 版《饥荒联机版》、Git 和带 `py` 启动器的 64 位 Python 3.12。准备已登录的 Codex CLI，或 DeepSeek、千问、其他 OpenAI 兼容接口的密钥。自主规划会消耗所选服务的额度。
2. **退出游戏并安装。** 下方示例的 `$repo` 可换成其他可写目录。首次安装可在 PowerShell 运行下方命令。已有仓库请按[更新步骤](DEPLOY.md#更新)操作。

   ```powershell
   $repo = Join-Path $env:LOCALAPPDATA 'Fern-DST-Team'
   git clone --branch master https://github.com/Huasongl/Fern-DST.git $repo
   Set-Location -LiteralPath $repo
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

托管四人局默认每三分钟轮换已加载的附近伙伴视角，可在模组中改为每分钟、每五分钟或手动。游戏画面按 **F8** 跟看下一位，**Shift + F8** 开关轮播，**Ctrl + F8** 回到原视角。

如果房主没有被接管，先检查「进世界后」、队伍选项和角色是否匹配。若提示后台未连接，检查[本机配对和安装路径](DEPLOY.md)，可用 [Play.cmd](Play.cmd) 手动启动控制器查看提示。更新游戏脚本后需重新加载模组和控制器，通常可以继续原存档。

## 这版能观察到什么

- **单人建家。** 肥鱼会尝试连续砍树、挖矿，回营后保留工具与应急材料，把余料分箱存放。已有科学机器或石火坑时，她会参考这些建筑的位置安排后续建设。
- **食物和移栽。** 肥鱼会尝试在火边烤熟生肉，备石砖和木炭造锅。单人营地支持成批移栽和补肥。四人局里，伙伴有铲子时可以顺路挖成熟的野生树苗、草丛和浆果丛，回营后按同类 2×2 小块补种。布局会给雪球机预留位置，树木另选区域。实际收成和长期供餐仍需实局验证。
- **四人协作。** 肥鱼偏向觅食，小克管理营地，阿吉采集和移栽，小妮优先采矿备装、狩猎供肉，吃上肉料理且状态合适再护卫。等待模型回复时，队员可以继续执行已有任务。
- **种田与留种。** 在默认四人局，薇克巴顿小克有口粮、种子、耕地机和合适地块时，春秋可提前开第一块田。缺种时先试种普通种子，也可用鸟笼换种。种子充足时争取同一块田种四株番茄、四株土豆，留一格空位，按需浇水、补肥。园艺书只用于试种田，作用范围内有已知品种时不读。
- **钓鱼。** 伙伴会参考池塘余鱼和下一次补鱼时间安排回访，到场后再确认能否下竿。
- **聊天与直播。** 角色会根据经历偶尔说话，控制器会过滤待命通知和内部报错。启用千问实时语音后，控制器按服务返回的用量估算费用，单列缺少用量的请求。[直播模块](docs/broadcast.md)独立运行，支持本地模拟弹幕和回复预览。弹幕不能派发游戏任务，真实直播间收发尚未验证。

## 开发导航

| 想排查什么 | 从这里开始 |
| --- | --- |
| 开局人数、房主托管 | [模组选项](Fern-DST/mods/team_capabilities/modinfo.lua) · [进场逻辑](Fern-DST/mods/team_capabilities/scripts/jev_buddy_start.lua) |
| 模型选择与团队规划 | [配置示例](team_config.example.json) · [名册与会话](team_capabilities/runtime/buddy_config.py) · [模型路由](team_capabilities/planning/model_backend.py) · [团队情报](team_capabilities/perception/buddy_strategy.py) |
| 采矿、建锅和移栽 | [矿区作业](team_capabilities/expedition/buddy_quarry.py) · [营地调度](team_capabilities/camp/buddy_camp_dispatch.py) · [单人烹饪](team_capabilities/camp/solo_kitchen.py) · [单人移栽](team_capabilities/camp/solo_nursery.py) |
| 种田、留种与钓鱼 | [开田](team_capabilities/food/buddy_agriculture.py) · [作物搭配与水肥](team_capabilities/food/buddy_fields.py) · [试种与鸟笼](team_capabilities/food/seed_breeding.py) · [池塘](team_capabilities/expedition/buddy_ponds.py) |
| 任务、聊天和游戏动作 | [任务交接](team_capabilities/execution/fern_client.py) · [台词过滤](team_capabilities/observability/dialogue.py) · [上游执行器](Fern-DST/python/executor/) · [服务器模组](Fern-DST/mods/team_capabilities/) |
| 验证改动 | [架构检查](tests/test_architecture.py) · [分工测试](tests/test_campaign.py) · [场景回放](tests/regression/) |

开发主线为 `master`。扩展代码按职责放在 [team_capabilities/](team_capabilities/)，[Fern-DST/](Fern-DST/) 保留上游结构，[autostart/](autostart/) 负责本机安装和唤醒。控制器入口是 [main.py](main.py)，由 [Play.cmd](Play.cmd) 或本机助手启动。提交前请阅读[协作规范](AGENTS.md)，本机配置、密钥、配对文件、存档和运行记录请留在本机。

## 许可

Fern-DST © 2026 wjc1207，GPL-3.0（见 [Fern-DST/LICENSE](Fern-DST/LICENSE)）。本项目是它的衍生作品，同样以 **GPL-3.0** 发布。游戏本体和第三方模型服务不随仓库提供。
