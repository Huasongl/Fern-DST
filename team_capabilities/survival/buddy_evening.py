"""Survival policy shared by the built-in planner, external mailboxes and local reflexes."""
import math
import re

from team_capabilities.camp.buddy_foundation import survival_goal, _distance
from team_capabilities.perception.buddy_household import CLOSED, _valid, _threat, _qty, team_world
from team_capabilities.camp.buddy_camp import materials

LIGHTS={"torch","lantern","minerhat","lighter","molehat"}
DUSK_NIGHT_PREP_SECONDS=20
OFFER=re.compile(r"(?:我(?:来|会|马上|现在|等下|一会儿?)?(?:给你们?(?!取名|取个名|起名|起个名)|来送|送你|拿给|喂你)|等我(?:给|送|拿|带|喂)|等玩家(?:给|送|投喂)|wait for (?:me|player) to (?:give|bring|feed))",re.I)


def sleep_need(b):
    cap=b.get("health_cap") or b.get("health_max")
    hp=b.get("health")
    sanity=b.get("sanity")
    maximum=b.get("sanity_max")
    life=max(0,cap-hp) if _valid(cap) and _valid(hp) and cap>0 else 0
    mind=max(0,maximum-sanity) if _valid(maximum) and _valid(sanity) and maximum>0 else 0
    if life<10 and mind<15:return 0,0
    score=max(life/cap if life else 0,mind/maximum if mind else 0)
    return score,max(5,min(35,math.ceil(max(life,mind))))


def ready_to_sleep(row,slot):
    """The same eligibility check at allocation and dispatch; don't reserve an unusable bed."""
    from team_capabilities.execution.buddy_forage import lit_here
    from team_capabilities.camp.buddy_foundation import site_threat
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    w=o.get("world") or {}
    hh=row.get("household") or {}
    own=(hh.get("members") or {}).get(slot) or {}
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    if (row.get("_rest_done") or row.get("paused") or not row.get("ready") or row.get("active_task_id")
            or (o.get("action") or {}).get("status")=="running"
            or not spectator(row) or not survival_goal(row) or (row.get("interaction") or {}).get("instruction")
            or not o.get("bound") or b.get("prefab") in (None,"wickerbottom") or b.get("dead")
            or "sleep_in_tent" not in (o.get("capabilities") or ())
            or not own.get("verified") or own.get("jobs") or not w.get("world_id")
            or hh.get("world_id")!=w["world_id"] or _distance(b.get("position"),home)>10
            or w.get("phase") not in ("dusk","night") or not _valid(w.get("seconds_until_next_phase"))
            or w["seconds_until_next_phase"]<15 or (w["phase"]=="night" and not lit_here(o))
            or b.get("freezing") or b.get("overheating") or o.get("escape") or site_threat(o)
            or (o.get("perception") or {}).get("hazards")
            or not _valid(b.get("health")) or b["health"]<=0
            or not _valid(b.get("health_max")) or b["health_max"]<=0
            or not _valid(b.get("hunger")) or not _valid(b.get("hunger_max")) or b["hunger_max"]<=0
            or b["hunger"]<max(20,.60*b["hunger_max"])):return False
    # A pending gift must settle at both ends, not lock the entire household.
    return not any(slot in (t.get("sender"),t.get("recipient")) for t in hh.get("transfers") or ())


