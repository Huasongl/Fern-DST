# 运行与角色接管

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

启动控制器，确定世界、角色归属、队伍模式和可用权限。

**从这里读**　[controller.py](controller.py) · [buddy_config.py](buddy_config.py) · [buddy_roles.py](buddy_roles.py)

## 新角色接入

先确认角色属于托管还是玩家，再应用对应队伍配置。断线时重新核对绑定，避免把旧角色的订单交给重连的新角色。

不要在启动阶段指定建造顺序。把当前队伍和接管状态提供给派单层，由角色选择。

## 如何验证

单人、双人、四人分别启动，模拟玩家接管和暂时掉线，确认仍只管理获准的角色。

[相关回放或集成检查](../../tests/test_architecture.py) · [全套验证方式](../README.md#如何验证)
