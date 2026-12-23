"""Immediate pickup of visible, safe, unclaimed material."""
from team_capabilities.perception.safety import _number as num, safe_pick


def loose_supply(row,limits,radius=8):
    """Use the nearest visible matching drop only. No containers or blind search."""
    o=row["observation"]
    inv=o["buddy"].get("inventory") or {}
    if "collect" not in (o.get("capabilities") or []) or not isinstance(inv,dict):
        return
    near={}
    for item in o.get("nearby") or ():
        p=item.get("product")
        if p in limits and num(item.get("distance")) and item["distance"]>=0:
            if p not in near or item["distance"]<near[p]["distance"]:
                near[p]=item
    for p in limits:
        item=near.get(p)
        if (not item or item.get("kind")!="pickup" or not item.get("guid")
                or item.get("prefab")!=p or item["distance"]>radius
                or p in row.get("unsafe_products",()) or not safe_pick(o,item)
                or not num(inv.get(p,0)) or inv.get(p,0)>=limits[p]):
            continue
        return dict(type="inventory",prefab=p,count=inv.get(p,0)+1,allow_search=False)
