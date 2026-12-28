"""Post-science orders reconstructed from the current camp, never from a day timer."""
from team_capabilities.camp.buddy_camp import PREP, materials, needs_shelter, ratios
from team_capabilities.camp.buddy_camp_steward import (MANAGER, _allowed, _home, _idle, _logs,
                                _return, local_target, on_duty)
from team_capabilities.survival.buddy_evening import light, spectator
from team_capabilities.survival.buddy_fire import hot, ready_pit
from team_capabilities.camp.buddy_foundation import _distance, _placement_target, survival_goal
from team_capabilities.expedition.buddy_gold19 import has_pick, mining_step, valid_tool
from team_capabilities.combat.buddy_hunts import RATIONS, guard_short
from team_capabilities.camp.buddy_production_shift import (Shift, timber, opening_logs, opening_bill,
                                    batch_window, POT_MEAT, POT_FRUIT)
from team_capabilities.perception.buddy_household import _counts, _qty, inventory_room, team_world, planning_sites, lost_site
from team_capabilities.camp.buddy_supply import hunger_ready
from team_capabilities.camp.buddy_stockpile import supplies_chest
from team_capabilities.camp.buddy_warehouse import BATCH, _construction, _stock


LABS = {"researchlab", "researchlab2"}
PROJECTS = ("firepit", "cookpot", "researchlab2", "tent", "treasurechest")
REST_FIRST = ("firepit", "researchlab2", "tent", "cookpot", "treasurechest")
WORKERS = ("buddy3", "buddy1", "buddy4")
DELIVER = ("transistor", "boards", "cutstone", "rope", "rocks", "goldnugget", "log",
           "charcoal", "silk", "twigs", "cutgrass")


def project_stock(row, free):
    """Never spend the guard's kit or the angler's reserve. No shared mutations."""
    o = row["observation"]
    b = o["buddy"]
    stock = free.copy()
    reserve = row.get("_reserve_rod_silk")
    if reserve:
        stock -= _counts(dict(silk=2,twigs=2) if reserve is True else reserve)
    if b.get("prefab") == "wathgrithr":
        gear = set(_counts(b.get("inventory"))) | {g.get("prefab") for g in o.get("equipment") or () if g.get("usable")}
        if not {"wathgrithrhat","spear_wathgrithr"} <= gear:
            for p in ("goldnugget","rocks","flint","twigs"):
                stock.pop(p,None)
    return stock


def _site(o, home, household=None):
    for item in planning_sites(o,household):
        if _distance(item,home) <= 14:
            yield item


def _visible_lab(sites):
    return max((p for p in sites if p.get("prefab") in LABS and p.get("status")=="observed" and p.get("id")),
               key=lambda p:p["prefab"]=="researchlab2",default={})


def _projects(o, existing, jobs, *, expand_storage=False):
    field = o.get("farm") or {}
    for name in PROJECTS:
        if name in jobs or name in existing and not (name=="treasurechest" and expand_storage):
            continue
        if name == "treasurechest" and (not field.get("team_storage") or field.get("has_supplies_bin") and not expand_storage):
            continue
        if name == "firepit" and (hot(o) or o["world"].get("season") == "summer"):
            continue
        recipe = (o.get("recipes") or {}).get(name) or {}
        if (recipe.get("supported") and recipe.get("placement") and recipe.get("product") == name
                and (recipe.get("ingredients") or recipe.get("buffered"))):
            yield name, recipe


def _budget(row, name, free, slot=MANAGER):
    """Only a lit, fed builder can commit personal logs to the first hearth."""
    o = row["observation"]
    if (name != "firepit" or o["world"].get("phase") != "day" or not light(o)
            or ratios(o).get("hunger",0) < .60):
        return free
    from team_capabilities.runtime.buddy_config import is_wendy_host
    members = row["household"]["members"]
    if set(members)=={"buddy1"} and is_wendy_host(row,"buddy1"):
        slot = "buddy1"
    me = members[slot]
    stock = _counts(me.get("stock")) & _counts(o["buddy"].get("inventory"))
    budget = free.copy()
    budget["log"] = min(free["log"] + min(2, _counts(me.get("keep"))["log"]),
                        (stock - _counts(me.get("reserved")))["log"])
    return budget


