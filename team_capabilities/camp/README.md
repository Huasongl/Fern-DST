# 营地规划、建造与物资

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

维护营地位置、建设目标、材料缺口、仓储和交接。把可做的下一步交给个人行动队列。

**从这里读**　[goal_queue.py](goal_queue.py) · [buddy_camp_dispatch.py](buddy_camp_dispatch.py) · [buddy_camp_projects.py](buddy_camp_projects.py) · [buddy_production_shift.py](buddy_production_shift.py) · [buddy_foundation.py](buddy_foundation.py) · [buddy_warehouse.py](buddy_warehouse.py)

## 新增一个建造目标

先写建筑的完成证据，再接入目标清单、配方和施工候选。按现场科技、位置、工具和实际库存筛选，最后核对建筑。第一口锅的全过程见[任务队列](../../docs/task-queues.md)。

多个目标可以并行备料，同一份石头不可花两次。负责人只是优先人选，紧急生存和玩家接管都能暂停建造。

## 如何验证

回放点树后换斧、等炭时被打断、材料转移、预制未放置、落成后离开视野、建筑明确损坏和同图回档。

[相关回放或集成检查](../../tests/regression/test_goal_queue.py) · [全套验证方式](../README.md#如何验证)
