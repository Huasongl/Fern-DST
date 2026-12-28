# 派单与动作交接

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

判断当前决定权属于玩家、正在执行的任务、角色 AI 还是本地应急动作。每个角色一次只提交一个可执行动作。

**从这里读**　[fern_client.py](fern_client.py) · [buddy_autonomy.py](buddy_autonomy.py) · [buddy_forage.py](buddy_forage.py) · [team_orders.py](team_orders.py)

## 增加一个可中断的短任务

先核对暂停、接管、角色权限、当前任务和紧急风险。只在允许时提议动作。提交后区分接受、执行、失败和真实结果。

建造目标留在营地模块。通用动作校验和实际执行分别见[任务板契约](../../Fern-DST/python/executor/board_contract.py)与[游戏执行器](../../Fern-DST/python/executor/companion_tasks.py)。上游不反向依赖扩展。

## 如何验证

验证 AI 答复到达时、正在执行时、普通等待时和危急时的行动归属。检查同一角色不会同时接两单。

[相关回放或集成检查](../../tests/regression/test_buddy_autonomy.py) · [全套验证方式](../README.md#如何验证)