def tent_assignments(rows,cfg):
    """Recompute from current world facts; never persist a GUID into another world."""
    from team_capabilities.runtime.buddy_config import restricted_actions_for
    if not team_world(r.get("observation") or {} for r in rows.values()):return {}
    tents,eligible,assigned={},[],{}
    occupied=set()
    members=[]
    for slot,row in sorted(rows.items()):
        o=row.get("observation") or {}
        b=o.get("buddy") or {}
        w=o.get("world") or {}
        if w.get("phase") not in ("dusk","night"):continue
        jobs=(row.get("current_task_board") or {}).get("tasks") or []
        busy=False
        tried=set()
        for t in jobs:
            goal=t.get("target") or {}
            if (goal.get("type")=="sleep_in_tent" and t.get("status") in ("failed","blocked","expired")
                    and type(goal.get("target_guid")) is int):
                tried.add(goal["target_guid"])
            if t.get("status") in CLOSED:continue
            busy=True
            if goal.get("type")=="sleep_in_tent":
                if type(goal.get("target_guid"))!=int or goal["target_guid"]<=0:return {}
                occupied.add(goal["target_guid"])
                assigned[slot]=goal["target_guid"]
        action=o.get("action") or {}
        if action.get("op")=="sleep_in_tent" and action.get("status")=="running" and slot not in assigned:
            # Lua reports the live operation without its bed GUID. Wait for
            # the board rather than sending a second sleeper into that tent.
            return {}
        if (b.get("prefab")=="wickerbottom" or b.get("dead") or o.get("is_self") or row.get("is_self")
                or "sleep_in_tent" not in (o.get("capabilities") or ())
                or "sleep_in_tent" in restricted_actions_for(slot,cfg) or not spectator(row)
                or not survival_goal(row) or not o.get("bound")):continue
        members.append(slot)
        home=(o.get("places") or {}).get("home") or row.get("camp_portal")
        pos=b.get("position")
        seen=set()
        for obj in [*((o.get("places") or {}).get("buildings") or []),*(o.get("structures") or [])]:
            guid=obj.get("guid")
            if (obj.get("prefab")!="tent" or type(guid)!=int or guid<=0
                    or obj.get("status","observed")!="observed" or _distance(obj,home)>16):continue
            tents[guid]=obj
            if guid not in tried and _distance(pos,obj)<=8:seen.add(guid)
        score,_=sleep_need(b)
        if not seen or not score or busy or not ready_to_sleep(row,slot):continue
        eligible.append((-score,slot,seen,pos))
    order=sorted(tents,key=lambda g:(tents[g]["x"],tents[g]["z"],g))
    # Stable home numbering when beds suffice. A shortage gives the most
    # depleted actor first choice, without interrupting a sleeper already inside.
    choices={}
    for _,slot,seen,pos in sorted(eligible):
        available=seen-occupied
        if not available:continue
        number=(((cfg or {}).get("buddies") or {}).get(slot) or {}).get("tent_number")
        if type(number)!=int or not 1<=number<=len(order):
            number=members.index(slot)+1 if len(order)>=len(members) else None
        preferred=order[number-1] if number else None
        choices[slot]=sorted(available,key=lambda g:(g!=preferred,_distance(tents[g],pos),g))

    # A nearby actor may see two tents while a distant one can reach only
    # the first. Rearrange provisional seats only if every earlier guest fits.
    guests={}
    def seat(slot,visited):
        for guid in sorted(choices[slot],key=guests.__contains__):
            if guid in visited:continue
            visited.add(guid)
            if guid not in guests or seat(guests[guid],visited):
                guests[guid]=slot
                return True
        return False
    for slot in choices:
        seat(slot,set())
    assigned.update({slot:guid for guid,slot in guests.items()})
    return assigned


def spectator(row):
    """Only an explicit player offer in the current interaction permits owner handouts."""
    c=row.get("interaction") or {}
    if c.get("mode")!="autonomous" or row.get("is_self") or (row.get("observation") or {}).get("is_self"):
        return False
    lines=[c.get("goal"),c.get("instruction")]
    lines.extend(m.get("text") for m in c.get("messages") or []
                 if isinstance(m,dict) and m.get("source") in ("player","voice","owner","chat"))
    for text in lines:
        if not isinstance(text,str):
            continue
        for part in re.split(r"[，。！？；,;!\n]",text):
            if OFFER.search(part) and not re.search(r"不要|不用|不等|别等|不会|不想|不能|不需要|不要依赖",part):
                return False
    return True


def _check_tents(plan,row):
    seats=(row.get("household") or {}).get("tent_assignments")
    if (seats is None or not survival_goal(row) or (row.get("interaction") or {}).get("instruction")):
        return
    slot=row.get("_camp_slot") or (row.get("observation") or {}).get("buddy_id")
    proposed=False
    for task in plan.get("tasks") or ():
        goal=task.get("target") or task
        if goal.get("type")!="sleep_in_tent" or goal.get("prefab","tent")!="tent":continue
        # A planner may preserve an already-running task in a replacement board.
        jobs=(row.get("current_task_board") or {}).get("tasks") or ()
        if any(job.get("id") and task.get("id")==job["id"] and job.get("status") not in CLOSED
               and job.get("target")==goal for job in jobs):continue
        if (proposed or not seats.get(slot) or goal.get("target_guid")!=seats[slot]
                or not ready_to_sleep(row,slot)):
            raise ValueError("Use only your assigned tent when ready for rest. Leave the other beds to teammates.")
        proposed=True


