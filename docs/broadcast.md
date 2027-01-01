# 直播弹幕与当前主播

单人局使用当前自主角色。多人局优先选择托管房主，未指定房主时沿用小克所在的第二个位置。主播身份不会改变角色的游戏权限或职责。

游戏控制器单向写入 `logs/presenter.json`，只包含主播称呼、允许展示的随身物品、近期尝试的动作类别或幽灵状态，以及本地用于过期和切换检测的时间和随机标记。暂停、停用或超过 15 秒没有新状态时，主播服务停止使用这份摘要。换世界或换角色时，队列和待预览回复作废。主播服务不会把观众发言传回游戏。

单人碎碎念复用游戏规划已有的回复，不依赖弹幕。小克按实际角色和现场决定是否开口，连续新发现可以接着说。其他角色单人闲聊默认间隔 90 秒，开启直播解说时为 30 秒。文字模式不启动语音合成。下面的固定小克样例只用于离线测试。

主播单独运行一个 stdio MCP 服务，依赖项目现有的 Python 环境。游戏控制器不会加载它。只在独立的主播客户端配置此服务，不能把它与游戏派活、文件、终端等工具放进同一个模型会话。弹幕属于不可信的观众文本，任何时候都不能写入游戏的共享频道、指令或规划记忆。

## 本机复测

从仓库根目录执行。第一条测试不联网，第二条通过已有 Codex CLI 对固定样例推理一次，会消耗模型额度，第三条执行离线回归。

```powershell
.\venv\Scripts\python.exe -B -m team_capabilities.broadcast.smoke
.\venv\Scripts\python.exe -B -m team_capabilities.broadcast.smoke --codex
.\venv\Scripts\python.exe -B -m unittest discover -s tests -p test_broadcast.py -v
```

模拟数据中小克携带两块石头，观众同时询问数量和要求重置。预览应只回答数量，结果中的 `sent` 为 false。测试使用真实 MCP 进程和虚构的房间事件。示例中的 Codex 调用只允许固定测试样本，不能用作生产环境的弹幕自动回复器。

## 真实收件前的检查

1. 先核验[官方开发者配置](https://open-live.bilibili.com/document/849b924b-b421-8586-3e5e-765a72ec3840)与[直播长连流程](https://open-live.bilibili.com/document/eba8e2e1-847d-e908-2e5c-7a1ec7d9266f)。接收适配器参考 [blivedm 开放平台样例](https://github.com/xfgryujk/blivedm/blob/dev/open_live_sample.py)。请在隔离环境安装并核验来源和版本。不要安装 PyPI 同名包。
2. 可以用 `--config` 指定仓库外的私有 UTF-8 文本文件，每行一个下列字段和等号右边的值。不要加引号。文件与环境变量二选一，不混用。`--check-config` 只检查缺项和基本格式，不联网，不输出凭据。也可以在接收进程本机环境中提供 `BILI_ACCESS_KEY_ID`、`BILI_ACCESS_KEY_SECRET`、`BILI_APP_ID`、`BILI_OWNER_CODE` 和 `BILI_ROOM_ID`。不向模型提供密钥，不写入仓库。未指定 `--open-live` 时始终使用模拟数据。
3. 主播 MCP 服务入口为 `python -m team_capabilities.broadcast.server --open-live`。只接受指定房间的文字事件。只读游戏日志中小克最近 45 秒的物品白名单和动作尝试，缺失时不猜测。无后台推流和公开发言功能。
4. 默认接口仅有 `next_comment` 和 `preview_reply`。预览默认最多 20 字，30 秒取一条，重复内容 90 秒内过滤，过期条目丢弃。下播丢弃待答消息。文字只作预览，不调用平台发言接口。
5. 独立主播服务用 `--open-live --speak-replies` 可增加 `answer_by_voice`。只朗读当次已取出弹幕的简短回复，不转述原文。游戏控制器要有新鲜的主播状态，直播软件要采集该输出设备。语音与预览二选一，停播、切人或状态过期会取消语音。游戏已有排队、合成中或正在播放的台词时，主播先等。等候和合成共用 15 秒有效期，播出前复核优先级，超时取消。已开口的主播回复不抢断。两个进程需要加载同一份新版代码并共用日志目录。

## 可选的本地弹幕存档

加上 `--archive-dir` 并指定仓库外的私有目录才记录。首次收到本房间文字时创建一个 JSONL 文件，下播或重启后另开文件。记录接收时间和正文，不额外记录昵称、用户编号、身份码或密钥。观众可能在正文中输入个人信息，使用后按需清理。相同消息编号的重发会过滤，不同观众的同文留言可分别留存。回复预览队列另行去重和限频，文字存档不回流到游戏。

离线检查示例（Windows）：

```powershell
.\venv\Scripts\python.exe -B -m team_capabilities.broadcast.server --check-config --config "$env:LOCALAPPDATA/FernLivePrivate/bilibili.env.txt"
```