def _builder(row, home, lab, projects, free, existing, *, slot=MANAGER):
    o = row["observation"]
    w, b = o["world"], o["buddy"]
    pos = b["position"]
    if (w.get("phase") not in ("day","dusk") or _distance(pos,home) > (8 if slot==MANAGER else 10)
            or w.get("seconds_until_next_phase",0) < 15 and not light(o)):
        return
    if slot==MANAGER and not (o.get("places") or {}).get("home"):
        if lab.get("id") and lab.get("arrived") and _distance(pos,lab) <= 3:
            return dict(type="set_home",anchor_id=lab["id"])
        if lab.get("id") and _distance(pos,lab) <= 8 and light(o) and ratios(o).get("hunger",0) > .5:
            return dict(type="visit_building",building_id=lab["id"])
        return
    tasks = (row.get("current_task_board") or {}).get("tasks") or ()
    recipes = o.get("recipes") or {}
    for name, recipe in projects:
        budget = _budget(row,name,free,slot)
        if (name=="firepit" and row.get("_independent_cook") and w.get("day",0)>=4
                and w.get("phase")=="day" and w.get("season")=="autumn" and not recipe.get("buffered")
                and any(p=="cookpot" and not rec.get("buffered") for p,rec in projects)):
            # Leave a full set of bricks even when charcoal is still on its way.
            from team_capabilities.camp.buddy_production_shift import kitchen_gap
            if kitchen_gap(row).get("锅和石火坑合计还缺原石"):
                continue
        if materials(recipe,recipes,budget):
            continue
        if name == "tent" and "researchlab2" not in existing and recipe.get("reason") == "technology_or_unlock_required":
            continue
        parts = _shortage([(name,recipe)],recipes,free)
        needs_tech = recipe.get("reason") == "technology_or_unlock_required" or any(
            parts[p] and (recipes.get(p) or {}).get("reason") == "technology_or_unlock_required" for p in PREP)
        if needs_tech:
            if (lab.get("id") and not lab.get("arrived") and _distance(home,lab)<=(8 if slot==MANAGER else 14)
                    and "visit_building" in o.get("capabilities",()) and ratios(o).get("hunger",0)>.5):
                return dict(type="visit_building",building_id=lab["id"])
            continue
        if name == "treasurechest":
            if (o.get("farm") or {}).get("near_home"):
                action = _construction(o,home,free,existing,row.get("household")).get("候选动作")
                if action:
                    return action
            continue
        if name == "firepit":
            if not ready_pit(o,budget):
                continue
        elif name == "researchlab2" and not recipe.get("ready"):
            # The engine needs cut stone both directly and inside the circuit.
            # Produce a single confirmed intermediate, then rescan the native recipe.
            if recipe.get("reason") != "ingredients_missing" or "craft" not in o.get("capabilities",()):
                continue
            for p in ("transistor","cutstone","boards"):
                sub = recipes.get(p) or {}
                if (parts[p] and sub.get("supported") and sub.get("ready") and sub.get("product")==p
                        and not sub.get("placement") and not materials(sub,recipes,free)):
                    return dict(type="inventory",recipe_id=p,prefab=p,count=_counts(b.get("inventory"))[p]+1)
            continue
        elif not recipe.get("ready"):
            # The native executor can make boards, rope and cut stone in sequence.
            missing = [i["prefab"] for i in recipe.get("ingredients",()) if _qty(i.get("missing"))]
            if (recipe.get("reason") != "ingredients_missing" or not missing
                    or "craft" not in o.get("capabilities",()) or not set(missing) <= PREP
                    or not all((recipes.get(p) or {}).get("ready") for p in missing)):
                continue
        action = _placement_target(name,home,pos,tasks,o)
        if action:
            return action


def _shortage(projects, recipes, free):
    # Plan against a single combined bill so rocks cannot pay for both the pit and the pot.
    bill = [i for name,r in projects if not r.get("buffered") for i in r.get("ingredients",())]
    raw = materials({"ingredients":bill},recipes,free)
    # Expand the extra cut stone in each missing transistor when asking for parts.
    parts = materials({"ingredients":bill},{"transistor":recipes.get("transistor")},free)
    parts["transistor"] = materials({"ingredients":bill},{},free)["transistor"]
    for p in PREP:
        if parts[p]:
            raw[p] = parts[p]
    return raw


def _backup_receiver(rows, candidates, projects, recipes, pooled, loads, home):
    for name,recipe in projects:
        if materials(recipe,recipes,pooled) or any(not materials(recipe,recipes,loads[k]) for k in candidates):
            continue
        bill = _shortage([(name,recipe)],recipes,{})
        choices = {}
        for k in candidates:
            actor = rows[k]["observation"]["buddy"]
            if _distance(actor["position"],home)>8:
                continue
            gap = _shortage([(name,recipe)],recipes,loads[k])
            if any(inventory_room(actor,p) and any(s!=k and stock[p] for s,stock in loads.items())
                   for p in gap):
                choices[k] = (sum((loads[k] & bill).values()),gap)
        if choices:
            slot = max(choices,key=lambda k:choices[k][0])
            return slot,choices[slot][1]
    return None,None


def _nearby(row, product):
    from team_capabilities.perception.safety import safe_pick
    o = row["observation"]
    if product in (row.get("unsafe_products") or ()) or product in (o.get("_team_claimed_products") or ()):
        return
    rejected = set()
    if product == "charcoal":
        # Do not hide viable drops behind the first failed pickup on the current board.
        rejected = {(t.get("target") or {}).get("pickup_guid")
                    for t in (row.get("current_task_board") or {}).get("tasks") or ()
                    if t.get("status") in ("failed","expired","blocked")}
    for v in o.get("nearby") or ():
        if (v.get("kind") == "pickup" and v.get("prefab") == v.get("product") == product
                and v.get("guid") not in rejected
                and v.get("can_take") and v.get("distance",99) <= 10 and _qty(v.get("guid"))
                and v["guid"] not in (o.get("_team_claimed_guids") or ()) and safe_pick(o,v)):
            return dict(type="inventory",prefab=product,allow_search=False,pickup_guid=v["guid"],
                        count=_counts(o["buddy"].get("inventory"))[product]+1)


