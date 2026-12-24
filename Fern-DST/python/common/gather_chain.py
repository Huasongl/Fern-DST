"""Small, observed harvesting batches. The native executor rechecks each target."""
import math

from common.task_timing import number

STAPLES = frozenset("log pinecone acorn twigs cutgrass cutreeds flint goldnugget rocks nitre ice charcoal "
                    "silk spidergland berries berries_juicy carrot petals froglegs meat smallmeat monstermeat drumstick".split())


def _public(row):
    return (row.get("kind") in ("pick","pickup") and row.get("can_take") is True
            and row.get("product") in STAPLES and type(row.get("guid")) is int and row["guid"]>0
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
    nodes={r["guid"]:r for r in nearby if _public(r)}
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
    nodes={r["guid"]:r for r in o.get("nearby") or () if _public(r) and r["guid"] not in blocked}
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
