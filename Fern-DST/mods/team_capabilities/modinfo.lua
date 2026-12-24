name = "Fern-DST: Team Capabilities"
description = [[
在服务器模组中启用这一项即可。房主进入地图后，按队伍设置唤起本机后台，召唤伙伴合作生存。可配置启动方式、伙伴和目标。默认手动控制主角。选择“四人·房主小克”后，威尔逊房主由 AI 控制，另召唤三名伙伴。

首次使用请在房主电脑运行 Windows 安装包的 Install.cmd，登录自己的 AI 服务。自主模式会消耗模型额度。其他玩家需安装同版模组，加入房间不会自动启动他们的后台。

按 Y 输入 /buddy auto off 可暂停自主行动。基于 wjc1207 的 Fern-DST。
]]
author = "Retard Wang"
version = "0.14.0"
forumthread = ""

icon_atlas = "modicon.xml"
icon = "modicon.tex"

api_version = 10
dst_compatible = true
client_only_mod = false
all_clients_require_mod = true
server_filter_tags = {"ai", "agent", "companion", "buddy"}

configuration_options =
{
    {
        name="buddy_food_world", label="新世界食材",
        hover="只在生成新地面时增加默认数量的胡萝卜、猪屋和池塘。保留手动设置。单个池塘的青蛙数量请在世界设置内调整。",
        options={
            {description="沿用世界设置",data="default"},
            {description="胡萝卜较多",data="carrot"},
            {description="胡萝卜、猪屋、池塘较多",data="rich"}
        }, default="default"
    },
    {
        name="buddy_start", label="进世界后",
        hover="自主模式会调用本机配置的 AI。只启动后台时，仍可用 /buddy 指令手动召唤。",
        options={
            {description="召唤并自主生存",data="auto"},
            {description="召唤并跟随",data="summon"},
            {description="只启动后台",data="controller"},
            {description="不自动启动",data="off"}
        },default="auto"
    },
    {
        name="buddy_team", label="自动召唤",
        hover="房主小克选威尔逊，单人房主肥鱼选温蒂。需召唤并自主生存。/buddy auto off 暂停。",
        options={{description="四人（另召唤四个伙伴）",data="squad"},
                 {description="四人·房主小克（威尔逊）",data="host_squad"},
                 {description="单人·房主肥鱼（温蒂）",data="host_wendy"},
                 {description="肥鱼和小克",data="duo"},{description="仅肥鱼",data="feiyu"}},default="squad"
    },
    {
        name="buddy_goal", label="自主目标",
        hover="只在开启自主生存时使用。进游戏后可用 /buddy auto 自定义目标。",
        options={
            {description="建家种田过冬",data="survive"},
            {description="探索采集",data="explore"},
            {description="营地建设",data="camp"},
            {description="储粮与防线",data="winter"}
        },default="survive"
    },
    {
        name = "scan_radius",
        label = "感知半径",
        hover = "Strict server-side local perception radius (no global map cheating).",
        options =
        {
            { description = "10 (tight)", data = 10 },
            { description = "15 (client-like)", data = 15 },
            { description = "20 (default)", data = 20 },
        },
        default = 20,
    },
    {
        name = "action_delay_ms",
        label = "模拟操作延迟",
        hover = "Optional delay before executing actions on the server (useful for client-like benchmarks).",
        options =
        {
            { description = "0 ms (default)", data = 0 },
            { description = "100 ms", data = 100 },
            { description = "200 ms", data = 200 },
            { description = "350 ms", data = 350 },
        },
        default = 0,
    },
}
