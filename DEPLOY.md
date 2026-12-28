# Fern-DST: Team Capabilities · 新电脑部署

本页介绍源码安装。首次安装默认使用文字，可选 **Codex CLI**、**DeepSeek API**、**千问（百炼 DashScope）** 或其他 **OpenAI 兼容接口**。使用含 `Install.cmd` 的 Windows 安装包时，请看[安装包说明](autostart/README.md)。

## 前置条件
1. Windows 10/11，Steam 版《饥荒联机版》
2. [Python 3.12 64 位](https://www.python.org/downloads/)（安装时勾选 *py launcher*）
3. [Git for Windows](https://git-scm.com/download/win)
4. 二选一：
   - Codex：安装 Codex 桌面版或 `npm i -g @openai/codex`，并**先登录一次**
   - API：准备好 API Key（DeepSeek / 千问 / 其他兼容接口）

## 安装

**退出游戏。** 安装脚本要求仓库位于 `%LOCALAPPDATA%\Fern-DST-Team`。已有该目录的工作区时跳过第一行。

```powershell
git clone --branch master https://github.com/Huasongl/Fern-DST.git "$env:LOCALAPPDATA\Fern-DST-Team"
Set-Location "$env:LOCALAPPDATA\Fern-DST-Team"
.\Setup.cmd
```

如果找不到游戏，请将下面的示例路径换成实际游戏目录。

```powershell
.\Setup.cmd -Game "D:\SteamLibrary\steamapps\common\Don't Starve Together"
```

### 安装脚本的工作

1. 检查 Fern-DST 目录是否完整
2. 创建 venv，按 `requirements.txt` 安装依赖
3. 首次运行时**选择大脑**（Codex / DeepSeek / 千问 / 自定义），填写模型名和 Key，并做一次连通测试；同时生成 `voice.json`（`enabled=false`）
4. 只有选了 Codex 才会去找 Codex，并写入 `cli.txt`
5. 把 `team_capabilities` 模组镜像到游戏的 `mods` 目录
6. 调用 `autostart/install.py`，完成配对并注册登录自启动

可重复运行。安装器会沿用已有的模型和语音设置。

## 切换大脑
**退出游戏**，在仓库目录运行 `.\Setup.cmd -Brain`。安装器会重启后台助手。下方命令可查看当前配置。

```powershell
.\venv\Scripts\python.exe configure_brain.py --show
```
安装向导把密钥保存在 Windows 用户环境变量中。

| 接口 | 环境变量 |
|---|---|
| DeepSeek | `DEEPSEEK_API_KEY` |
| 千问 | `DASHSCOPE_API_KEY` |
| 自定义 | `FERN_DST_API_KEY` |

高级用法：在 `team_config.json` 里给某个伙伴单独写 `backend`，就能让不同伙伴用不同的大脑。

## 进游戏
在「创建游戏 → 模组 → 服务器模组」启用 **Fern-DST: Team Capabilities**。新房间默认「召唤并自主生存」和「四人·房主小克（薇克巴顿）」。房主选薇克巴顿后，小克接管房主，另召唤肥鱼（温蒂）、阿吉（薇诺娜）、小妮（薇格弗德）。旧房间若使用已移除的四人选项，请先重选与房主角色匹配的队伍，其他模式见[玩法表](README.md#先选玩法)。

进入地图后按 **Y** 输入 `/buddy list` 核对队伍。后台未连接时，输入 `/buddy pair status` 检查配对。在控制器未运行时，可双击 `Play.cmd`，或在仓库目录执行 `.\venv\Scripts\python.exe main.py`，选择 `1` 以文字模式启动。选择 `5` 可检查连接。

## 迁移已有安装

已在 `%LOCALAPPDATA%\Fern-DST-Team` 安装的用户可跳过本节。其他安装位置请先退出游戏、停止控制器和自动启动助手，记下现有启动快捷方式的目标和参数。

1. 将原工作区整体移到新目录，保留未跟踪的个人配置、配对、角色记忆和语音资源。已有同名目录时先核对内容，不要覆盖。
2. 虚拟环境的命令入口会记录绝对路径。将原环境移到备份位置，使用新目录中的 `Setup.cmd` 重建环境并重新注册助手。若已有登录启动快捷方式，请先确认它指向原安装，再移出启动文件夹。另装的本地语音环境按需重建。
3. 自定义服务如沿用旧密钥变量，请在本机迁移到 `FERN_DST_API_KEY` 或 `FERN_DST_TTS_KEY`，同步修改本机配置对应的变量名。不要把密钥写进仓库。使用千问时保留 `DASHSCOPE_API_KEY`。
4. 更新桌面快捷方式的目标、参数和工作目录。运行 `venv\Scripts\python.exe -B main.py --check`，确认自检通过后再从 Steam 进入游戏。

## 更新

退出游戏后，在使用 `origin/master` 的工作区执行以下命令。若拉取失败，先处理本机改动或分支差异。

```powershell
Set-Location "$env:LOCALAPPDATA\Fern-DST-Team"
git pull --ff-only origin master
if ($LASTEXITCODE -eq 0) { .\Setup.cmd }
```

更新后重新进场，通常可继续原存档。

## 同步原作者更新（wjc1207/Fern-DST）
原作者的代码放在 `Fern-DST/` 子目录里，用 subtree 方式合并：
```powershell
git remote add upstream https://github.com/wjc1207/Fern-DST.git   # 只需一次
git fetch upstream
git merge -X subtree=Fern-DST upstream/main
```
有冲突先检查任务协议和规划接口，运行[离线验证](docs/architecture.md#离线验证)后再决定是否发布到个人远端。

### 将通用修复提给原作者

把上游子树中的通用改动单独提交。在临时工作区从 `upstream/main` 开始，应用仅含子树相对路径的补丁，检查结果并运行上游测试。下面的示例只在本机准备补丁和工作区。

```powershell
$revision = Read-Host "要提取的单个提交"
$patch = Join-Path $env:TEMP "fern-change.patch"
git diff --binary --relative=Fern-DST --output="$patch" "$revision^" "$revision" -- Fern-DST/
git worktree add --detach ../Fern-review upstream/main
git -C ../Fern-review apply --check "$patch"
```

检查通过后再决定是否在该工作区应用补丁。通用修复应能在没有四人配置、音色、密钥和本机数据的原版仓库中独立运行。此流程不会推送或改动远程分支。

## 不在仓库里的东西（每台电脑独立）
| 文件 / 目录 | 说明 |
|---|---|
| `team_config.json` | 伙伴与模型配置 |
| `voice.json` | 语音开关 |
| `cli.txt` | Codex 所在路径 |
| `autostart/wake.key`、`autostart/installed.json` | 本机配对信息 |
| `decision_history/`、`role_state/`、`冒险记录/` | 运行记忆；需要迁移时手动复制 |
| `Fern-DST/data/` 下的运行记录、`Fern-DST/logs/` | 世界记忆和日志 |
| `venv/`、语音模型 | 运行环境与模型 |

## 生成单目录整合包

在根目录执行 `venv\Scripts\python.exe -B autostart/package_mod.py logs/Fern-DST-Team.zip`。解压后打开 `team_capabilities/Install.cmd`，房主首次配置参见 [Windows 助手](autostart/README.md)。源码安装请继续使用原有流程。不要拿配对过的游戏目录分发。

打包器从 `.agents/skills/play-dst` 读取通用说明和三份角色资料，生成 MOD 内的 `skills/play-dst`。控制器对照本机副本，匹配时读取游戏目录里的攻略，缺失或有差异时使用本机副本。自定义指南保留。更新攻略后重新构建整合包。安装器不需要历史对局、世界备份、聊天记录或模型凭据。模型登录和可选语音仍归房主管理。