def _burnt_tree(row, denied):
    """Use only an observed, already burnt CHOP target. Never order ignition."""
    o = row["observation"]
    caps = set(o.get("capabilities") or ()) - set(denied)
    if (not {"work","equip","collect"} <= caps or "charcoal" in (row.get("unsafe_products") or ())
            or not any(g.get("usable") and "CHOP" in (g.get("tools") or ()) for g in o.get("equipment") or ())):
        return
    for item in o.get("work_targets") or ():
        if (item.get("guid") and item.get("work")=="CHOP" and item.get("prefab")
                and "charcoal" in (item.get("products") or ()) and 0<=item.get("distance",99)<=15
                and item["guid"] not in (o.get("_team_claimed_guids") or ())):
            return dict(type="inventory",prefab="charcoal",count=_counts(o["buddy"].get("inventory"))["charcoal"]+1,
                        source_prefabs=[item["prefab"]],allow_search=False)


def _mining(row, slot, denied, need, active, *, pit_first=False, local_only=False, rock_batch=6):
    """Pick visible work before a distant vein. Unseen ore searches are small batches."""
    o = row["observation"]
    hh = row["household"]
    if row.get("_reserve_rod_silk"):
        member = hh["members"][slot]
        available = project_stock(row,_counts(member.get("available")))
        row = dict(row,household=dict(hh,members={**hh["members"],slot:dict(member,available=available)}))
    caps = (set(o.get("capabilities") or ()) | {"inventory"}) - set(denied)
    claimed = set(o.get("_team_claimed_products") or ())
    claimed_guids = set(o.get("_team_claimed_guids") or ())
    options = []
    for p in ("goldnugget","rocks"):
        if not need[p] or p in active or p in claimed:
            continue
        step = mining_step(row,slot,caps,p,min(need[p],2 if p=="goldnugget" else rock_batch))
        if step:
            rank,task = step
            if local_only and rank not in (0,2):
                continue
            if task.get("prefab") in claimed | active:
                continue
            if rank == 2 and not task.get("allow_search"):
                if any(v.get("guid") in claimed_guids and v.get("prefab") in task["source_prefabs"]
                       for v in o.get("work_targets") or ()):
                    continue
                # A single visible vein may drop less than the batch. Let the
                # native loot sweep finish, then recompute from the next scan.
                task["count"] = _counts(o["buddy"].get("inventory"))[p] + 1
            if rank == 7 and p in (hh.get("blocked") or {}).get(slot,()):
                continue
            if rank == 7 and p == "rocks" and pit_first:
                rank = 6  # Prioritize a pit's stone shortage over a blind gold search.
            if rank == 7 and p == "goldnugget" and "move_to" not in denied:
                pos = o["buddy"]["position"]
                budget = min(90,3*(o["world"]["seconds_until_next_phase"]-55))
                sites = sorted(hh.get("gold_sites") or (),key=lambda site:_distance(site,pos))
                for site in sites:
                    d = _distance(site,pos)
                    if 15 < d <= budget:
                        from team_capabilities.expedition.buddy_quarry import approach_deposit
                        task = approach_deposit(o,site,d)
                        task.setdefault("arrival_radius",2)
                        rank = 5
                        break
            options.append((rank,task))
    if options:
        return min(options,key=lambda v:v[0])[1]


def kitchen_stone(row, denied, shift, rows=None):
    """A separate stone run for the first kitchen while the burner works."""
    from collections import Counter
    from team_capabilities.camp.buddy_production_shift import kitchen_gap
    o, hh = row["observation"], row.get("household") or {}
    w = o["world"]
    if (not row.get("_independent_cook") or w.get("day",0)<4 or w.get("phase")!="day"
            or not _enabled(row) or not _idle(row,"buddy1",w.get("world_id"),allow_safe_work=True)
            or _shift(row)!="travel" or not has_pick(o) or shift.skip("buddy1",row,"rocks")):
        return
    gap=kitchen_gap(row, rows=rows)
    missing=gap.get("锅和石火坑合计还缺原石",0)
    if not missing or "cookpot" not in gap["待建"]:
        return
    # Leave Wendy free for the urgent guard hunt before forage dispatch runs.
    if (not gap["首锅还缺原石"] and row.get("_guard_short")
            and not any((o["buddy"].get("inventory") or {}).get(p) for p in RATIONS)):
        return
    active = {j.get("prefab") for m in hh.get("members", {}).values()
              for j in m.get("jobs") or () if j.get("status") != "blocked"}
    # Yield to gold mining only when the remaining rocks are all for the firepit.
    if active & {"rocks", "cookpot"} or ("goldnugget" in active and not gap["首锅还缺原石"]):
        return
    task=_mining(row,"buddy1",denied,Counter(rocks=missing),set(),pit_first=True,
                 rock_batch=8 if "firepit" in gap["待建"] else 6)
    if _allowed(row,task,denied):
        return task