def check_plan(plan,row,*,independent=False):
    from team_capabilities.camp.buddy_warehouse import check_storage
    check_storage(plan,row)
    from team_capabilities.execution.buddy_craft_guard import check_craft
    check_craft(plan,row)
    if not spectator(row):
        return
    if row.get("_camp_team"):
        _check_tents(plan,row)
    for t in plan.get("tasks") or []:
        g=t.get("target") or t
        if (g.get("type") in ("drop_item","drop_item_stack")
                and not (row.get("interaction") or {}).get("instruction")):
            from team_capabilities.food.buddy_fields import near_farm
            if row.get("_near_team_farm") or near_farm(row.get("observation") or {}):
                raise ValueError("农田及田边不能丢物，先存公箱或离开田区再腾格。")
        if row.get("_camp_team"):
            from team_capabilities.camp.buddy_camp_dispatch import camp_constraint
            if not camp_constraint(row,row.get("_camp_slot"),g, independent_plan=independent):
                if independent:
                    raise ValueError("Check existing construction and reserved materials before assigning this task.")
                raise ValueError("Leave food distribution to the camp. Keep the steward's work at home.")
        if not independent and g.get("type") in ("eat","give_buddy") and not (row.get("interaction") or {}).get("instruction"):
            from team_capabilities.combat.buddy_hunts import RATIONS
            from team_capabilities.survival.buddy_ration20 import keep_meat
            if (g.get("prefab") in RATIONS and g.get("target_buddy_id")!="buddy4"
                    and keep_meat(row)):
                raise ValueError("Reserve the meat for hungry buddy4. Use plants or hand the meat to buddy4 when safe.")
        if (g.get("type") in ("inventory","collect") and not g.get("recipe_id")
                and g.get("prefab") in row.get("unsafe_products",())):
            inventory=((row.get("observation") or {}).get("buddy") or {}).get("inventory") or {}
            if (g["type"]=="inventory" and isinstance(inventory,dict)
                    and _qty(inventory.get(g["prefab"]))>=_qty(g.get("count",1))):
                continue
            raise ValueError("Nearest matching source crosses a recent threat. Choose another product or leave the area first.")
        if g.get("type")=="receive_item":
            raise ValueError("receive_item waits for the human. Remove it and dependencies on it. Use carried food, safe local gathering, craft a torch, or ask a nearby teammate to give_buddy. Keep unrelated work.")


def torch_reserve(o):
    """Sum only measured, usable torch fuel. Never add the bag count to equipment."""
    seen=set()
    total=0.0
    for item in o.get("equipment") or ():
        if not item.get("usable") or item.get("prefab")!="torch":continue
        fuel=item.get("fuel_percent")
        if not _valid(fuel) or not 0<=fuel<=1:continue
        guid=item.get("guid")
        if guid is not None:
            if guid in seen:continue
            seen.add(guid)
        total+=fuel
    return total

def light(o):
    b=o.get("buddy") or {}
    if any(_qty((b.get("inventory") or {}).get(k)) for k in LIGHTS):
        return True
    return any(e.get("prefab") in LIGHTS and e.get("usable") for e in o.get("equipment") or [])


def at_camp(row):
    o=row.get("observation") or {}
    home=(o.get("places") or {}).get("home") or row.get("camp_portal")
    return _distance((o.get("buddy") or {}).get("position"),home)<=10


def spare_torch(row, *, daytime=False):
    """Prepare, don't burn. Native darkness reflex handles equipping when needed."""
    o=row.get("observation") or {}
    b=o.get("buddy") or {}
    world=o.get("world") or {}
    if (world.get("phase") not in (("day","dusk") if daytime else ("dusk",)) or not survival_goal(row) or not spectator(row)
            or not o.get("bound") or b.get("dead") or _threat(o) or b.get("freezing")
            or b.get("overheating") or light(o) or "craft" not in (o.get("capabilities") or [])):
        return
    recipes=o.get("recipes") or {}
    torch=recipes.get("torch") or {}
    if (torch.get("supported") and torch.get("product")=="torch" and torch.get("ready")
            and not torch.get("placement") and (torch.get("ingredients") or torch.get("buffered"))
            and not materials(torch,recipes,b.get("inventory") or {})):
        return dict(type="inventory",prefab="torch",recipe_id="torch",count=1)


