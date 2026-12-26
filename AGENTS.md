# Agent & Contributor Guidelines

本文件面向所有在本仓库协作开发的 AI Agent（Codex、Antigravity、Claude Code 等）与人工开发者。

## 1. Git Commit 规范（与上游 `wjc1207/Fern-DST` 一致）

所有提交必须严格遵循 **Conventional Commits**，与上游历史保持一致：

```text
<type>(<scope>): <summary>
```
或省略可选 `<scope>`：
```text
<type>: <summary>
```

### 允许的 `type`
- `feat`：新增玩法能力、角色机制、皮肤、工具或接口
- `fix`：缺陷修复、异常边界处理、兼容修复
- `refactor`：不改变外部行为的代码重构或分层调整
- `perf`：性能优化、提示词/上下文预算优化
- `docs`：文档、说明、注释、贡献规范更新
- `test`：补充或调整离线单测与回归测试
- `chore`：版本号同步、打包发布、构建脚本或杂项维护

### 可选 `scope`（简短小写英文）
例如：`buddy`、`camp`、`combat`、`survival`、`planner`、`voice`、`lua`、`skin`、`release`、`docs` 等。

### `summary` 与正文要求
- **首行（Subject）**：使用**简洁英文祈使句**，冒号后首字母小写，末尾**不加句号**；尽量控制在 72 字符以内。
- **正文（Body，非微小改动建议补充）**：借鉴 Chromium 等大型仓库规范，空一行后简述 **Why（根因、背景与设计取舍）**，而不是复述 diff；避免后续协作者或 Agent 误改回旧坑（如每行尽量 72 字符内折行）。
- **验证尾注（`Test:` Footer，涉及代码改动时建议补充）**：在最末段用 `Test:` 标明实际执行的测试命令与结果（若为纯文档改动可写 `Test: not applicable (docs only)` 或省略）。
- 完整示例：
  ```text
  fix(camp): clarify existing tech stations in planner prompts

  Stateless planner calls saw remote researchlab entries marked
  "unconfirmed" without an explicit building_id and rebuilt a second lab
  in the wild. Surface existing tech station IDs/coordinates in base_plan
  and foundation_hint instead of adding a global hard-ban, keeping
  satellite outposts possible.

  Test: unittest discover -s tests (384/384 OK); xiaobai.py --check
  ```
- 纯微调/单行文档修改可只写首行，例如：
  - `fix(skin): darken DeepSeek and Gemini neutral mouths and bump to v0.11.2`
  - `chore(release): bump team_capabilities to v0.13.1`
  - `docs: add AGENTS.md with upstream Conventional Commits guidelines`
- 不要把大段临时调试日志贴进 commit message。
- 涉及用户可感知的行为/玩法变更时，同步更新根目录 [CHANGELOG.md](CHANGELOG.md)。

## 2. 分层与边界

- `Fern-DST/` 保留上游独立性，禁止在 `Fern-DST/python/` 中反向导入 `team_capabilities`。
- `team_capabilities/` 存放多伙伴分工、策略、模型路由与语音扩展，新代码放在对应子包内，使用完整包路径导入。
- 避免用过激的全局硬禁止规则锁死模型自主决策；优先修复感知信息盲区、提示词表达和本地反射时机，把最终决策权留给模型。
- 严禁提交任何本机密钥、配置、日志或运行数据库（如 `team_config.json`、`logs/`、`decision_history/`、`Fern-DST/logs/`、API Key、Token）。

## 3. 提交前必检

在仓库根目录执行（Windows PowerShell 5.1 使用 `;` 分隔命令）：

```powershell
$python = ".\venv\Scripts\python.exe"
& $python -B xiaobai.py --check
& $python -B -m unittest discover -s tests -q
git diff --check
```

- 修改 `Fern-DST/python/` 时，额外运行上游伴侣测试：
  ```powershell
  $env:PYTHONPATH = "$PWD;$PWD\Fern-DST\python;$PWD\Fern-DST\python\tests"
  & .\venv\Scripts\python.exe -B -m unittest discover -s Fern-DST/python/tests -p "test_companion*.py" -q
  ```
- 修改 `Fern-DST/mods/team_capabilities/scripts/` 下的 Lua 文件后，如本机已部署 Steam 模组目录，需同步过去并核对哈希一致。
- 发布 Steam 工坊版本时，按 [Fern-DST/.agents/skills/dst-release-wrapup/SKILL.md](Fern-DST/.agents/skills/dst-release-wrapup/SKILL.md) 同步版本号并验证打包。
