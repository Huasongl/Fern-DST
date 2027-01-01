"""Read-only browser source for team and solo livestreams."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone
import sqlite3, json, re

root = Path(__file__).resolve().parent
repo = root.parent
assets = root / "assets"
saves = Path.home() / "Documents/Klei/DoNotStarveTogether"
names = {2: "小克", 1: "肥鱼", 3: "阿吉", 4: "小妮"}
portraits = {
    "wickerbottom": ("/host.png", "/host-coding.png", "小克·房主"),
    "wendy": ("/wendy-host.png", "/wendy-coding.png", "肥鱼·房主"),
    "winona": ("/winona-host.png", "/winona-coding.png", "阿吉·房主"),
    "wathgrithr": ("/wathgrithr-host.png", "/wathgrithr-coding.png", "小妮·房主"),
}
portrait_paths = {path for idle, coding, _ in portraits.values() for path in (idle, coding)}
actions = dict(
    jump_wormhole="穿越虫洞",
    attack="狩猎",
    collect="采集",
    search="探索",
    work="野外作业",
    equip="换装备",
    place="建造",
    move="赶路",
    cook_meal="下厨",
    refuel="添柴",
    visit_building="返回营地",
    craft="制作",
    give_buddy="分享物资",
    ignite_tree="点树制炭",
    eat="进食",
    deposit="存放物资",
    withdraw="取物资",
    deploy="种植",
    stay="驻守",
    plant="种植",
    harvest="收获",
)
items = dict(
    twigs="树枝",
    cutgrass="草",
    rocks="石头",
    log="木头",
    goldnugget="金子",
    flint="燧石",
    froglegs="蛙腿",
    drumstick="鸡腿",
    smallmeat="小肉",
    meat="大肉",
    meatballs="肉丸",
    frogglebunwich="蛙腿三明治",
    perogies="饺子",
    red_cap="红蘑菇",
    green_cap="绿蘑菇",
    blue_cap="蓝蘑菇",
    red_cap_cooked="烤红蘑菇",
    green_cap_cooked="烤绿蘑菇",
    blue_cap_cooked="烤蓝蘑菇",
    berries="浆果",
    berries_juicy="多汁浆果",
    charcoal="木炭",
    researchlab="一本",
    researchlab2="二本",
    tent="帐篷",
    pickaxe="镐子",
    cookpot="烹饪锅",
    axe="斧头",
    torch="火把",
    spear_wathgrithr="战矛",
    campfire="火堆",
    firepit="石火坑",
    boards="木板",
    rope="绳子",
    backpack="背包",
    carrot="胡萝卜",
    potato="土豆",
    tomato="番茄",
    seeds="种子",
    garden_digamajig="耕地机",
)
daily_goals = {
    1: "探矿建一本，攒够六块炭",
    2: "架起第一口锅",
    3: "打肉下锅，给小克烤蘑菇",
    4: "建石火坑，试用烤蘑菇回理智",
    5: "播下第一块田，给小克备好蘑菇",
    6: "建二本，做背包",
    7: "在家分区种树苗、草和浆果丛",
    8: "做长矛和木甲，迎战猎犬",
    9: "搭帐篷，备好睡前口粮",
    10: "做暖石，备冬帽和过冬口粮",
}

# On-screen suggestions only. The player can override the goal for a given day.
wendy_goals = {
    **daily_goals,
    1: "找金矿，建一本",
    2: "收齐木炭，架起第一口锅",
    3: "和阿比盖尔打肉，做第一锅肉丸",
    4: "建石火坑，储备燃料",
    5: "移栽浆果丛，补肥促生长",
    8: "备好护甲，和姐姐迎战猎犬",
    20: "核对暖石、冬装和存粮",
    40: "核对营地和补给，完成四十夜挑战",
}


def solo_goal(day):
    if day in wendy_goals:
        return wendy_goals[day]
    if day < 20:
        return "备好暖石、冬装和过冬口粮"
    if day <= 35:
        return "维持供暖，和姐姐补足肉食"
    return "准备雨具，恢复营地生产"


fix_labels = {
    "heat_clear": "点树后撤出热区再等炭",
    "trail_seeds": "小克顺路捡种子",
    "dusk_supply": "黄昏先保照明，再就近收炭",
    "openforest": "空营地附近也能分头点树",
    "spearfirst": "探矿途中优先备齐战矛材料",
    "bishop": "遇到主教先拉开再绕行",
    "campfire51": "营地篝火不阻塞递肉备餐",
    "campmeat50": "篝火光照边救饥秒递肉食",
    "hunt49": "火坑采石让位肥鱼优先猎肉",
    "charcoal49": "十五格全砍炭烧树连守不脱钩",
    "duskchar47": "黄昏烧树等满六十秒稳砍炭",
    "meat47": "营地救饥放出最后一块肉",
    "retreat48": "烧树退避查全格稳砍木炭",
    "unfreeze48": "阻塞板定时重规划防原地冻僵",
    "scan46": "烧树退避守在八格内稳砍炭",
    "hunt46": "低饱食先猎肉不卡野炊柴草",
    "torch46": "残火把优先补枝或回营避黑",
    "twig45": "火把和斧头合算树枝",
    "rock45": "带镐优先深入已知岩地",
    "route45": "延长采石可走距离",
    "twig44": "出门前就近分枝做斧头",
    "light44": "夜里有光可近接鸡腿",
    "ore43": "肥鱼采石与阿吉备炭并行",
    "pot43": "先留首锅石料再垒火坑",
    "food43": "营地饿急可就近接肉",
    "pit42": "锅和石火坑合算缺石",
    "mine42": "缺石优先找矿再捡石",
    "coal42": "收炭后先复查再补种",
    "bank41a": "复活后可备镐探矿",
    "fire41a": "缺柴提前做斧砍树",
    "coal41a": "按路程安排收炭",
    "bank312": "看出蛙倒计时短等",
    "way312": "觅食绕路也计路程",
    "ore311": "吃完就能带镐找金",
    "dist311": "按饱食和路程选矿点",
    "bank310": "优先走完可达的连塘路线",
    "dusk310": "临近日落顺路找肉",
    "frog39": "靠岸到位就重新瞄准",
    "stuck39": "受阻时可接战近处青蛙",
    "bank38": "有余粮优先探连塘",
    "fuel38": "远探前就近补柴",
    "coal38": "白天点树也记收炭路",
    "meal37": "同营靠近再分余粮",
    "fuel37": "临时火边就近备柴",
    "shore37": "趁天亮提前转塘",
    "bank36": "带足柴草分段探连塘",
    "axe36": "种树受阻可先备炭",
    "log35": "木堆消失就近换目标",
    "coal35": "黄昏短途折返收炭",
    "counter34": "青蛙追身接续反击",
    "minescout": "肥鱼远处优先探鸟巢",
    "newtorch": "阿吉补草换火把",
    "dawnchar": "清晨探林提前起锅",
    "birdpair": "肥鱼猎鸟小妮接应",
    "fieldack": "野炊后接着找肉",
    "nearcoal": "顺路备炭保留防火距离",
    "dusksnack": "留好火把趁黄昏找肉",
    "retool": "换好工具接着采集",
    "quickfruit": "进食卡住就近补摘",
    "bankmeal": "饿时分段探连片池塘",
    "nobait": "断粮时不投石诱鼹鼠",
    "gold": "备好镐和柴就能往外探金",
    "pond": "相邻池塘分开算刷新时间",
    "rabbit": "只顺路抓兔，不再远追",
    "camera": "轮播按固定间隔切换",
    "awake": "读档时提前唤醒远处队友",
    "release": "未入队的伙伴恢复休眠",
    "frogmark": "标出队友刚见过蛙的岸边",
    "closein": "持镐靠近后再确认猎物",
    "counter": "近身被蛙追时可持镐反击",
    "mole": "不再跑远路找鼹鼠洞",
}


def round_fixes(cfg, day):
    packet = cfg.get("patch") or {}
    if (
        not isinstance(packet, dict)
        or packet.get("day") != day
        or packet.get("start") != cfg["start"]
        or packet.get("run") != cfg["run"]
    ):
        return []
    keys = packet.get("items")
    if not isinstance(keys, list):
        return []
    return list(
        dict.fromkeys(
            fix_labels[k] for k in keys if isinstance(k, str) and k in fix_labels
        )
    )[:3]


def fire_count(con, start, world):
    fires = set()
    for actor, action, raw in con.execute(
        """SELECT actor, action, detail FROM events
           WHERE world=? AND id>=? AND kind='action_result'
           AND action IS NOT NULL AND detail LIKE '%tree_ignited%'""",
        (world, start),
    ):
        receipt = json.loads(raw)
        if (actor in ("buddy1", "buddy2", "buddy3", "buddy4")
                and receipt.get("status") == "completed" and receipt.get("reason") == "tree_ignited"):
            fires.add((actor, action))
    return len(fires)


def daily_progress(con, start, recent, day, world, *, solo=False):
    if day not in (1, 2, 4, 6, 9):
        return []
    seen = set()
    for actor, raw, receipt in con.execute(
        """
        SELECT q.actor,q.detail,r.detail FROM events q JOIN events r
        ON r.action=q.action AND r.actor=q.actor AND r.world=q.world
        WHERE q.world=? AND q.id>=? AND r.id>q.id AND q.kind='action_queued'
        AND r.kind='action_result' AND q.detail LIKE '%"place"%'
        AND r.detail LIKE '%new_structure_observed%'
    """,
        (world, start),
    ):
        if actor not in ("buddy1", "buddy2", "buddy3", "buddy4"):
            continue
        act = json.loads(raw)
        result = json.loads(receipt)
        if (act.get("op") == "place" and result.get("reason") == "new_structure_observed"
                and result.get("status", "completed") == "completed"):
            seen.add((act.get("args") or {}).get("recipe_id"))
    bags = []
    for slot in ((1,) if solo else names):
        item = recent.get(("buddy" + str(slot), "observed_board"))
        if not item:
            return []
        bags.append({} if item[0].get("dead") else item[0].get("inventory") or {})

    def total(k):
        return sum(int(bag.get(k, 0)) for bag in bags)

    pot = "cookpot" in seen
    pit = "firepit" in seen
    def built(label, prefab):
        done = prefab in seen
        return [label, "已建好" if done else "待建", done]

    if day == 1:
        fires = fire_count(con, start, world)
        gold = any((json.loads(raw).get("inventory") or {}).get("goldnugget", 0) > 0
                   for raw, in con.execute(
                       """SELECT detail FROM events WHERE world=? AND id>=? AND kind='observed_board'
                          AND actor IN ('buddy1','buddy2','buddy3','buddy4') AND detail LIKE '%goldnugget%'""",
                       (world, start)))
        return [
            ["探矿拿金", "已拿到金子" if gold else "未见金子入包", gold],
            built("建一本", "researchlab"),
            ["成功点树", f"{fires} 次", bool(fires)],
            ["随身木炭", "已用于锅" if pot else f"{total('charcoal')}/6 块", pot or total("charcoal") >= 6],
        ]
    if day == 6:
        return [built("建二本", "researchlab2")]
    if day == 9:
        return [built("搭帐篷", "tent")]
    stone = total("rocks") + 3 * min(total("cutstone"), 0 if pot else 3)
    if day == 2:
        return [
            ["第一口锅", "已架好" if pot else "备料中", pot],
            ["随身木炭", "已用六块" if pot else f"{total('charcoal')}/6 块", pot or total("charcoal") >= 6],
        ]
    used = 9 * pot + 12 * pit
    return [
        ["第一口锅", "已架好" if pot else "备料中", pot],
        [
            "木炭",
            "已用六块" if pot else str(total("charcoal")) + "/6",
            pot or total("charcoal") >= 6,
        ],
        ["锅和火坑 · 折石", str(stone + used) + "/21", stone + used >= 21],
    ]


def action_goal(board, action):
    """Only label evidence attached to this action. No role-based guesses."""
    op = action.get("op")
    if op == "ignite_tree":
        return "起锅备炭"
    if op == "pond_fish":
        return "钓鱼补肉"
    if op == "eat":
        return "补给"
    task_id = action.get("_task")
    tasks = {t["id"]: t for t in board.get("tasks") or () if t.get("id")}
    task = tasks.get(task_id, {})
    target = task.get("target") or {}
    products = {"researchlab":"建一本", "researchlab2":"建二本", "cookpot":"起锅",
                "firepit":"石火坑", "tent":"建帐篷", "spear_wathgrithr":"做战矛",
                "charcoal":"起锅备炭", "seeds":"备种", "torch":"照明", "pickaxe":"探矿"}
    direct = {"一本建设":"建一本","建家短采":"建家补料","单鸟狩猎":"猎大肉","猎取蛙腿":"狩猎","拾取猎获":"收猎物",
              "外出找猎场":"找肉","核实猎场":"找肉","个人照明":"照明","备好火把":"照明",
              "备火把材料":"照明","首金协作":"探矿","矿区连采":"采矿","农田取水":"种植","补野炊材料":"做饭"}
    if task.get("activity")=="分区移栽" or str(target.get("prefab") or "").startswith("dug_"):
        return "移栽施肥" if target.get("type")=="fertilize" else "营地移栽"
    if task.get("activity") in direct:
        return direct[task["activity"]]
    for t in tasks.values():
        if task_id and task_id in (t.get("depends_on") or ()) and t.get("status") in ("ready","scheduled","blocked"):
            goal=t.get("target") or {}
            name=goal.get("recipe_id") or goal.get("prefab")
            if name in products and (goal.get("recipe_id") or goal.get("type")=="structure"):
                return products[name]
    if target.get("type") in ("farm_plot","plant","harvest","fertilize"):
        return "种植"
    item = target.get("recipe_id") or target.get("prefab") or (action.get("args") or {}).get("recipe_id")
    if task.get("activity")=="护卫备战":
        return products.get(item, "探矿备战")
    return products.get(item, "")


def round_config():
    return json.loads((root / "live_round.json").read_text("utf-8-sig"))


def portrait_state(cfg):
    host = cfg.get("host")
    if not isinstance(host, str) or host not in portraits:
        host = "wickerbottom"
    idle, coding, label = portraits[host]
    return dict(
        portrait=(assets / idle[1:]).is_file(),
        portrait_idle=idle,
        portrait_coding=coding,
        host_label=label,
    )


def preview_state(sample):
    try:
        cfg = round_config()
    except (OSError, ValueError):
        cfg = {}
    return {**sample, **portrait_state(cfg if isinstance(cfg, dict) else {})}


def state(*, require_paused=False):
    cfg = round_config()
    solo = cfg.get("solo") is True and cfg.get("host") == "wendy"
    start = int(cfg["start"])
    world = cfg["world"]
    session = cfg["session"]
    if not world or not session or start < 1:
        return {}
    save = max(
        saves.glob("**/Cluster_*/Master/server_log.txt"),
        key=lambda p: p.stat().st_mtime,
    )
    if save.parent.parent.name != cfg["cluster"]:
        return {}
    meta = max(
        (save.parent / "save/session").glob("*/*.meta"), key=lambda p: p.stat().st_mtime
    )
    if meta.parent.name != session:
        return {}
    snapshot = meta.read_text("utf8", errors="ignore")
    match = re.search(r"cycles\s*=\s*(\d+)", snapshot)
    # The initial dawn snapshot omits zero-valued clock and season fields.
    if not match and not re.search(r"clock\s*=\s*\{\s*\}", snapshot):
        return {}
    day = 1 + int(match.group(1)) if match else 1
    with save.open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - 131072))
        states = re.findall(
            rb"Server (Paused|Unpaused|Autopaused|Unautopaused)|Received world (rollback)", f.read()
        )
    paused = bool(states and states[-1][0] in (b"Paused", b"Autopaused"))
    if require_paused and not paused:
        return {}
    con = sqlite3.connect(
        (repo / "decision_history/decisions.sqlite3").as_uri() + "?mode=ro",
        uri=True,
        timeout=0.25,
    )
    try:
        rs = con.execute(
            'select actor,kind,detail,utc,task from events where id>=? and world=? and kind in ("observed_board","action_queued","action_result") order by id desc limit 1800',
            (start, world),
        )
        recent = {}
        for a, k, d, t, task in rs:
            if solo and a != "buddy1":
                continue
            if a not in ("buddy1", "buddy2", "buddy3", "buddy4"):
                continue
            if (a, k) not in recent:
                info = json.loads(d)
                if k == "action_queued":
                    info["_task"] = task
                recent[a, k] = (info, t)
            if len(recent) == 12:
                break
        today = daily_progress(con, start, recent, day, world, solo=solo)
    finally:
        con.close()
    if solo:
        today.insert(0, ["温蒂单人挑战", f"第 {day} / 40 天", day == 40 and cfg["phase"] == "pass"])
    if solo and cfg["phase"] == "ready" and ("buddy1", "observed_board") not in recent:
        return dict(day=day, run=int(cfg["run"]), phase="准备中",
                    rows=[["肥鱼", "等待入场", None]], vitals={}, objectives={},
                    goal=solo_goal(day), challenge=40, today=today, fixes=[], **portrait_state(cfg))
    if not recent:
        return {}
    rows = []
    vitals = {}
    objectives = {}
    for i, n in names.items():
        if solo and i != 1:
            continue
        slot = "buddy" + str(i)
        if cfg.get("observed_only") and (slot, "observed_board") not in recent:
            continue
        board, _ = recent.get((slot, "observed_board"), ({}, None))
        action, t = recent.get((slot, "action_queued"), ({}, None))
        result, rt = recent.get((slot, "action_result"), ({}, None))
        op = action.get("op")
        args = action.get("args") or {}
        p = args.get("prefab") or args.get("recipe_id")
        label = actions.get(op, "整备中")
        if op in ("collect", "work") and not p and action.get("_task"):
            target = next((v.get("target") or {} for v in board.get("tasks") or ()
                           if v.get("id") == action["_task"]), {})
            goal_item = target.get("prefab")
            if op == "work":
                label = {"charcoal":"砍焦树","log":"砍树","rocks":"采石","goldnugget":"挖金矿",
                         "flint":"敲矿石"}.get(goal_item, label)
            elif goal_item in items and not target.get("recipe_id"):
                label = "采集" + items[goal_item]
        if op == "search" and set(args.get("products") or ()) >= {"flint","goldnugget"}:
            label = "探矿"
        if op == "search" and len(args.get("products", [])) == 1:
            p = args["products"][0]
            if p in items:
                label = "找"
        if p in items and op in ("search", "craft", "place", "collect", "eat"):
            label += items[p]
        if result.get("status") == "failed" and rt and t and rt >= t:
            label = "调整计划"
        if (
            not paused
            and t
            and (datetime.now(timezone.utc) - datetime.fromisoformat(t)).total_seconds()
            > 40
        ):
            label = "等待新动向"
        if board.get("dead"):
            label = "等待复活"
        if label not in ("等待复活","等待新动向","调整计划","整备中"):
            goal_label = action_goal(board, action)
            if goal_label and goal_label != label:
                objectives[n] = goal_label
        hunger = board.get("hunger")
        vitals[n] = {
            key: round(board[key]) if isinstance(board.get(key), (int, float)) else None
            for key in ("health", "sanity")
        }
        rows.append(
            [n, label, round(hunger) if isinstance(hunger, (int, float)) else None]
        )
    phase = {
        "review": "复盘中",
        "retry": "未通过 · 重跑",
        "pass": "已通过",
        "live": "进行中",
    }.get(cfg["phase"], "进行中")
    if phase == "进行中" and paused:
        phase = "暂停中"
    if phase == "复盘中" and not paused:
        phase = "进行中"
    goal = cfg["goal"]
    if cfg.get("daily_plan") and cfg["phase"] in ("live", "ready"):
        goal = solo_goal(day) if solo else daily_goals.get(day, goal)
    return dict(
        today=today,
        challenge=40 if solo else None,
        day=day,
        run=int(cfg["run"]),
        phase=phase,
        rows=rows,
        objectives=objectives,
        vitals=vitals,
        goal=goal[:18],
        fixes=round_fixes(cfg, day),
        **portrait_state(cfg),
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self.send_error(403)
        url = self.path.split("?", 1)[0]
        if self.server.server_port == 18964 and url != "/state":
            return self.send_error(404)
        try:
            if url in ("/", "/board.html"):
                mime = "text/html; charset=utf-8"
                data = (root / "board.html").read_bytes()
            elif url == "/state":
                mime = "application/json"
                sample = getattr(self.server, "preview", None)
                data = json.dumps(preview_state(sample) if sample else state()).encode()
            elif url in portrait_paths:
                mime = "image/png"
                data = (assets / url[1:]).read_bytes()
            else:
                return self.send_error(404)
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            return self.send_error(503)
        self.send_response(200)
        if self.server.server_port == 18964:
            self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:18963")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--progress-only", action="store_true", help="仅在 18964 提供状态"
    )
    parser.add_argument(
        "--preview", action="store_true", help="仅显示示例数据，不读取存档"
    )
    args = parser.parse_args()
    port = 18964 if args.progress_only else 18963
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        if args.preview:
            server.preview = {
                "day": 4,
                "run": 1,
                "phase": "复盘中",
                "goal": "正在改代码… · 示例预览",
                "vitals": {name: {"health": 110, "sanity": 95} for name in names.values()},
                "fixes": [fix_labels["twig45"], fix_labels["rock45"]],
                "rows": [
                    ["小克", "种植", 76],
                    ["肥鱼", "采集", 90],
                    ["阿吉", "点树制炭", 63],
                    ["小妮", "狩猎", 26],
                ],
                "today": [
                    ["第一口锅", "备料中", False],
                    ["木炭", "6/6", True],
                    ["锅和火坑 · 折石", "14/21", False],
                ],
            }
        server.serve_forever()
