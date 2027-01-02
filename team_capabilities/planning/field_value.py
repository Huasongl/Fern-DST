"""Food and material estimates shared by autonomous roles of any party size."""
import math

from team_capabilities.combat.buddy_hunts import dist, point, pond_trip_cost
from team_capabilities.perception.buddy_household import _qty, _valid
from team_capabilities.planning.recovery import (
    HELMETS, WEAPONS, combat_kit, health_options, reserve_options, recovery_options,
)
from team_capabilities.planning.solo_build import _free_rations, unreserved_stock


def sanity_options(obs, tasks, *, rations=None, free=None, equipment=None):
    """Estimate lit surface drain and observable alternatives, without scheduling actions."""

    actor = obs.get("buddy") or {}
    now, cap = actor.get("sanity"), actor.get("sanity_max")
    if not (_valid(now) and _valid(cap) and 0 <= now <= cap and cap > 0):
        return
    role = actor.get("prefab")
    if free is None:
        free = unreserved_stock(obs, tasks)
    info = {"当前百分比": round(100 * now / cap, 1)}
    world = obs.get("world") or {}
    durations = world.get("phase_duration_seconds") or {}
    phase, left = world.get("phase"), world.get("seconds_until_next_phase")
    # Base game light drain is 5/min even in a lit camp. Do not project a
    # fixed nightly loss from the day number or count elapsed dusk twice.
    phases = {"day": ("dusk", "night"), "dusk": ("night",), "night": ()}
    if phase in phases and not (world.get("is_cave") or world.get("iscave")):
        seconds = [durations.get(p) for p in phases[phase]]
        if phase != "day":
            seconds.append(left)
        if all(_valid(t) and t >= 0 for t in seconds):
            loss = sum(seconds) * 5 / 60 * (.75 if role == "wendy" else 1)
            info["至天亮地表有光基础消耗"] = round(loss, 1)
            info["说明"] = "未计装备、光环、战斗和额外修正，结合今日实际变化取舍。"
    if isinstance(obs.get("foods"), list):
        food = (rations or _free_rations(obs, tasks))["即食回理智"]
        if food:
            info["未预留即食"] = food
    flowers = [p["distance"] for p in obs.get("nearby") or () if p.get("prefab") == "flower"
               and p.get("kind") == "pick" and p.get("can_take") and p.get("product") == "petals"
               and _valid(p.get("distance")) and p["distance"] >= 0]
    if flowers:
        info["可摘普通花"] = dict(株数=len(flowers), 最近距离=round(min(flowers), 1), 每朵理智=5)
    if role == "wickerbottom":
        info["角色提醒"] = "不能靠睡眠恢复。比较顺路采花、近火烤菇和恢复餐，留出读书代价。"
        caps = (obs.get("library") or {}).get("fresh_caps") or {}
        if (not obs.get("is_self") and isinstance(caps, dict) and _valid(actor.get("health"))
                and actor["health"] > 30 and "eat" in (obs.get("capabilities") or ())):
            carried = free
            choices = {p + "_cooked": dict(理智=san, 生命=hp) for p, san, hp in
                       (("green_cap", 15, -1), ("blue_cap", 10, -3)) if caps.get(p) and carried.get(p)}
            if choices:
                info["新鲜菇需近火不充饥"] = choices
    recovery_options(obs, info, free, equipment or combat_kit(obs))
    return info


def _nearest(notes, pos, kind):
    candidates = [p for p in notes if p.get("prefab") == kind and point(p) and not p.get("depleted")]
    if not candidates:
        return
    p = min(candidates, key=lambda site: dist(pos, site))
    return {k: p[k] for k in ("prefab", "x", "z", "seen_day", "resources") if k in p}