def _enabled(row):
    return ((row.get("interaction") or {}).get("enabled") is not False
            and (row.get("observation") or {}).get("enabled") is not False
            and not (row.get("current_task_board") or {}).get("residence_constraint"))


def _shift(row):
    """Near-only workers need >50% effective hunger; exploration needs >=60% (including carried rations)."""
    o = row["observation"]
    b,w = o["buddy"],o["world"]
    # Local building and handoffs beside the fire do not clear a gathering trip.
    if ((o.get("perception") or {}).get("hazards")
            or w.get("phase") not in ("day","dusk") or w.get("seconds_until_next_phase",0)<60
            or not light(o) or row.get("review_reason") in ("return_at_risk","return_deadline_missed")
            or not inventory_room(b)):
        return
    if w["phase"]=="day" and hunger_ready(o, 0.60, min_raw=0.35, row=row):
        return "travel"
    if hunger_ready(o, 0.50, min_raw=0.35, row=row):
        return "near"


def _pick_handoff(rows, restrictions):
    """The manager may have recovered the camp's only pick. Pass it at arm's reach."""
    giver,worker = rows[MANAGER],rows["buddy3"]
    a,b = giver["observation"],worker["observation"]
    if (not valid_tool(giver, MANAGER) or has_pick(b)
            or _distance(a["buddy"]["position"],b["buddy"]["position"])>3
            or any((b["buddy"].get("inventory") or {}).get(p) for p in ("pickaxe","goldenpickaxe"))
            or not {"work","equip","collect"} <= set(b.get("capabilities") or ())
            or {"work","equip","collect","inventory"} & set(restrictions.get("buddy3",()))):
        return
    return dict(type="give_buddy",target_buddy_id="buddy3",prefab="pickaxe",count=1)


def _witness(rows, world):
    """A ghost has no inventory or world scan. Only surviving actors can attest to the camp."""
    for k in WORKERS:
        r = rows.get(k) or {}
        o = r.get("observation") or {}
        w, home = o.get("world") or {}, _home(r)
        if (home and w.get("world_id") == world and _qty(w.get("day")) >= 4
                and o.get("bound") and r.get("ready") and not r.get("paused")
                and _enabled(r) and spectator(r) and survival_goal(r)
                and not (o.get("buddy") or {}).get("dead") and o.get("recipes")
                and (any(p.get("prefab") in LABS for p in _site(o,home,r.get("household")))
                     or r.get("_independent_cook") and {"cookpot","firepit"}.intersection(o["recipes"]))):
            return k


