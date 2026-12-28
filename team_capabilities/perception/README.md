# 现场感知与团队记忆

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

合并背包、地图、危险、设施和材料预留。给决策层提供能核实的事实。

**从这里读**　[buddy_household.py](buddy_household.py) · [buddy_explore_memory.py](buddy_explore_memory.py) · [buddy_goal_memory.py](buddy_goal_memory.py) · [buddy_threat.py](buddy_threat.py)

## 新增一类资源标记

区分现场确认、过去见过、已明确消失和看不到。记录世界、位置和观测来源，换图后隔离历史。

地图见过金子只是一条线索。可挖矿石要由现场确认，背包增量才能证明拿到金块。

## 如何验证

覆盖队友报告冲突、缺席、回档、过期记录和明确损毁。检查同一物资是否被重复相加。

[相关回放或集成检查](../../tests/regression/test_dynamic_resources.py) · [全套验证方式](../README.md#如何验证)
