# 角色交流与配音

[扩展目录](../README.md) · [系统架构](../../docs/architecture.md) · [任务流程图](../../docs/task-queues.md)

处理队内消息、角色口吻、语音合成、播放和用量统计。

**从这里读**　[buddy_chatter.py](buddy_chatter.py) · [buddy_talk.py](buddy_talk.py) · [fish_game_voice.py](fish_game_voice.py) · [team_room.py](team_room.py)

## 增加一个发言时机

把已确认的事件转换为简短话题，按角色选择口吻。区分求救和普通闲聊，避免同一事件重复播出。

发言不等于行动。音频播放失败不能撤销任务或修改背包。直播观众输入走独立的直播通道。

## 如何验证

验证纯文字模式、角色独立冷却、求救、同一消息去重和合成失败。先用离线样本。

[相关回放或集成检查](../../tests/test_chat_filter.py) · [全套验证方式](../README.md#如何验证)