class CampProjects:
    def __init__(self):
        self.shift = Shift()
        self.last = {}
        self.protected = set()

    def _first_trip(self, rows, now, restrictions, busy, world, home, hh):
        """Use spare hands only. Never interrupt the first science delivery."""
        bill = hh["opening_bill"] if "opening_bill" in hh else opening_bill(rows)
        need = _counts(bill.get("首趟待补"))
        if "首趟目标" not in bill or "researchlab" not in bill.get("待建",()):
            return {}
        jobs = [j for m in hh["members"].values() for j in m.get("jobs") or ()]
        active = {j.get("prefab") for j in jobs}
        food = bill.get("首锅肉丸待补") or {}
        orders = {}
        for k in ("buddy3","buddy1","buddy2"):
            r = rows[k]
            if k in busy or not _enabled(r) or not _idle(r,k,world,allow_safe_work=True) or _shift(r)!="travel":
                continue
            o = r["observation"]
            back = _distance(o["buddy"]["position"],home)
            if (not batch_window(r,back) or _distance(_home(r),home)>8 or r.get("_pantry_rest")
                    or k=="buddy1" and guard_short(rows.get("buddy4") or {})):
                continue
            deny = set(restrictions.get(k,()))
            caps = (set(o.get("capabilities") or ()) | {"inventory"}) - deny
            if "collect" not in caps or "inventory" not in caps:
                continue
            def take(p,task):
                if (p in active or p in (o.get("_team_claimed_products") or ())
                        or self.shift.skip(k,r,p) or not task):
                    return False
                if (k==MANAGER and not local_target(r,task)) or (
                        task.get("source_prefabs") and not {"work","equip"}<=caps):
                    return False
                allowed = deny-{"ignite_tree"} if task["type"]=="ignite_tree" and r.get("_local_charcoal") else deny
                if not _allowed(r,task,allowed):
                    return False
                active.add(p)
                orders[k]=task
                return True
            if need["charcoal"] and "cookpot" in bill["待建"]:
                if take("charcoal",_nearby(r,"charcoal") or _burnt_tree(r,deny)):
                    continue
                if (k=="buddy3" and r.get("_local_charcoal") and {"work","equip"}<=caps
                        and (hh.get("stock") or {}).get("goldnugget")
                        and now>=self.shift.fire_until and not any(j.get("kind")=="ignite_tree" for j in jobs)
                        and take("charcoal",self.shift.squad_tree(r))):
                    continue
            if k=="buddy3" and not (hh.get("stock") or {}).get("goldnugget"):
                continue
            if take("log",opening_logs(r,k,back,caps,need["log"])):
                continue
            for label,items in (("肉",POT_MEAT),("浆果",POT_FRUIT)):
                if food.get(label) and not active.intersection(items) and any(take(p,_nearby(r,p)) for p in items):
                    break
        return orders

    def orders(self, rows, now, restrictions, busy=()):
        self.protected.clear()
        row = rows.get(MANAGER) or {}
        world = team_world(r.get("observation") or {} for r in rows.values())
        if not world or not _enabled(row):
            return {}
        source = MANAGER
        if ((row.get("observation") or {}).get("buddy") or {}).get("dead") is True:
            if row.get("paused") or row.get("is_self") or (row.get("interaction") or {}).get("instruction"):
                return {}
            source = _witness(rows,world)
            if not source:
                return {}
            row = rows[source]
        elif not on_duty(row, MANAGER):
            # A real lab can appear on day one, well before the resident shift.
            # Only work from a verified camp, never recall a scout on a timer.
            obs = row.get("observation") or {}
            if (not obs.get("bound") or (obs.get("buddy") or {}).get("prefab") not in ("wilson","wickerbottom")
                    or not spectator(row) or not survival_goal(row) or row.get("paused") or not _home(row)
                    or (row.get("interaction") or {}).get("instruction")):
                return {}
        o, home = row["observation"], _home(row)
        hh = row.get("household") or {}
        members = hh.get("members") or {}
        me = members.get(source) or {}
        if not me.get("verified") or not row.get("ready") or hh.get("world_id") != world:
            return {}
        sites = list(_site(o,home,hh))
        labs = [p for p in sites if p.get("prefab") in LABS]
        visible = source == MANAGER and _visible_lab(labs)
        existing = {p.get("prefab") for p in sites}
        # A receipt can precede the next structure scan. Do not place a second copy.
        for task in (row.get("current_task_board") or {}).get("tasks") or ():
            target = task.get("target") or {}
            if (task.get("status") == "done" and target.get("type") == "structure"
                    and _distance(target,home)<=14 and not lost_site(row,target.get("prefab"),home)):
                existing.add(target.get("prefab"))
        if any(_distance(home,p) <= 14 for p in hh.get("firepits") or ()):
            existing.add("firepit")
        jobs = [j for k,m in members.items() for j in m.get("jobs") or ()
                if j.get("status") != "blocked" and not (j.get("kind")=="inventory"
                and (k,j.get("prefab")) in self.shift.avoid)]
        active = {j.get("prefab") for j in jobs}
        projects = list(_projects(o,existing,active))
        queue = (row.get("_goal_queue") or {}).get("建造")
        if queue is not None:
            # Resume accepted work only among choices still legal on this scan.
            # A waiting project must never prevent a different, ready one.
            projects = [(name,rec) for name,rec in projects if name == "treasurechest" or name in queue]
            projects.sort(key=lambda pair: not (queue.get(pair[0]) or {}).get("负责人"))
        actors = (r.get("observation") or {} for k,r in rows.items() if members.get(k,{}).get("verified"))
        urgent_bed = ("tent" not in existing | active and needs_shelter(
            obs for obs in actors if (obs.get("world") or {}).get("world_id")==world))
        kitchen_first = (any(name=="cookpot" for name,_ in projects)
                         and (any(m.get("verified") and any((m.get("stock") or {}).get(p)
                                 for p in POT_MEAT) for m in members.values())
                              or (o.get("world",{}).get("day",0)>=(2 if row.get("_independent_cook") else 4) and not urgent_bed)))
        if kitchen_first:
            projects.sort(key=lambda pair:pair[0]!="cookpot")
        elif urgent_bed:
            projects.sort(key=lambda pair:REST_FIRST.index(pair[0]))
        priority = [(name,rec) for name,rec in projects if name in ("cookpot","firepit")
                    and row.get("_independent_cook")]
        if not labs and not priority:
            return self._first_trip(rows,now,restrictions,busy,world,home,hh)
        b = o["buddy"]
        free = (_counts(me.get("stock")) & _counts(b.get("inventory"))) - _counts(me.get("reserved")) - _counts(me.get("keep"))
        free = project_stock(row,free)
        if labs:
            self.protected.update(_shortage(projects,o.get("recipes") or {},{}))
        reserve = row.get("_reserve_rod_silk")
        if reserve:
            self.protected.update(("silk","twigs") if reserve is True else reserve)
        if source != MANAGER:
            free.clear()  # The living witness's bag is counted below, never as the builder's bag.
        result = {}

        def offer(k, task):
            denied = restrictions.get(k,())
            if task and task["type"]=="ignite_tree" and rows[k].get("_local_charcoal"):
                denied = set(denied)-{"ignite_tree"}
            if k in busy or k in result or not _allowed(rows[k],task,denied):
                return False
            if task["type"]=="inventory" and self.shift.skip(k,rows[k],task["prefab"]):
                return False
            if k == MANAGER:
                if task["type"] == "give_buddy":
                    if task != _pick_handoff(rows,restrictions):
                        return False
                elif not local_target(row,task):
                    return False
            key = world, rows[k]["observation"]["buddy"].get("guid"), task
            last = self.last.get(k)
            if last and last[0] == key and 0 <= now-last[1] < 3:
                return False
            self.last[k] = key, now
            result[k] = task
            return True

        transfers = hh.get("transfers") or ()
        if any(not isinstance(x,dict) or not x.get("sender") or not x.get("recipient") for x in transfers):
            return {}
        busy = set(busy) | {x[p] for x in transfers for p in ("sender","recipient")}
        build_clear = not any(j.get("kind") in ("structure","set_home","refuel") for j in jobs)
        if (visible and MANAGER not in busy and build_clear
                and _idle(row,MANAGER,world,onsite=True)):
            offer(MANAGER,_builder(row,home,visible,projects,free,existing))
        if not projects:
            return result
        team_stock = free.copy()
        # A chest only contributes after validating the builder's marker and
        # the visible, complete inventory. Withdraw by GUID before construction.
        chest = supplies_chest(o) if visible and "withdraw" not in restrictions.get(MANAGER,()) else None
        if (chest and "storage" in o.get("capabilities",()) and local_target(row,dict(type="withdraw",container_guid=chest["guid"]))
                and not any(j.get("kind") in ("deposit","withdraw") for j in jobs)):
            bank = _stock(chest)
            if MANAGER not in result and _idle(row,MANAGER,world,camp_work=True) and o["world"].get("phase")=="day":
                for name,recipe in projects:
                    required = materials(recipe,o["recipes"],_budget(row,name,free))
                    if not required or (required-bank):
                        continue
                    p = next((item for item in required if inventory_room(b,item)),None)
                    if not p:
                        continue
                    if offer(MANAGER,dict(type="withdraw",prefab=p,count=min(BATCH,required[p]),container_guid=chest["guid"])):
                        break
            team_stock.update(bank)
        # An occupied or hungry builder cannot receive, but does not block safe gathering.
        receive = (visible and MANAGER not in busy and MANAGER not in result
                   and _idle(row,MANAGER,world,camp_work=True) and _distance(home,b.get("position")) <= 8)
        # Count the independently available loads first. A 9 + 3 split is
        # enough for a pit even if neither courier can pay the combined bill.
        loads = {}
        pooled = team_stock.copy()
        guard_hungry = guard_short(rows.get("buddy4") or {})
        for k in WORKERS:
            r = rows.get(k)
            if (not r or k in busy or not _enabled(r) or k not in members
                    or not _idle(r,k,world,allow_safe_work=True,camp_work=True)
                    or (_home(r) and _distance(_home(r),home)>8)):
                continue
            obs = r["observation"]
            w, actor = obs["world"], obs["buddy"]
            if w.get("phase") not in ("day","dusk") or (w.get("phase") == "dusk" and not light(obs)):
                continue
            if guard_hungry and k in ("buddy1","buddy4") and _distance(actor["position"],home)>8:
                continue
            member_stock = _counts(members[k].get("available"))
            if hh.get("alerts", {}).get(k) in ("先保命回血", "先解决口粮"):
                member_stock = ((_counts(members[k].get("stock")) & _counts(actor.get("inventory")))
                                - _counts(members[k].get("reserved")) - _counts(members[k].get("keep")))
            loads[k] = project_stock(r,_counts(actor.get("inventory")) & member_stock)
            pooled.update(loads[k])
        receiver_slot = MANAGER if receive else None
        backup_gap = None
        if priority and build_clear and MANAGER not in result:
            candidates = [k for k in ("buddy1","buddy3") if k in loads and k not in result
                          and _idle(rows[k],k,world,camp_work=True)]
            if priority[0][0] == "cookpot":
                candidates.sort(key=lambda k: k != self.shift.pot_lead)
            for k in candidates:
                # Read readiness, unlocks and native building IDs from the worker's own scan.
                obs = rows[k]["observation"]
                own = dict(_projects(obs,existing,active))
                tasks = [(name,own[name]) for name,_ in priority if name in own]
                if not tasks:
                    continue
                lab = _visible_lab(_site(obs,home))
                if offer(k,_builder(rows[k],home,lab,tasks,loads[k],existing,slot=k)):
                    receiver_slot = None
                    break
            else:
                if not receive:
                    receiver_slot,backup_gap = _backup_receiver(rows,candidates,priority,o["recipes"],pooled,loads,home)
        if not labs and not backup_gap:
            # An unlocked worker can build without a lab. Otherwise keep the opening science trip.
            return result or self._first_trip(rows,now,restrictions,busy,world,home,hh)
        pit = next((rec for name,rec in projects if name=="firepit"),None)
        pit_gap = materials(pit,o["recipes"],team_stock) if pit else {}
        pit_missing = materials(pit,o["recipes"],pooled) if pit else {}
        # A busy courier can contribute to a future bill, never to the
        # builder's usable inventory or the current handoff.
        remote = _counts({})
        for k,m in members.items():
            if k!=MANAGER and k not in loads and m.get("verified") and k in rows:
                obs=rows[k]["observation"]
                if not obs["buddy"].get("dead") and (obs.get("world") or {}).get("world_id")==world:
                    remote.update(project_stock(rows[k],_counts(m.get("available")) & _counts(obs["buddy"].get("inventory"))))
        courier = None
        contribution = set()
        for name,recipe in projects:
            gap = materials(recipe,o["recipes"],team_stock)
            if not gap or materials(recipe,o["recipes"],pooled+remote):
                continue
            scores = []
            for k,stock in loads.items():
                d = _distance(rows[k]["observation"]["buddy"]["position"],home)
                useful = stock & gap
                if useful and d>8 and _return(rows[k],home,restrictions.get(k,())):
                    scores.append((bool(gap-stock),-sum(useful.values()),d,k))
            if scores:
                courier = min(scores)[-1]
                contribution = set(gap & loads[courier])
                break
        if courier:
            loads = {courier:loads[courier],**loads}
        recipient = rows[receiver_slot]["observation"]["buddy"] if receiver_slot else None
        workers = {}
        for k,stock in loads.items():
            if k==receiver_slot or k in result:
                team_stock.update(stock)
                continue
            r = rows[k]
            obs = r["observation"]
            w, actor = obs["world"], obs["buddy"]
            need = backup_gap or _shortage(projects,o["recipes"],team_stock)
            # A small load that completes a project should not wait for a full
            # ten-rock stack just because another building also needs stone.
            completes = set()
            for _,recipe in projects:
                gap = materials(recipe,o["recipes"],team_stock)
                if gap and not (gap-stock):
                    completes.update(gap)
            distance = _distance(actor["position"],home)
            for p in sorted(DELIVER,key=lambda p:(p not in pit_gap,k==courier and p not in contribution)):
                n = min(stock[p],need[p],BATCH)
                if n <= 0 or p in active:
                    continue
                task = None
                full = p in pit_gap and not pit_missing.get(p)
                if distance > 8 and (full or p in completes or n >= min(need[p],BATCH)
                                     or k==courier and p in contribution or w.get("phase") == "dusk"):
                    task = _return(r,home,restrictions.get(k,()))
                elif distance <= 8 and recipient and inventory_room(recipient,p):
                    pos = recipient["position"]
                    if _distance(actor["position"],pos) <= 3:
                        task = dict(type="give_buddy",target_buddy_id=receiver_slot,prefab=p,count=n)
                    elif "move" in obs.get("capabilities",()):
                        task = dict(type="move_to",x=pos["x"],z=pos["z"],arrival_radius=2)
                if offer(k,task):
                    active.add(p)
                    if task["type"] == "give_buddy":
                        receive = False
                        recipient = None
                    break
            if (k != "buddy4" and k not in result and _shift(r)
                    and not (k=="buddy1" and guard_hungry)):
                workers[k] = r
            team_stock.update(stock)
        need = _shortage(projects,o["recipes"],team_stock)
        # Busy workers cannot make an immediate handoff, but a verified
        # carried supply still counts before starting another fire or hunt.
        unfilled = _shortage(projects,o["recipes"],team_stock+remote)
        # Stop as soon as the first hearth can be funded. Recompute after
        # every equip, recovery, transfer or construction observation.
        pit_first = bool(pit_missing.get("rocks")) and not kitchen_first
        if pit_first:
            need["rocks"] = pit_missing["rocks"]
        products = ("rocks","goldnugget","silk","charcoal","log") if pit_first else ("goldnugget","silk","charcoal","rocks","log")
        if kitchen_first:
            products = ("charcoal","rocks","twigs","log","goldnugget","silk","cutgrass")
        elif urgent_bed and not pit_first:
            products = ("goldnugget","silk","rocks","log","twigs","cutgrass","charcoal")
        for p in products:
            if not need[p] or p in active:
                continue
            for k,r in workers.items():
                if k in result or p in (r["observation"].get("_team_claimed_products") or ()):
                    continue
                task = _nearby(r,p)
                if not task and p == "charcoal":
                    task = _burnt_tree(r,restrictions.get(k,()))
                if offer(k,task):
                    active.add(p)
                    break
        # Resume remembered long-term construction mining after meals/avoidance,
        # and proactively recover/re-craft a lost pickaxe whenever minerals are needed.
        mined = False
        for k, r in workers.items():
            resume_p = r.get("_resume_mining")
            if (k in result or resume_p not in ("rocks", "goldnugget")
                    or not need[resume_p] or resume_p in active or self.shift.skip(k, r, resume_p)):
                continue
            if not has_pick(r["observation"]) and r.get("_salvage_pickaxe"):
                continue
            resume_need = _counts({resume_p: need[resume_p]})
            local_only = _shift(r) != "travel" and has_pick(r["observation"])
            mining = _mining(r, k, restrictions.get(k, ()), resume_need, active,
                             pit_first=(resume_p == "rocks" and pit_first), local_only=local_only)
            if offer(k, mining):
                mined = True
                active.add(resume_p)
                break
        # Don't let an axe and a nearby tree displace the last stone run.
        # Once the miner has that bill, Wendy can work a known web site in parallel.
        miner = workers.get("buddy3")
        if (not mined and miner and "buddy3" not in result
                and (need["rocks"] or need["goldnugget"])
                and not has_pick(miner["observation"]) and not miner.get("_salvage_pickaxe")):
            if receive and _shift(row) and offer(MANAGER, _pick_handoff(rows, restrictions)):
                return result
            mining = _mining(miner, "buddy3", restrictions.get("buddy3", ()), need, active,
                             pit_first=pit_first, local_only=False)
            mined = offer("buddy3", mining)
        if (not mined and (pit_first or (kitchen_first and need["rocks"] and not unfilled["charcoal"]))
                and miner and "buddy3" not in result and has_pick(miner["observation"])
                and "rocks" not in active and not self.shift.skip("buddy3",miner,"rocks")):
            mining = _mining(miner,"buddy3",restrictions.get("buddy3",()),need,active,
                             pit_first=pit_first,local_only=_shift(miner)!="travel")
            mined = offer("buddy3",mining)
        covering_pit = mined or "rocks" in active
        if ((not pit_first or covering_pit) and "silk" not in active and not guard_hungry and "buddy1" in workers
                and "buddy1" not in result and _shift(workers["buddy1"])=="travel"
                and (unfilled["silk"] or ("tent" not in existing and
                     _counts(hh.get("stock"))["silk"] < 2 and "fishingrod" not in (hh.get("stock") or {})))):
            from team_capabilities.combat.buddy_hunts import route
            hunter=workers["buddy1"]
            if (not self.shift.skip("buddy1",hunter,"silk")
                    and hunter["observation"]["buddy"].get("prefab")=="wendy"):
                silk = route(hunter,"buddy1",restrictions.get("buddy1",()),silk_run=True,
                             scouted=pit_first or now<self.shift.silk_pause,attempt=self.shift.silk_turn)
                if silk and silk["type"] in ("move_to","return_home","explore"):
                    offer("buddy1",silk)
        if ((not pit_first or covering_pit) and unfilled["charcoal"] and "charcoal" not in active
                and not any(j.get("kind")=="ignite_tree" for j in jobs)
                and now>=self.shift.fire_until and "buddy3" in workers and "buddy3" not in result
                and _shift(workers["buddy3"])=="travel" and workers["buddy3"].get("_local_charcoal")
                and not {"work","equip","collect","inventory"}.intersection(restrictions.get("buddy3",()))
                and not self.shift.skip("buddy3",workers["buddy3"],"charcoal")):
            offer("buddy3",self.shift.squad_tree(workers["buddy3"]))
        # Prefer actual trees to speculative mineral scouting when a
        # builder is waiting on boards. Leave a visible vein for the miner.
        if need["log"] and "log" not in active:
            for k,r in sorted(workers.items(),key=lambda item:item[0]!="buddy1"):
                if (k in result or _shift(r)!="travel" or self.shift.skip(k,r,"log")
                        or {"work","equip","collect"}.intersection(restrictions.get(k,()))
                        or "log" in (r["observation"].get("_team_claimed_products") or ())):
                    continue
                if k=="buddy3" and _mining(r,k,restrictions.get(k,()),need,active,pit_first=pit_first,local_only=True):
                    continue
                bill = hh["opening_bill"] if "opening_bill" in hh else opening_bill(rows)
                caps = (set(r["observation"].get("capabilities") or ())|{"inventory"})-set(restrictions.get(k,()))
                batch = opening_logs(r,k,_distance(r["observation"]["buddy"]["position"],home),
                                     caps,_counts(bill.get("首趟待补"))["log"])
                if offer(k,batch or timber(r,need["log"])):
                    active.add("log")
                    break
        # Let Wendy focus on food while Winona can mine. A gold vein also
        # produces stone; don't send both actors toward the same ore source.
        local = dict(workers)
        if receive and _shift(row):
            local[MANAGER] = row
        for k,r in local.items():
            if not mined and k not in result and offer(k,_mining(r,k,restrictions.get(k,()),need,active,
                                                   pit_first=pit_first,local_only=True)):
                mined = True
                break
        if (not mined and MANAGER in local and "buddy3" in workers and "buddy3" not in result
                and _shift(workers["buddy3"])=="travel"
                and any(need[p] and p not in active for p in ("rocks","goldnugget"))
                and offer(MANAGER,_pick_handoff(rows,restrictions))):
            return result
        if not mined:
            for k,r in workers.items():
                if (k not in result and _shift(r)=="travel"
                        and offer(k,_mining(r,k,restrictions.get(k,()),need,active,pit_first=pit_first))):
                    break
        if need["log"] and "log" not in active:
            for k,r in workers.items():
                if (k not in result and _shift(r)=="travel" and not self.shift.skip(k,r,"log")
                        and offer(k,_logs(r,k,min(BATCH,need["log"])))):
                    break
        return result
