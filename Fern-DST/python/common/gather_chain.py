"""Small, observed harvesting batches. The native executor rechecks each target."""
import math

from common.task_timing import number

STAPLES = frozenset("log pinecone acorn twigs cutgrass cutreeds flint goldnugget rocks nitre ice charcoal "
                    "silk spidergland berries berries_juicy carrot petals froglegs meat smallmeat monstermeat drumstick".split())


PACKS = frozenset(("backpack","piggyback","krampus_sack","icepack"))


def ground_pack(o):
    """A freshly made pack may fall at the builder's feet when body armour is worn."""
    if (o.get("perception") or {}).get("hazards") or o.get("escape") or o.get("guarding"):
        return
    claimed = set(o.get("_team_claimed_guids") or ())
    candidates = [item for item in o.get("nearby") or ()
                  if item.get("kind") == "pickup" and item.get("prefab") == item.get("product") == "backpack"
                  and type(item.get("guid")) is int and item["guid"] > 0 and item["guid"] not in claimed
                  and not any(item.get(k) for k in ("private","reserved","owner","owner_guid","container_guid"))
                  and isinstance(item.get("distance"),(int,float)) and 0 <= item["distance"] <= 6
                  and number(item.get("x")) and number(item.get("z"))]
    return min(candidates, key=lambda item:(not item.get("can_take"),item["distance"]), default=None)


def autumn_night_mobile(o, *, min_hunger=.4):
    """Allow short hands-free errands only with measured light through dawn."""
    w, b = o.get("world") or {}, o.get("buddy") or {}
    left = w.get("seconds_until_next_phase")
    if (w.get("season") != "autumn" or w.get("phase") != "night"
            or w.get("israining") or w.get("issnowing") or w.get("iscave") or w.get("is_cave")
            or not number(left) or left < 5 or not o.get("bound") or o.get("is_self")
            or o.get("escape") or o.get("guarding") or b.get("dead") or b.get("freezing") or b.get("overheating")
            or any(e.get("targeting_buddy") or e.get("hostile") for e in o.get("enemies") or ())
            or any(h.get("prefab") != "abigail" for h in (o.get("perception") or {}).get("hazards") or ())):
        return False
    for stat, minimum in (("health", .45), ("sanity", .35), ("hunger", min_hunger)):
        value, cap = b.get(stat), b.get(stat + "_max")
        if not number(value) or not number(cap) or cap <= 0 or value < minimum * cap:
            return False
    if w.get("isfullmoon") is True and b.get("in_light") is True:
        return True
    # Do not count a spare in the backpack as active light. A new torch lasts 75s.
    for item in o.get("equipment") or ():
        fuel = item.get("fuel_percent")
        duration = {"torch": 75, "lantern": 468, "minerhat": 468}.get(item.get("prefab"))
        if (duration and item.get("usable") and item.get("equipped") and number(fuel)
                and 0 < fuel <= 1 and duration * fuel >= max(15, left + 5)):
            return True
    return False


def public_node(row, *, products=STAPLES):
    return (row.get("kind") in ("pick","pickup") and row.get("can_take") is True
            and row.get("product") in products and type(row.get("guid")) is int and row["guid"]>0
            and not any(row.get(k) for k in ("container_guid","private","owner","owner_guid","reserved"))
            and all(number(row.get(k)) for k in ("x","z")))


def _close(first,row):
    return (row["guid"]!=first["guid"] and math.hypot(first["x"]-row["x"],first["z"]-row["z"])<=4)


def valid_batch(nearby,args):
    ids=args.get("follow_guids")
    if (not isinstance(ids,list) or len(ids)>3 or any(type(g) is not int for g in ids)
            or len(set(ids))!=len(ids) or type(args.get("goal_count")) is not int
            or not 1<=args["goal_count"]<=1000):
        return False
    nodes={r["guid"]:r for r in nearby if public_node(r)}
    first=nodes.get(args["target_guid"])
    return bool(first and first["product"]==args.get("main_product")
                and all(g in nodes and _close(first,nodes[g]) for g in ids))


def batch(o,args,blocked,*,target=None,sweep=None):
    b=o.get("buddy") or {}
    slots=b.get("free_slots")
    if (o.get("escape") or b.get("dead") or b.get("freezing") or b.get("overheating")
            or (o.get("world") or {}).get("phase")=="night" or (b.get("health") or 0)<25
            or (b.get("hunger") or 0)<25 or type(slots) is not int or slots<=1):
        return args
    nodes={r["guid"]:r for r in o.get("nearby") or () if public_node(r) and r["guid"] not in blocked}
    first=nodes.get(args["target_guid"])
    if not first:
        return args
    inv=b.get("inventory") or {}
    main=first["product"]
    if target is not None:
        if (target.get("type")!="inventory" or target.get("prefab")!=main
                or any(k in target for k in ("pickup_guid","recipe_id","source_prefabs","source_prefab"))):
            return args
        goal=target.get("count")
        if type(goal) is not int or not 1<=goal<=1000:
            return args
    elif sweep:
        goal=1000
    else:
        return args
    choices=[]
    avoid=set(o.get("_unsafe_products") or ()) | set(o.get("_team_claimed_products") or ())
    for row in nodes.values():
        p=row["product"]
        if not _close(first,row) or p in avoid:
            continue
        if sweep and (row["kind"]!="pickup" or row["guid"] in sweep["seen"]
                      or math.hypot(row["x"]-sweep["x"],row["z"]-sweep["z"])>5):
            continue
        choices.append((p!=main,not inv.get(p),math.hypot(first["x"]-row["x"],first["z"]-row["z"]),row["guid"]))
    follow=[]
    new={main} - set(inv)
    remaining=goal-inv.get(main,0)-1
    limit=min(3,sweep["left"]-1) if sweep else 3
    for _,_,_,guid in sorted(choices):
        if len(follow)>=limit:
            break
        p=nodes[guid]["product"]
        if p==main and remaining<=0:
            continue
        if not inv.get(p) and p not in new:
            if len(new)>=slots-1:
                continue
            new.add(p)
        follow.append(guid)
        remaining-=int(p==main)
    return dict(args,follow_guids=follow,main_product=main,goal_count=goal) if follow else args
