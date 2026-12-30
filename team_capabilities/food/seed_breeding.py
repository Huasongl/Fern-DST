"""Early seed trials and closed-loop seed multiplication at an observed home."""
from collections import Counter


def prepare(row, fixtures, home):
    o = row["observation"]
    b, f, w = o["buddy"], o["farm"], o["world"]
    member = row["household"]["members"]["buddy2"]
    inv = Counter(b.get("inventory") or {})
    free = (inv & Counter(member.get("available") or {})) - Counter(row.get("_lab_hold") or {})
    # Seed stock is held against transfers but can be spent on the owner's farm.
    unreserved = inv - Counter(member.get("reserved") or {})
    # Local farm use only. The household stops offering supplies to others
    # at half hunger. Preserve reservations, light and science materials.
    if (row.get("_independent_cook") and b.get("prefab") == "wickerbottom"
            and (row["household"].get("alerts") or {}).get("buddy2") == "先解决口粮"
            and b.get("hunger", 0) >= .50 * (b.get("hunger_max") or 150)):
        from team_capabilities.perception.buddy_household import KEEP
        own = unreserved - Counter(KEEP) - Counter(row.get("_lab_hold") or {})
        for product in ("boards", "rope", "flint", "log", "cutgrass", "twigs"):
            free[product] = own[product]
    for name, qty in unreserved.items():
        if name=="seeds" or name.endswith("_seeds"):
            free[name]=qty
    recipes = o.get("recipes") or {}
    caps = o.get("capabilities") or ()
    equipped = {v["prefab"] for v in o.get("equipment") or () if v.get("usable", True) and v.get("prefab")}
    seeds = sum(n for k,n in free.items() if k=="seeds" or k.endswith("_seeds"))
    plots = f.get("fields",0)
    tile = f.get("tile") or {}
    counts = Counter(tile.get("counts") or {})
    opts = {p["action"]:p for p in f.get("options") or () if p.get("action")}
    def plot(kind):
        return dict(type="farm_plot", plot_id=opts[kind]["id"])
    def craft(name):
        r = recipes.get(name) or {}
        if (not r.get("supported") or r.get("product")!=name or not r.get("ready")
                or name in equipped or (inv[name] and name not in ("papyrus","rope","boards"))):
            return
        if not r.get("buffered"):
            if not r.get("ingredients") or any(free[v["prefab"]]<v["count"] for v in r["ingredients"]):
                return
        if r.get("placement"):
            if "place" in caps:
                return dict(type="structure", recipe_id=name, prefab=name,x=home["x"],z=home["z"],radius=6)
        elif "craft" in caps:
            return dict(type="inventory",recipe_id=name,prefab=name,count=inv[name]+1)

    if "farm_birdloot" in opts and (b.get("free_slots",1) or inv[opts["farm_birdloot"].get("material")]):
        return plot("farm_birdloot")
    if "farm_birdstore" in opts:
        return plot("farm_birdstore")
    if "farm_birdcheck" in opts and b.get("free_slots",2)>=2:
        return plot("farm_birdcheck")

    # Refine only an affordable tool chain, with a reserve for emergency lighting.
    def tool(name, boards, rope):
        if inv[name] or name in equipped:
            return
        t = craft(name)
        if t:
            return t
        rec = recipes.get(name) or {}
        if not rec.get("supported") or not (rec.get("known") or rec.get("can_prototype")):
            return
        if free["boards"]<boards and free["log"]>=4:
            return craft("boards")
        if free["rope"]<rope and free["cutgrass"]>=3:
            return craft("rope")

    def gather(needs):
        from team_capabilities.camp.buddy_camp_steward import _site_gather
        short = {p: inv[p]+n-free[p] for p,n in needs.items() if free[p]<n}
        return _site_gather(row,short)

    if (not plots and seeds and w["season"] in ("autumn","spring") and
            (w.get("remaining_days_in_season") or 0)>3 and not f.get("site_blocked")):
        if inv["farm_plow_item"] or "farm_plow_item" in equipped:
            return
        needs = {"flint": 2, "log": 4*max(0, 3-free["boards"]), "cutgrass": 3*max(0, 2-free["rope"])}
        return gather(needs) or tool("farm_plow_item",3,2)
    if not plots:
        return
    if (f.get("dry") and not f.get("empty_can") and not ({"wateringcan","premiumwateringcan"} & equipped)
            and not inv["wateringcan"] and not inv["premiumwateringcan"]):
        can = recipes.get("wateringcan") or {}
        costs = {v["prefab"]:v["count"] for v in can.get("ingredients") or ()}
        t = tool("wateringcan",costs.get("boards",0),costs.get("rope",0))
        if t:
            return t
        if can.get("supported") and (can.get("known") or can.get("can_prototype")):
            missing = dict(costs)
            for refined,raw,units in (("boards","log",4),("rope","cutgrass",3)):
                short=max(0,missing.pop(refined,0)-free[refined])
                if short:
                    missing[raw]=missing.get(raw,0)+units*short
            t=gather(missing)
            if t:
                return t
    if f.get("need_hammer") or f.get("need_shovel"):
        t = craft("hammer" if f.get("need_hammer") else "shovel")
        if t:
            return t
    if f.get("need_hoe") or (not f.get("grid") and seeds and not f.get("hoe_equipped")
                              and not f.get("empty_mounds") and tile.get("plants",0)<8):
        t = craft("farm_hoe")
        if t:
            return t
        hoe = recipes.get("farm_hoe") or {}
        if (not inv["farm_hoe"] and "farm_hoe" not in equipped and "craft" in caps
                and hoe.get("supported") and hoe.get("product") == "farm_hoe"
                and (hoe.get("known") or hoe.get("can_prototype") or hoe.get("ready"))):
            t = gather({v["prefab"]:v["count"] for v in hoe.get("ingredients") or ()})
            if t:
                return t

    cage = f.get("cage")
    if cage=="empty":
        if "farm_birdset" in opts and free["birdtrap"]:
            return plot("farm_birdset")
        if "farm_birdbait" in opts and free["seeds"]>1:
            return plot("farm_birdbait")
        if not f.get("bird_held") and not f.get("bird_trap"):
            t = craft("birdtrap")
            if t:
                return t
    if cage=="occupied":
        for crop in ("potato","tomato","asparagus","garlic","pumpkin","onion"):
            action = "farm_bird"+crop
            if (action in opts and free[crop] and counts[crop]+inv[crop+"_seeds"]<4
                    and (free[crop]>1 or member.get("hunger_points",0)>=25)
                    and not row["household"].get("alerts")):
                return plot(action)
        need = tile.get("demand") or []
        have = tile.get("nutrients") or []
        if ("farm_birdseeds" in opts and free["seeds"]>8 and len(need)==len(have)==3
                and need[2]>have[2] and not (inv["guano"] or inv["poop"])):
            return plot("farm_birdseeds")

    # Autonomous fallback only for trials. Deliberate AI production runs
    # may use a book on named crops after accepting loss of giant eligibility.
    if f.get("trial_only") and not f.get("hazardous_weed") and not f.get("dry") and not f.get("untended"):
        if "use_inventory_item" in caps and b.get("sanity",0)>max(100,.6*b.get("sanity_max",250)):
            for book in ("book_horticulture","book_horticulture_upgraded"):
                if free[book]:
                    return dict(type="use_inventory_item",prefab=book)
    buildings = {v.get("prefab") for v in fixtures}
    # Crop plots have priority over spending the last seeds on infrastructure.
    need_cage = not cage and "birdcage" not in buildings and "researchlab2" in buildings and free["seeds"]>=3
    need_book = (not inv["book_horticulture"] and not inv["book_horticulture_upgraded"]
                 and free["seeds"]>=6 and free["poop"]>=5 and (not counts or f.get("trial_only")))
    if need_book or need_cage:
        if free["papyrus"]<2:
            return craft("papyrus")
        return craft("birdcage" if need_cage else "book_horticulture")