def _pond_budget(obs, marks, pos, home):
    # A sighting is neither a catch nor a guarantee of respawn. Price only
    # the short local circuit, and keep the unprocessed baseline separate.
    ponds = [m for m in marks if m.get("kind") == "pond" and point(m)
             and not any(m.get(k) for k in ("frog_recheck_days", "frozen", "unsafe", "depleted"))]
    hint={"收益参考":"单条烤蛙腿12.5只抵80秒。专程巡塘可比较相邻两三塘、约六条抵一天的机会；少量只顺路救急或有配菜再考虑，不追进蛙群。"}
    if not ponds:
        hint["取舍"] = "无可复查的活跃池塘，空塘或历史记录不计口粮。"
        return hint
    if not point(pos) or not point(home):
        return hint
    near = min(ponds, key=lambda p: dist(pos,p))
    sites={(p["x"],p["z"]) for p in ponds if dist(p,near)<=24}
    seen={e["guid"] for e in obs.get("enemies") or () if e.get("prefab")=="frog"
          and type(e.get("guid")) is int and e.get("health",0)>0 and dist(e,near)<=24}
    cost, extra = pond_trip_cost(pos, near, home)
    hint.update({"评估点": {k: near[k] for k in ("x","z")},
                 "近塘周边已知池塘数":len(sites),"现场可见蛙数":len(seen),
                 "单塘往返加20秒估耗":round(cost,1),"只获一条烤食估净增":round(12.5-cost,1),
                 "比直返多耗":round(extra,1), "绕路至少回本条数":math.ceil(extra/12.5),
                 "若收两条烤食整趟净增":round(25-cost,1)})
    hunger = (obs.get("buddy") or {}).get("hunger")
    if isinstance(hunger, (float, int)):
        hint["空返估余饱食"] = round(hunger-cost, 1)
    if hint.get("空返估余饱食", 1) <= 0:
        hint["取舍"] = "空手返程可能断粮，先接眼前一餐、备路粮，别用预期猎物抵路费。"
    elif extra >= 12.5 and len(seen) <= 1:
        hint["取舍"] = "一条烤腿抵不了绕路和处理时间。先比较可达蛛巢的肉和丝、矿区的大肉和金石，或顺路补给。"
    elif len(seen) < 2:
        hint["取舍"] = "未见成批猎物，顺路可救急。缺配菜或回锅受阻时按烤食算，另扣追击和等待。"
    else:
        hint["取舍"] = "有多只目击，仍要分开引、留退路。只按实际捡到的腿和能用的锅料计算收获。"
    return hint


def _field_value(obs, hh, notes, pos, home, hunger):
    """Show alternatives, not commands. Price a failed trip as well as a harvest."""
    bag = obs["buddy"].get("inventory") or {}
    stock = hh.get("available") if hh.get("complete") else None
    inventory = stock if isinstance(stock, dict) else bag
    result = {}
    for name, kind, work, value in (
        ("牛群", "beefalo", 90, "普通成年牛4大肉、3牛毛，角约33%。牛帽需8毛1角；核实牛铃权限、无主和可引离，勿冲群。"),
        ("矿区", "tallbirdnest", 60, "高脚鸟2大肉。带镐另采金石冰，蛋要确认守卫和退路。"),
        ("蛛巢", "spiderden", 40, "普通蜘蛛每只随机一项，怪物肉约50%、蛛丝和腺体各约25%。有空锅和配菜再计肉丸，丝可做帐篷或捕鸟器，避触手。"),
        ("野蜂巢", "beehive", 45, "普通蜂巢拆后一次收3蜜1蜂巢块，保留蜂源。蜂箱还需二本、2木板和4活蜂。春季防红蜂，勿靠近杀人蜂巢。"),
        ("蜂箱", "beebox", 15, "自家蜂箱反复采蜜，先核实产量、季节和蜂群，不拆。"),
    ):
        site = _nearest(notes, pos, kind)
        if not site:
            continue
        leg = dist(pos, site)
        seconds = (leg + dist(site, home))/3 + work
        cost = seconds*75/480
        plan = result[name] = {"复查点": site, "空返估余饱食": round(hunger-cost, 1),
                               "含返程估秒": round(seconds), "潜在收获": value}
        if kind in ("beefalo", "tallbirdnest"):
            count = 4 if kind == "beefalo" else 2
            plan["若猎成全烤净饱食"] = round(25*count-cost, 1)
            plan["到达预计剩余"] = round(hunger-leg/3*75/480, 1)
            plan["随身够搭营火材料"] = _qty(bag.get("log"))>=2 and _qty(bag.get("cutgrass"))>=3
            plan["若另有足量冰和空锅做肉丸估净增"] = round(count*62.5-(seconds+15*count)*75/480, 1)
            plan["需另备冰"] = count*3
        if kind == "beefalo":
            plan["牛帽尚缺"] = {"牛毛": max(0, 8-_qty(inventory.get("beefalowool"))),
                              "角": max(0, 1-_qty(inventory.get("horn")))}
            plan["随身有牛铃"] = bool((obs.get("beefalo_hunt") or {}).get("bell_guid"))
    if result:
        result["估算范围"] = ("全队可用随身材料" if inventory is stock else "个人随身材料") + "，按每秒3格估往返和现场时间，绕路、等锅和受伤另计。地标仅供复查。"
    return result


def _hound_preparation(obs, held):
    """Only count personal gear. A remembered chest or a teammate is not a loadout."""
    bag = obs["buddy"]["inventory"]
    advice = {}
    if not held & WEAPONS:
        need = {"twigs": 2, "flint": 1}
        if not _qty(bag.get("rope")):
            need["cutgrass"] = 3
        advice["长矛随身缺料"] = {p: n - _qty(bag.get(p)) for p, n in need.items() if _qty(bag.get(p)) < n}
        advice["武器"] = "安全时可先在一本旁核对长矛配方，缺绳可用3草搓。保留照明材料，不用等金子。"
    if not held & HELMETS:
        advice["头盔"] = "可选猪皮帽或请女武神有余料时做战盔，先核对耐久。"
    if advice:
        advice["时机"] = "出门前优先随身备战，未确认的箱存不算现货。遭追时先避险，不临阵找料。"
    return advice


