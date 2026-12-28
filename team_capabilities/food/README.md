# 农田与料理

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

处理种植、种子、照料、食谱和进食收益。区分食材、已经做好的菜和吃进角色肚里的食物。

**从这里读**　[buddy_agriculture.py](buddy_agriculture.py) · [buddy_fields.py](buddy_fields.py) · [buddy_kitchen.py](buddy_kitchen.py) · [meal_value.py](meal_value.py) · [seed_breeding.py](seed_breeding.py)

## 增加新料理

核实原料、食物标签、可用设备、角色饮食和预期收益。回执检查选择正确指标，例如回理智食物看理智变化。

建锅归营地，使用锅归料理。预留别人正在做菜的锅和材料，避免同时消耗同一份肉。

## 如何验证

覆盖生熟差异、角色忌口、缺少填充物、锅被占用、物品进包但尚未吃下。

[相关回放或集成检查](../../tests/regression/test_meal_value.py) · [全套验证方式](../README.md#如何验证)
