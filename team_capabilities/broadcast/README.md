# 直播展示与互动边界

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

把允许展示的现场信息单向交给主播服务。与游戏规划、电脑操作和验收规则隔离。

**从这里读**　[state.py](state.py) · [presenter.py](presenter.py) · [server.py](server.py) · [smoke.py](smoke.py)

## 增加一个展示字段

先限定字段来源、允许的值和过期规则，再按[直播说明](../../docs/broadcast.md)处理切换。H5 任务展示另见[直播目录](../../live/README.md)。

只展示已核实内容。观众消息不能变成游戏任务或本机操作，角色聊天不修改验收结果。

## 如何验证

离线检查切换世界、暂停、过期、重复消息和越界请求。不要在测试中发送真实弹幕。

[相关回放或集成检查](../../tests/test_broadcast.py) · [全套验证方式](../README.md#如何验证)
