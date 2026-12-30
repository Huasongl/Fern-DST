# 运行记录与逐日复盘

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

记录决策、任务回执和运行异常，供追踪任务中断、统计结果与复盘。

**从这里读**　[decision_history.py](decision_history.py) · [buddy_decision_explainer.py](buddy_decision_explainer.py) · [run_report.py](run_report.py) · [model_metrics.py](model_metrics.py)

## 长会话用量

按世界筛选后，用 `--since` 指定含时区的起点。持续使用 Codex CLI 的同一队伍按规划通道、模型和角色分组，对累计读数逐次求差后再汇总。输入已包含缓存命中，未缓存部分单列。缺少前一次读数或计数器意外下降时留空。共用一次请求的多人会分别列出该请求，整队总量应按模型统计，避免重复相加。

## 新增一项验收指标

定义事件起点、终点、证据与去重方式。按世界、天数和本次尝试切分。同一世界回档必须切断旧轮次。

记录只读，不能直接派发动作。点火成功和木炭入包分别统计。缺少观测时标为未知，不能填成零。

## 如何验证

用同日两轮、重复回执和延迟背包快照验证数字。再对照 H5 的显示，确认没有串轮。

[相关回放或集成检查](../../live/test_live_board.py) · [全套验证方式](../README.md#如何验证)
