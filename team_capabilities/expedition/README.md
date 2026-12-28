# 探图与采集

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

处理矿区、采集、池塘、取水、绕行和物资回收。根据共享线索生成可走的下一段路线。

**从这里读**　[buddy_gather.py](buddy_gather.py) · [buddy_quarry.py](buddy_quarry.py) · [buddy_ponds.py](buddy_ponds.py) · [buddy_detour20.py](buddy_detour20.py)

## 增加一种野外寻找任务

定义想找什么、看到了什么才算找到，以及无收获时何时换区。路线要能被缺光、饥饿和威胁中断。

发现矿区、看见金矿、挖出矿石和拾取入包分别记录。探索独立推进，建造可以使用发现的地点。

## 如何验证

找草的具体落脚点由[上游寻路](../../Fern-DST/python/executor/companion_search.py)选择。草原记录只能提示方向。先用现场可采的草，再检查有草记录的区域。任务被游戏接受后才临时标记搜索方向，连续两处完整扫描落空就暂时换区。参见[找草分路回放](../../Fern-DST/python/tests/test_companion_grass_routes.py)。

模拟路径不通、旧标记已空、途中遇险和背包已满。检查没有持续折返同一地点。

[相关回放或集成检查](../../tests/regression/test_quarry_trip.py) · [全套验证方式](../README.md#如何验证)
