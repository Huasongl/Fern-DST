# Agent & Contributor Guidelines

本文件面向所有在本仓库协作开发的 AI Agent（Codex、Antigravity、Claude Code 等）与人工开发者。

## 收到仓库链接时

用户希望在这台电脑安装或验证游戏伙伴时，先读 [Agent 自动安装](DEPLOY.md#agent-install)，按其中的 PowerShell 流程部署并检查退出码和最后一行 JSON。默认只安装项目和 MOD 内的攻略。不要替用户重置世界、改全局技能、消耗技能点或开启直播。若只是浏览或开发，继续按下文工作。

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
- **首行（Subject）**：采用 **英文 Conventional Commits 前缀 + 简洁中文说明**，冒号后接一句话概括核心改动，末尾**不加句号**；尽量简明易扫读。
- **正文（Body，非微小改动建议补充）**：借鉴 Chromium 等大型仓库规范，空一行后用中文简述 **Why（根因、背景与设计取舍）**，而不是复述 diff；避免后续协作者或 Agent 误改回旧坑。
- **验证尾注（`Test:` Footer，涉及代码改动时建议补充）**：在最末段用 `Test:` 标明实际执行的测试命令与结果（纯文档改动可写 `Test: git diff --check (docs only)` 或省略）。
- 完整示例：
  ```text
  feat(combat): 温蒂带阿比盖尔直清矿区高脚鸟并优先大肉口粮

  实局前5天中，肥鱼遇高脚鸟因阿比盖尔接战状态、背包12～14格及仅持斧/镐被拦下，
  导致0次主动攻击；同时本地觅食发起了52次低收益胡萝卜搜索（生/熟仅+12.5饱食）。
  现放开温蒂+阿比盖尔清场落单高脚鸟拿2大肉+鸟蛋并清出金矿，第3天起降级远寻胡萝卜、
  优先拾肉与浆果入锅，同时将家内满包放地改为优先使用原生 drop_item。

  Test: unittest discover -s tests (388/388 OK, skipped=1); main.py --check
  ```
- 纯微调/单行文档修改可只写首行，例如：
  - `fix(camp): 在规划提示中明示已建科技站坐标与编号`
  - `chore(release): 同步 team_capabilities 版本至 v0.13.1`
  - `docs: 调整提交规范为英文前缀加中文说明`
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
& $python -B main.py --check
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