def teamwork(rows):
    """One offer, from verified surplus only. The sender still chooses whether to go."""
    hints={}
    for slot,row in rows.items():
        if not spectator(row):
            continue
        o=row.get("observation") or {}
        b=o.get("buddy") or {}
        world=o.get("world") or {}
        hh=row.get("household") or {}
        if (not world.get("world_id") or hh.get("world_id")!=world["world_id"]
                or b.get("dead") or not hh.get("members",{}).get(slot,{}).get("verified")):
            continue
        data={"协作":"玩家旁观，先自救再互助。按距离、工具和余量补位，不等玩家送物。"}
        hints[slot]=data
        from team_capabilities.camp.buddy_supply import field_night,dusk_window
        camping=field_night(row) and not at_camp(row)
        if camping:data["野外过夜"]="秋季全程可在外过夜。照明和状态充足时沿已知安全路线续程，持火把就近徒手采料，持续查燃料。"
        if world.get("phase")=="dusk":
            left=world.get("seconds_until_next_phase")
            local=at_camp(row)
            data["位置"]="营地旁" if local else "营地外或位置未核实"
            if _threat(o) or b.get("freezing") or b.get("overheating"):
                data["黄昏"]="先避险并恢复体温"
            elif not light(o):
                data["黄昏"]="先确认照明。无柴时优先备火把，不原地等木头"
                action=spare_torch(row)
                if action:
                    data["照明候选"]=action
            elif _valid(left) and left<=DUSK_NIGHT_PREP_SECONDS:
                data["黄昏"]="即将入夜(≤20秒)，靠近火坑添柴或备好火把防查理"
            elif dusk_window(row):
                data["黄昏"]="黄昏不会刷查理，余光充足可继续就近采集/砍树/挖矿/建家；一般无需提前点燃火坑或stay_home枯坐，临夜前约20秒再添柴即可"
            elif camping:
                data["黄昏"]="黄昏不会刷查理，一般无需提前点火或stay_home过夜；安全时继续顺收近物，留足照明，夜里仅沿已知安全路线走"
            elif local:
                data["黄昏"]="黄昏不会刷查理，一般无需提前点燃火坑或stay_home枯坐；可继续就近砍树/采集/做饭/收菜/补种/建家，临夜前约20秒再添柴（取暖/烤食按需决定）"
            else:
                data["黄昏"]="黄昏不会刷查理，一般无需提前点火或stay_home过夜；按返程距离顺路采集或回营继续干活，临夜前约20秒再添柴"
        waiting=[(t.get("target") or {}).get("prefab") for t in (row.get("current_task_board") or {}).get("tasks") or []
                 if t.get("status") in ("ready","blocked","in_progress","scheduled") and
                 (t.get("target") or {}).get("type")=="receive_item"]
        if waiting:
            data["解除空等"]="撤掉等玩家的 receive_item，先检查自己能做什么。无可送余料时改用替代品。"
    for dst,data in hints.items():
        row=rows[dst]
        hh=row["household"]
        o=row["observation"]
        b=o["buddy"]
        world=o["world"]
        if (hh.get("transfers") or _threat(o) or b.get("freezing") or b.get("overheating")
                or world.get("phase") not in ("day","dusk")):
            continue
        tasks=(row.get("current_task_board") or {}).get("tasks") or []
        wants=[]
        hunger=b.get("hunger")
        maximum=b.get("hunger_max")
        if _valid(hunger) and _valid(maximum) and maximum>0 and hunger<=.5*maximum:
            if hh["members"][dst].get("hunger_points",0)>0:
                continue
            if b.get("prefab")=="wathgrithr":
                wants.extend(["meatballs","perogies","baconeggs","bonestew","meat_dried","smallmeat_dried","cookedmeat","cookedsmallmeat"])
            else:
                wants.extend(["meatballs","perogies","berries","carrot"])
        if any((t.get("target") or {}).get("prefab") in ("log","campfire","firepit")
               and t.get("status") in ("ready","blocked","scheduled") for t in tasks):
            wants.append("log")
        if not wants:
            continue
        for src in hints:
            if src==dst or src in hh.get("alerts",{}) or not hh.get("members",{}).get(src,{}).get("verified"):
                continue
            po=rows[src]["observation"]
            peer=hh["members"].get(src) or {}
            if (po.get("enemies") or o.get("enemies") or (po.get("perception") or {}).get("hazards")
                    or (o.get("perception") or {}).get("hazards")
                    or (po.get("world") or {}).get("world_id")!=world.get("world_id")
                    or _distance(b.get("position"),po["buddy"].get("position"))>10
                    or "give_buddy" not in (po.get("capabilities") or [])
                    or any(j["kind"] not in ("follow","stay","stay_home") for j in peer.get("jobs",[]))):
                continue
            for name in wants:
                n=min(2 if name=="log" else 1,_qty(peer.get("available",{}).get(name)))
                if name=="log":
                    n=min(n,max(0,2-_qty((b.get("inventory") or {}).get(name))))
                if n:
                    hints[src]["可送余料"]=dict(type="give_buddy",target_buddy_id=dst,prefab=name,count=n)
                    data["可请求队友"]={"伙伴":src,"物品":name,"最多":n,"状态":"尚未送出，先做其他事"}
                    return hints
    return hints
