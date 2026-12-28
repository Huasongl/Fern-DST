# 狩猎与战斗

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

评估猎物、装备、队友和当前威胁，给出作战或撤离建议。

**从这里读**　[buddy_hunts.py](buddy_hunts.py) · [guard_equipment.py](guard_equipment.py) · [buddy_boss_hound.py](buddy_boss_hound.py)

## 接入新猎物

先区分路过、被锁定和主动狩猎，再评估装备、血量、周边敌人和可撤离路线。

击败猎物和收到掉落分别确认。队友受到威胁不直接等于全队出击，继续尊重各人的当前任务。

## 如何验证

分别构造独处、混群、低血、复活和掉落未拾取。检查角色能安全中止或换目标。

[相关回放或集成检查](../../tests/regression/test_guard_hunter.py) · [全套验证方式](../README.md#如何验证)
