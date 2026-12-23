# Fern-DST: Team Capabilities · 新电脑部署

纯文字模式（不装语音模型）。伙伴的“大脑”可选：**Codex CLI**、**DeepSeek API**、**千问（百炼 DashScope）** 或任意 **OpenAI 兼容接口**。

## 前置条件
1. Windows 10/11，Steam 版《饥荒联机版》
2. [Python 3.12 64 位](https://www.python.org/downloads/)（安装时勾选 *py launcher*）
3. [Git for Windows](https://git-scm.com/download/win)
4. 二选一：
   - Codex：安装 Codex 桌面版或 `npm i -g @openai/codex`，并**先登录一次**
   - API：准备好 API Key（DeepSeek / 千问 / 其他兼容接口）

## 安装

已有本地 master 工作区时，直接在该目录安装。以下克隆命令仅适用于已将 master 发布到个人远端的情况。先核对分支名称，避免新电脑默认检出旧版。

```powershell
git clone --branch master https://github.com/Huasongl/Fern-DST.git "$env:LOCALAPPDATA\DST-Xiaobai"
```
**退出游戏**，双击 `%LOCALAPPDATA%\DST-Xiaobai\Setup.cmd`。找不到游戏时运行：
```
Setup.cmd -Game "D:\SteamLibrary\steamapps\common\Don't Starve Together"
```

`Setup.cmd` 会依次完成：
1. 检查 Fern-DST 目录是否完整
2. 创建 venv，按 `requirements.txt` 安装依赖
3. 首次运行时**选择大脑**（Codex / DeepSeek / 千问 / 自定义），填写模型名和 Key，并做一次连通测试；同时生成 `voice.json`（`enabled=false`）
4. 只有选了 Codex 才会去找 Codex，并写入 `cli.txt`
5. 把 `team_capabilities` 模组镜像到游戏的 `mods` 目录
6. 调用 `autostart/install.py`，完成配对并注册登录自启动

可以重复运行，已有的本机配置不会被覆盖。

## 切换大脑
**退出游戏**，运行 `Setup.cmd -Brain`。Setup 会重启后台助手，让新的 Key 生效。只想查看当前配置：
```
venv\Scripts\python configure_brain.py --show
```
Key 存在 Windows 用户环境变量里，不写进任何文件：
| 接口 | 环境变量 |
|---|---|
| DeepSeek | `DEEPSEEK_API_KEY` |
| 千问 | `DASHSCOPE_API_KEY` |
| 自定义 | `XIAOBAI_API_KEY` |

高级用法：在 `team_config.json` 里给某个伙伴单独写 `backend`，就能让不同伙伴用不同的大脑。

## 进游戏
创建游戏 → 模组 → 服务器模组，启用 **Fern-DST: Team Capabilities**，进入世界后伙伴会自动连接。

## 更新

仅在个人远端已有 master 分支时运行拉取命令。本机独立开发期间使用当前提交。

```powershell
cd "$env:LOCALAPPDATA\DST-Xiaobai"
git pull --ff-only origin master
```
然后**退出游戏**，重新运行 `Setup.cmd`。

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
