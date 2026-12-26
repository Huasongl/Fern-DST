# Team Capabilities one-click setup (text mode; brain = Codex CLI or any OpenAI-compatible API).
# Usage: Setup.cmd [-Game "<DST dir>"] [-Brain]   (-Brain: re-choose the brain even if team_config.json exists)
param([string]$Game = "", [switch]$Brain)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Base = $PSScriptRoot
function Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "失败：$m" -ForegroundColor Red; exit 1 }

# 0. location: install.py / Uninstall.cmd assume %LOCALAPPDATA%\Fern-DST-Team
$Expected = Join-Path $env:LOCALAPPDATA 'Fern-DST-Team'
if ((Resolve-Path $Base).Path.TrimEnd('\') -ne $Expected) {
    Fail "请把仓库 clone 到 $Expected`n  git clone --recursive <仓库地址> `"$Expected`""
}

# 1. Fern-DST (vendored as a subtree in this repo)
Step '检查 Fern-DST'
if (-not (Test-Path "$Base\Fern-DST\python\mcp_agent")) { Fail '仓库不完整：缺少 Fern-DST 目录，请重新 git clone' }

# 2. Python venv + deps
Step '准备 Python 3.12 环境'
$py = "$Base\venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    & py -3.12 -m venv "$Base\venv"
    if ($LASTEXITCODE) { Fail '需要 64 位 Python 3.12 和 py 启动器：https://www.python.org/downloads/' }
}
& $py -m pip install --disable-pip-version-check -q -r "$Base\requirements.txt"
if ($LASTEXITCODE) { Fail 'pip 安装依赖失败' }

# 3. local config files (never overwritten)
Step '生成本机配置'
$newCfg = -not (Test-Path "$Base\team_config.json")
if ($newCfg -or $Brain) {
    & $py -X utf8 "$Base\configure_brain.py"
    if ($LASTEXITCODE -eq 3) { Write-Host '  API 连通测试失败，可稍后运行 Setup.cmd -Brain 重新设置' -ForegroundColor Yellow }
    elseif ($LASTEXITCODE) { Fail '大脑配置未完成' }
}
# pick up API keys just written to the user environment, so the restarted helper inherits them
foreach ($n in 'DEEPSEEK_API_KEY','DASHSCOPE_API_KEY','FERN_DST_API_KEY') {
    $v = [Environment]::GetEnvironmentVariable($n, 'User'); if ($v) { Set-Item "env:$n" $v }
}
$brainType = & $py -X utf8 -c "import json;print((json.load(open(r'$Base\team_config.json',encoding='utf-8-sig')).get('default_backend') or {}).get('type','codex'))"
Write-Host "  大脑类型：$brainType"
$voice = "$Base\voice.json"
$vc = if (Test-Path $voice) { Get-Content $voice -Raw -Encoding UTF8 | ConvertFrom-Json } else { [pscustomobject]@{} }
if ($vc.PSObject.Properties.Name -notcontains 'enabled') {
    $vc | Add-Member -NotePropertyName enabled -NotePropertyValue $false
    $vc | Add-Member -NotePropertyName ptt -NotePropertyValue $false -Force
    [IO.File]::WriteAllText($voice, ($vc | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
    Write-Host '  语音已关闭（voice.json enabled=false），自动会话为纯文字模式'
}

# 4. Codex CLI (only when the brain is codex)
Step '查找 Codex CLI'
$codex = Get-Command codex.exe, codex -ErrorAction SilentlyContinue | Select-Object -First 1
if ($brainType -ne 'codex') {
    Write-Host '  使用 API 大脑，跳过 Codex'
} elseif ($codex) {
    Write-Host "  PATH 中已有：$($codex.Source)"
} else {
    $pkg = Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction SilentlyContinue | Sort-Object Version -Descending | Select-Object -First 1
    $exe = if ($pkg) { Join-Path $pkg.InstallLocation 'app\resources\codex.exe' }
    if ($exe -and (Test-Path $exe)) {
        [IO.File]::WriteAllText("$Base\cli.txt", (Split-Path $exe), (New-Object Text.UTF8Encoding $false))
        Write-Host "  使用 Codex 桌面版：$exe（已写入 cli.txt）"
    } else {
        Write-Host '  未找到 Codex。请安装 Codex 桌面版或 npm i -g @openai/codex，登录后重新运行 Setup.cmd。' -ForegroundColor Yellow
    }
}

# 5. game + mod
Step '查找饥荒联机版并安装模组'
if (-not $Game) {
    $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
    $libs = @()
    if ($steam) {
        $libs += $steam
        $vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
        if (Test-Path $vdf) { $libs += ([regex]::Matches((Get-Content $vdf -Raw), '"path"\s*"([^"]+)"') | ForEach-Object { $_.Groups[1].Value -replace '\\\\', '\' }) }
    }
    $Game = $libs | ForEach-Object { Join-Path $_ "steamapps\common\Don't Starve Together" } | Where-Object { Test-Path (Join-Path $_ 'bin64\dontstarve_steam_x64.exe') } | Select-Object -First 1
}
if (-not $Game -or -not (Test-Path (Join-Path $Game 'mods'))) { Fail '找不到游戏，请用 Setup.cmd -Game "<游戏安装目录>" 重试' }
Write-Host "  游戏：$Game"
if (Get-Process dontstarve_steam_x64 -ErrorAction SilentlyContinue) { Fail '请先退出饥荒联机版再安装' }
$src = "$Base\Fern-DST\mods\team_capabilities"
$dst = Join-Path $Game 'mods\team_capabilities'
# Move only a paired copy from this installation. Keep the user's world untouched.
$oldMod = Join-Path $Game 'mods\dst_buddy_agent'
if ((Test-Path -LiteralPath $oldMod) -and !(Test-Path -LiteralPath $dst)) {
    $modsPath = (Resolve-Path -LiteralPath (Join-Path $Game 'mods')).Path
    $old = Get-Item -LiteralPath $oldMod -Force
    $savedKey = Join-Path $old.FullName 'scripts\jev_buddy_wake_key.lua'
    $localKey = Join-Path $Base 'autostart\wake.key'
    if ($old.Parent.FullName -ne $modsPath -or $old.LinkType -or $old.Name -ne 'dst_buddy_agent' -or
        !(Test-Path -LiteralPath $savedKey) -or !(Test-Path -LiteralPath $localKey)) { Fail '旧模组未确认归属，请检查旧版配对。' }
    $key = (Get-Content -Raw -LiteralPath $localKey).Trim()
    if ($key -notmatch '^[0-9a-f]{64}$' -or !(Get-Content -Raw -LiteralPath $savedKey).Contains($key)) { Fail '旧模组属于其他安装，未改动。' }
    Rename-Item -LiteralPath $old.FullName -NewName 'team_capabilities' -ErrorAction Stop
}
# Keep pairing files and any user additions on upgrade.
robocopy $src $dst /E /XF jev_companion_config.lua jev_buddy_wake_key.lua .fern-dst-version /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Fail "复制模组失败（robocopy $LASTEXITCODE）" }

# 6. pairing + autostart helper (existing installer)
Step '配对并注册自启动助手'
& $py -X utf8 "$Base\autostart\install.py" --game "$Game"
if ($LASTEXITCODE) { Fail 'autostart/install.py 未完成，见上方提示' }

Write-Host "`n完成。打开游戏 → 创建游戏 → 模组 → 服务器模组，启用 Fern-DST: Team Capabilities，进入世界即可。" -ForegroundColor Green
Write-Host '手动启动 / 调试：双击 Play.cmd。切换大脑：Setup.cmd -Brain 或 venv\Scripts\python configure_brain.py'
