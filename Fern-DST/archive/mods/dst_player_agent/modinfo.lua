name = "DST Player Agent [Archived / Discontinued]"
description = [[
[ARCHIVED / DISCONTINUED] This client-only mod is no longer maintained.
Player autopilot has been merged into the unified "Fern-DST: Team Capabilities" mod (supports /buddy self to pilot your own character AND up to 2 AI companions with combat, 4-season survival, Crock Pot cooking, exploration, and more).
Please switch to Fern-DST: Team Capabilities: https://github.com/wjc1207/DST-Hierarchical-Agent

【已归档 / 停止更新】本纯客户端版已合并至统一版《Fern-DST: Team Capabilities》（同时支持 /buddy self 托管主角 + 最多 2 名 AI 伙伴），本条目仅保留兼容旧存档，请迁移至 Fern-DST: Team Capabilities。

---
Legacy description:
通过本机回环 MCP 桥接让 AI 操控你的角色：支持角色操控 HUD、@自己 聊天指令、长期生存目标与原版动作执行（采集、砍树、挖矿、生火、烹饪、存取箱子、建造、撤退等）。

Control your DST character through a local loopback MCP bridge with HUD controls, @自己 chat instructions, and long-term survival goals.
Open-source repo: https://github.com/wjc1207/DST-Hierarchical-Agent
]]
author = "Retard Wang"
version = "1.9.2"
forumthread = ""

icon_atlas = "modicon.xml"
icon = "modicon.tex"

api_version = 10
dst_compatible = true
client_only_mod = true
all_clients_require_mod = false

server_filter_tags = {}

configuration_options =
{
    {
        name = "performance_interval",
        label = "Performance log interval",
        hover = "Seconds between compact client FPS summaries; full state dumps are disabled.",
        options =
        {
            { description = "2 seconds", data = 2.0 },
            { description = "5 seconds", data = 5.0 },
            { description = "10 seconds", data = 10.0 },
        },
        default = 5.0,
    },
    {
        name = "scan_radius",
        label = "Nearby scan radius",
        hover = "World units searched for useful resources, light and danger.",
        options =
        {
            { description = "10", data = 10 },
            { description = "15", data = 15 },
            { description = "20", data = 20 },
            { description = "25", data = 25 }
        },
        default = 15,
    },
}
