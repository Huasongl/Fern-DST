name = "Fern-DST: Team Capabilities"
description = [[
新房间默认四人。房主选薇克巴顿，由小克接管。另三位是肥鱼（温蒂）、阿吉（薇诺娜）、小妮（薇格弗德）。四人各自规划，共用营地。

房主先运行 Windows 安装包的 Install.cmd，登录 AI 服务，再启用此服务器模组。自主生存消耗模型额度。其他玩家需安装同版模组，加入时不会自动启动后台。

F8 切换视角，Shift+F8 开关轮播，Ctrl+F8 回房主。按 Y 输入 /buddy auto off 暂停自主行动。基于 wjc1207 的 Fern-DST。
]]
author = "Retard Wang"
version = "0.15.0"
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
        hover="托管房主需选「召唤并自主生存」。只启动后台时，可用 /buddy summon 手动召唤。",
        options={
            {description="召唤并自主生存",data="auto"},
            {description="召唤并跟随",data="summon"},
            {description="只启动后台",data="controller"},
            {description="不自动启动",data="off"}
        },default="auto"
    },
    {
        name="buddy_camera_seconds", label="四人观战轮播",
        hover="四人托管默认每 3 分钟轮换附近视角。F8 切换，Shift+F8 开关轮播，Ctrl+F8 回房主。",
        options={{description="手动",data=0},{description="每分钟",data=60},
                 {description="每三分钟",data=180},{description="每五分钟",data=300}},default=180
    },
    {
        name="duo_review", label="托管暂停复盘",
        hover="适用三人、双人或单人薇克巴顿。入夜15秒后暂停，开启后阵亡也会暂停。",
        options={{description="关闭",data=false},{description="前20天每晚",data=true},
                 {description="前30天每晚",data="nightly30"},
                 {description="第10、20夜及阵亡",data="milestones"}},default=false
    },
    {
        name="buddy_team", label="自动召唤",
        hover="托管人数含房主。按所选组合匹配房主角色。手动房主只额外召唤伙伴。",
        options={{description="四人·房主小克（薇克巴顿）",data="host_wicker_squad"},
                 {description="三人·房主小克＋温蒂＋女武神",data="host_wicker_trio"},
                 {description="双人·温蒂＋威尔逊",data="host_duo"},
                 {description="双人·温蒂＋薇克巴顿（任选房主）",data="host_duo_wicker"},
                 {description="手动房主·另召唤四名伙伴",data="squad"},
                 {description="单人·房主肥鱼（温蒂）",data="host_wendy"},
                 {description="单人·房主小克（薇克巴顿）",data="host_wicker"},
                 {description="手动房主·另召唤肥鱼和小克",data="duo"},{description="手动房主·另召唤肥鱼",data="feiyu"}},default="host_wicker_squad"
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
        hover = "服务器只返回角色周围指定范围内的观察结果。",
        options =
        {
            { description = "10（较小）", data = 10 },
            { description = "15（接近客户端）", data = 15 },
            { description = "20（默认）", data = 20 },
        },
        default = 20,
    },
    {
        name = "action_delay_ms",
        label = "模拟操作延迟",
        hover = "服务器在执行动作前等待指定时间，用于模拟客户端操作延迟。",
        options =
        {
            { description = "0 ms（默认）", data = 0 },
            { description = "100 ms", data = 100 },
            { description = "200 ms", data = 200 },
            { description = "350 ms", data = 350 },
        },
        default = 0,
    },
}