def personal_options(row, slot):
    """Advisory comparisons only. Never submit, cancel or change a task."""
    from team_capabilities.perception.buddy_household import personal_food, transfer_busy
    obs = row.get("observation") or {}
    b = obs.get("buddy") or {}
    if not obs.get("bound") or b.get("dead") or row.get("paused"):
        return
    budget = personal_food(obs)
    if not budget:
        return

    tasks = (row.get("current_task_board") or {}).get("tasks") or ()
    free = unreserved_stock(obs, tasks)
    equipment = combat_kit(obs)
    rations = None
    if isinstance(obs.get("foods"), list):
        rations = _free_rations(obs, tasks, free=free)
        budget["ready"] = rations["可补饱食"]
        budget["total"] = budget["hunger"] + budget["ready"]
    out = {"当前饱食": budget["hunger"], "可直接吃的安全库存折合饱食": budget.get("ready", "未知"),
           "日常消耗参考": "按75/天估算，角色修正和额外消耗另计。先看能否撑到第一餐、空返损耗、空锅和配菜，再看补哪些物资。"}
    out["按基础消耗空腹前秒数"] = int(budget["hunger"] * 480 / 75)
    if "total" in budget and budget["total"] < 75:
        out["下一餐缺口"] = {
            "补足一昼夜还需": round(75-budget["total"], 1),
            "假设另获一份肉丸后余缺": round(budget["total"]+62.5-75, 1),
            "取舍": "先保证首餐能赶上，再留自己的下一份。缺配菜时可就地加工，空锅或队友承诺不算到手。"}
    if hp := health_options(obs, free):
        out["回血参考"] = hp
    out["备用战具"] = reserve_options(obs, equipment)
    hh = row.get("household") or {}
    if any(b.get("inventory", {}).get(p) for p in ("meat","froglegs","smallmeat","drumstick","pondfish","fishmeat_small")):
        out["补餐路线"] = ("去锅边优先直访已知锅或火坑。跟随房主前先核对房主是否在营地，"
                         "路上看离目标是否更近。野火选址失败后换安全位置或用近火，"
                         "先确认吃到再安排下一程。")
    if row.get("_avoid_blind_search"):
        out["搜食参考"] = "看实际入包量和回程消耗。连续空搜可换食源，有新线索仍可自行指定搜索。"
    if row.get("_optional_transfer"):
        out["有余力时可选"] = {"候选": row["_optional_transfer"], "取舍": "若影响当前目标可略过，先核实距离和对方状态。"}
    if hh.get("transfers") and not transfer_busy(hh, slot):
        out["交接"] = "队友交接中，可以继续本职。"
    pos = b.get("position")
    home = (obs.get("places") or {}).get("home") or row.get("camp_portal")
    if point(pos) and point(home):
        out["回营直线距离"] = round(dist(pos, home), 1)
        w = obs.get("world") or {}
        left = w.get("seconds_until_next_phase")
        if "下一餐缺口" in out:
            # A full inventory doesn't buy clock time until the character actually eats.
            seconds = out["按基础消耗空腹前秒数"]
            slack = seconds - dist(pos, home)/3 - 20
            out["下一餐缺口"]["直返加20秒备餐后距断粮秒"] = round(slack, 1)
            if slack < 40:
                out["下一餐缺口"]["就地选择"] = ("返营再做饭余量偏小，先看自己的现食、安全近火与脚边掉落。"
                                               "若有追击先拉开，避免带着食物等锅或追人。")
        if w.get("phase")=="dusk" and _valid(left):
            back = dist(pos,home)/3 + 20
            food_time = budget.get("total",budget["hunger"])*480/75
            out["黄昏再出发"] = {
                "直返并整备估秒":round(back,1), "入夜前剩秒":round(left,1),
                "比直返可多用秒":round(min(left,food_time-40)-back,1),
                "取舍":"另留40秒口粮余量。火把只算照明。比较多跑的时间、现场处理、能吃到的净收益和副产物。"
                      "无余量优先营地附近能确认的食物、做饭或备光，远处旧猎场可留到清晨。"}
    pending = []
    for task in tasks:
        estimate = task.get("route_review")
        if task.get("blocked_reason") in ("outbound_route_review","repeated_enemy_targeting") and estimate:
            pending.append({"任务": task["id"], "含返营估秒": estimate["seconds"],
                            "入夜前剩秒": estimate["light_seconds"], "随身一餐": estimate["snack"],
                            "吃这一餐后空返预计饱食": estimate["remaining"]})
            if "extra_hunger" in estimate:
                pending[-1].update({"比直返多耗饱食":estimate["extra_hunger"],
                                    "入夜前余秒":estimate["time_margin"],"近期遇险次数":estimate["encounters"]})
    if pending:
        out["恢复远行前复核"] = pending
        out["取舍"] = ("先比较就地吃、直返火坑和继续外出。预期掉落不抵路粮，见过巢不代表有猎物。"
                     "预计赶不回或空返将断粮，优先撤下旧任务。补足口粮或确认更短路线后再考虑重提。")
    if any(t.get("blocked_reason")=="repeated_enemy_targeting" for t in tasks):
        out["换目标"] = "走到中间路点不算脱险。同一目标附近反复被追，先撤掉该任务，改选另一片安全食源、就近加工或绕行回营。不要换个编号再冲原地。"
    if any(t.get("blocked_reason") == "search_budget_exhausted" for t in tasks):
        out["空搜复核"] = "这趟搜索已用完预算。比较已知食源、就地加工和返营；无新线索时避免换编号继续空搜。"
    notes = ((row.get("current_task_board") or {}).get("world_map") or {}).get("field_notes") or ()
    if point(pos) and point(home):
        trips = _field_value(obs, hh, notes, pos, home, budget["hunger"])
        if trips:
            out["食物与物资联程参考"] = trips
            if "矿区" in trips:
                out["矿区成本"] = {"不吃路粮预计剩余": trips["矿区"]["空返估余饱食"]}
    if row.get("_day_balance"):
        out["相对今日首次观测变化"] = row["_day_balance"]
    if sanity := sanity_options(obs, tasks, rations=rations, free=free, equipment=equipment):
        out["理智收支参考"] = sanity
    if "total" in budget:
        out["一昼夜基础消耗后余缺"] = round(budget["total"]-75, 1)
    enemies = obs.get("enemies") or ()
    if (any(e.get("prefab") == "bee" for e in enemies)
            or any(n.get("prefab") in ("beehive", "beebox") and not n.get("depleted") for n in notes)):
        out["蜂蜜"] = "普通蜂仅约1/6掉蜜，落单可顺路评估，防群攻，造蜂箱需留活蜂。2蜜配2叶肉可做果冻沙拉回50理智。"
    dogs = [e for e in enemies if e.get("prefab") in ("hound", "icehound", "firehound", "mutatedhound")
            and e.get("health", 1) != 0]
    world_day = (obs.get("world") or {}).get("day")
    if dogs or _qty(world_day) >= 4 or (obs.get("recipes") or {}).get("spear"):
        if prep := _hound_preparation(obs, equipment[0]):
            out["防犬准备"] = prep
    if dogs:
        out["猎犬"] = {"可见数": len(dogs), "正追自己": sum(bool(e.get("targeting_buddy")) for e in dogs),
                     "取舍": "群犬先拉到同侧空地，留退路，短闪后集中打近敌。三只需高血、强武器和足耐久头盔，更多时优先分散犬群或借掩护。火犬远离家和易燃物，冰犬防连冻。"}
    role = b.get("prefab")
    memory = (row.get("current_task_board") or {}).get("search_memory") or {}
    if memory.get("pursuit_landings"):
        out["追击受阻点"] = memory["pursuit_landings"]
        out["绕行参考"] = "换任务仍需避开近期受阻点。优先侧绕或就地加工，别改个目标名再走回原处。"
    # A clipped hunting report may omit known ponds. An explicit cooldown
    # in the live report takes precedence over the map's earlier sighting.
    marks = list(hh.get("hunt_marks") or ())
    known = [m for m in marks if m.get("kind") == "pond"]
    for n in notes:
        if n.get("prefab") == "pond" and point(n) and not any(dist(n, m) < 1 for m in known):
            marks.append(dict(n, kind="pond"))
    if any(m.get("kind") in ("pond", "frog") for m in marks):
        out["巡塘估算"] = _pond_budget(obs, marks, pos, home)
    elif role == "wathgrithr":
        out["搜猎参考"] = "单条烤蛙腿只抵80秒，未确认成群猎物或可下锅前，优先顺路取食，比较产肉兼备冬的路线。"
    if role == "wathgrithr":
        out["备选"] = "低理智时兔子未必掉肉，可比较其他落单猎物与现成掉落。空陷阱可等看到有收获再回访。低血先脱险。带了生料可比较就地烤、回锅和继续取肉，避免空返。"
    elif role == "wendy":
        out["备选"] = "姐姐可用时可在安全外围取怪物肉和丝。没遇到目标，短搜后可换近处食物，别让送餐耗尽自己口粮。"
    elif role == "wickerbottom":
        out["备选"] = "可优先续上农田照料和厨房。先核对背包及地面，原掉落无效时换新的可达目标，适合顺路存取。"
    return out
