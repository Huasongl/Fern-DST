# 角色玩法如何进入 AI 决策

[单人十夜玩法技能](../.agents/skills/play-dst/SKILL.md) · [隔离实测、复盘和重试](../team_capabilities/lab/README.md)

[总架构](architecture.md) · [任务流转](task-queues.md) · [四人共同指南](../team_capabilities/planning/squad_guide.md) · [资料定义](../team_capabilities/planning/character_play.py)

## 信息依据

Klei 的更新说明用来确认机制，联机版社区资料补充打法。本机的联机版脚本用于核对基础属性、配方和触发条件。实际派单以当前人物、现场配方、可用动作、库存和回执为准。角色资料只随项目发布，运行时无需访问网页。

| 角色 | 对建家有用的取舍 | 资料 |
| --- | --- | --- |
| 女武神 | 主要靠肉补饱。有效战斗可恢复生命和理智，战斗本身不提供晚餐。综合比较猎物、战矛材料、队友库存及烹饪条件。战歌需要对应资源和动作。 | [Klei 战歌说明](https://forums.kleientertainment.com/game-updates/dst_ps4/190-r1267/) · [联机版资料](https://dontstarve.wiki.gg/wiki/Wigfrid/Don%27t_Starve_Together) |
| 温蒂 | 自身伤害较低，姐姐能攻击成群目标。现场要区分花在包里、姐姐已召唤、能够参战和当前目标。姐姐不在场时要重新估算收益。 | [Klei 角色更新](https://store.steampowered.com/news/posts/?appids=322330&enddate=1584736660&feed=steam_community_announcements) · [联机版资料](https://dontstarve.wiki.gg/wiki/Wendy/Don%27t_Starve_Together) |
| 薇克巴顿 | 个人科学加成可能让锅、铲子和耕地机提前可做，先查本人配方。其他人仍需要科技支持。无法睡眠，书籍消耗理智，考虑食物新鲜度与恢复来源。 | [Klei 书籍和睡眠改动](https://store.steampowered.com/news/posts/?appids=322330&enddate=1665703629&feed=steam_community_announcements) · [联机版资料](https://dontstarve.wiki.gg/wiki/Wickerbottom/Don%27t_Starve_Together) |
| 薇诺娜 | 快速制作会受饥饿影响。同地连续加工可减少额外开销。比较胶带与其他物品的用料，评估电力设施时考虑供电。 | [Klei 制作和工程改动](https://store.steampowered.com/news/posts/?appids=219740%2C322330&enddate=1553287596&feed=steam_community_announcements) · [联机版资料](https://dontstarve.wiki.gg/wiki/Winona/Don%27t_Starve_Together) |

## 扩展到其他角色

1. 在联机版游戏数据包中对照 `scripts/prefabs/<prefab>.lua`、`tuning.lua`、`recipes.lua` 和有关组件。把基础特性、解锁条件、常见玩法分开写。数字以本局观测为准。
2. 在 `PROFILES` 增加一条人物资料，给出建家机会和取舍。没有专用资料的人物退回通用判断，不能沿用原人物能力。补充现场信息时区分未知和确认没有。
3. 真正需要新增操作时，先检查游戏端能力、目标合法性、失败回执和结果核验。能描述战歌、读书或工程设施，不代表当前伙伴能自动执行所有操作。
4. 用[角色换位和连续会话](../tests/regression/test_character_play.py)检查首次与续轮输入。再用[决策归属回放](../tests/regression/test_buddy_autonomy.py)检查等待、救急和任务完成后的重新选择。

## 三条独立生存线的实况参考

抽查 B 站视频画面和画面内字幕，未使用音轨。以下片段提供玩法思路，角色能否执行仍以当局观测、配方和动作接口为准。

|角色与片段|画面证据|单人线如何验证|
|---|---|---|
|[女武神开局攻略](https://www.bilibili.com/video/BV1YKeteGEwz/?t=305)|约 2:37 在蜘蛛巢附近作战，5:05 起在鸟巢旁走位、交战和拾取。|对照出生装备和剩余肉量，观察能否趁有补给确认下一处肉源，记录实际掉落及入包。|
|[薇克巴顿进阶攻略](https://www.bilibili.com/video/BV1KP411T7Hh/?t=195)|约 3:15 起整地、集中播种，涉及书本配合。|先查配方和动作。移栽、施肥、可采与收成分别核验，进阶书本组合不作为首十日门槛。|
|[温蒂开局攻略](https://www.bilibili.com/video/BV1SfLmzGEyW/?t=431)|约 7:11 可见指挥菜单与高脚鸟，7:38 起骑牛在蜘蛛巢旁配合阿比盖尔。|分开记录召唤、实际命中和拾取；不能把骑乘或已解锁的操作当成初始条件。|

## 本轮验证范围

四人独立规划接入了上述资料。控制器仍有本地动作、权限和部分旧的专用辅助流程。新增角色还需要单独检查这些流程，尤其是储物、耕作和战斗。离线检查能证明信息传到了规划输入、指定场景不会抢单。角色最终选了什么、能否提高按时建锅与稳定供餐的比例，需要另行对照。
