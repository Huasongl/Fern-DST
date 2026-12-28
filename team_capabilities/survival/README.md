# 生存与应急

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

根据光照、饱食、理智、生命、温度和季节处理需要立即响应的风险。

**从这里读**　[buddy_evening.py](buddy_evening.py) · [buddy_light20.py](buddy_light20.py) · [buddy_fire.py](buddy_fire.py) · [buddy_sanity_health.py](buddy_sanity_health.py) · [buddy_winter.py](buddy_winter.py)

## 增加一个应急条件

明确危险信号、允许的应对动作及解除依据。例如入夜要核实角色身边确实有光，仅到营地不够。

解除危险后把选择权交还角色。保留长期目标，恢复前复查装备和现场。

## 如何验证

用白天、黄昏、洞穴和黑夜分别测试同一火把。确认收起火把不会让角色失去唯一光源。

[相关回放或集成检查](../../tests/regression/test_local_lighting.py) · [全套验证方式](../README.md#如何验证)
