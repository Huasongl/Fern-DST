# AI 规划与角色决策

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

组织模型输入，维护角色各自的会话、候选任务与规划建议。

**从这里读**　[model_backend.py](model_backend.py) · [buddy_prompt_budget.py](buddy_prompt_budget.py) · [buddy_crafting_tree.py](buddy_crafting_tree.py)

## 让 AI 理解一项新目标

四人模式的默认 [共同指南](squad_guide.md) 说明如何比较机会。[角色资料](character_play.py) 按游戏上报的角色标识组织，和伙伴昵称、队伍序号分开。每次请求提供本人身份、状态、能吃的食物及其实际效果。切换角色时重发完整指南。自定义指南继续按配置加载。

新增人物先读 [资料依据与扩展步骤](../../docs/character-play.md)。新增角色知识不会自动增加动作权限。补齐观察、动作和结果核验后，再在角色资料里说明用法。

先提供简短事实、当前缺口和可选做法，再说明角色何时可以改计划。检查完整提示和连续对话的简短提示。

输入只作决策依据。对话里说帮忙不能直接创建游戏订单，预测的材料也不能抵扣库存。

## 如何验证

对照有目标、无目标和急需食物三种输入，检查保留当前选择与拒绝的空间，避免每帧重复请求。

[相关回放或集成检查](../../tests/regression/test_buddy_autonomy.py) · [全套验证方式](../README.md#如何验证)
