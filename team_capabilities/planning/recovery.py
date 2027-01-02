"""Optional recovery and spare kit choices for the current actor, never orders."""

from team_capabilities.perception.buddy_household import _qty, _valid

# Match shadow_counter/guard_rank. An axe or a tool equipped for work won't do.
WEAPONS = {"spear", "spear_wathgrithr", "spear_wathgrithr_lightning",
           "spear_wathgrithr_lightning_charged", "wathgrithr_shield", "hambat"}
HELMETS = {"footballhat", "wathgrithrhat", "wathgrithr_improvedhat"}


def combat_kit(obs):
    bag = obs["buddy"]["inventory"]
    gear = [item for item in obs.get("equipment") or () if isinstance(item, dict)]
    held = {p for p in WEAPONS | HELMETS if _qty(bag.get(p))}
    # Inventory may include equipped items. Prefer actual gear records when seen.
    held.difference_update(item.get("prefab") for item in gear)
    usable = []
    for item in gear:
        p = item.get("prefab")
        if p not in WEAPONS | HELMETS or item.get("usable") is False:
            continue
        if any(_valid(item.get(k)) and item[k] <= 0 for k in ("durability", "durability_percent")):
            continue
        if p in HELMETS and _valid(item.get("armor_percent")) and item["armor_percent"] < .30:
            continue
        if p in WEAPONS and _valid(item.get("damage")) and item["damage"] < 34:
            continue
        held.add(p)
        usable.append(item)
    return held, usable


def reserve_options(obs, equipment):
    """Only a known, accessible chest is a potential supply, never worn armor."""
    held, usable = equipment
    available = {}
    for box in obs.get("containers") or ():
        if (box.get("prefab") != "treasurechest" or not box.get("contents_known")
                or box.get("reason") or not box.get("guid")):
            continue
        items = sorted({i["prefab"] for i in box.get("items") or ()
                        if i.get("prefab") in WEAPONS | HELMETS and _qty(i.get("count"))})
        if items:
            available[str(box["guid"])] = items
    equipped = [i["prefab"] for i in usable if i.get("equipped") and i.get("usable")]
    info = {"随身候选": sorted(held), "已装备": sorted(equipped)}
    if available:
        info["公箱候选需取出验耐久"] = available
    need = []
    for category, label in ((WEAPONS, "武器"), (HELMETS, "头盔")):
        if not held & category:
            need.append(label)
    if need:
        info["个人缺口"] = need
    if any(i["prefab"] in HELMETS and _valid(i.get("armor_percent"))
           and i["armor_percent"] < .5 for i in usable):
        info["换装"] = "头盔余量不足一半，可提前补备，别按满甲估算。"
    info["营地备件"] = ("自己先备齐，再查公箱是否有额外一矛一盔。缺件且有余料时可做、存、报箱号。"
                       "队友在用的装备不算备用，取出后验耐久。")
    if obs["buddy"].get("prefab") == "wathgrithr":
        bag = obs["buddy"]["inventory"]
        info["再做战盔缺料"] = {p: 2 - _qty(bag.get(p)) for p in ("goldnugget", "rocks")
                                if _qty(bag.get(p)) < 2}
    return info


def health_options(obs, free):
    b = obs["buddy"]
    hp, cap = b.get("health"), b.get("health_max")
    if not (_valid(hp) and _valid(cap) and cap > 0):
        return
    if _valid(b.get("health_cap")) and b["health_cap"] > 0:
        cap = min(cap, b["health_cap"])
    if not 0 < hp < cap:
        return
    gap = cap - hp
    info = {"可恢复生命": round(gap, 1)}
    meds = {i["prefab"]: round(min(gap, i["health_delta"]), 1) for i in obs.get("healers") or ()
            if free[i.get("prefab")] and _qty(i.get("count")) and not i.get("container_guid")
            and _valid(i.get("health_delta")) and i["health_delta"] > 0}
    if meds:
        info["随身治疗单份实补"] = meds
    heals = {}
    for item in obs.get("foods") or ():
        p = item.get("prefab")
        gain = item.get("health_delta")
        if (not free[p] or not _qty(item.get("count", 1)) or item.get("container_guid")
                or item.get("spoiled") or item.get("stale") or item.get("freshness") in ("spoiled", "stale")
                or not _valid(gain) or gain <= 0 or not _valid(item.get("sanity_delta"))):
            continue
        heals[p] = [round(min(gap, gain), 1), item["sanity_delta"]]
    if heals:
        info["可选单份实补生命及理智变化"] = dict(sorted(heals.items(), key=lambda kv: -kv[1][0])[:4])
    info["权衡"] = ("伤重先脱战、止饿，核查可用治疗品。受伤且能吃时比较烤番茄、烤土豆和熟食。"
                  "低理智留意生蓝菇与怪物肉代价，同一份食物只算一次。")
    return info


def recovery_options(obs, info, free, equipment):
    """Compare observed recovery sources to the remaining light-period drain."""
    actor = obs["buddy"]
    now, cap = actor["sanity"], actor["sanity_max"]
    forecast = now - info.get("至天亮地表有光基础消耗", 0)
    if "至天亮地表有光基础消耗" in info:
        info["仅计基础消耗至天亮百分比"] = round(max(0, forecast) * 100 / cap, 1)
    if forecast > .45 * cap:
        return
    info["提前准备"] = ("先看随身可用物和未解锁的实用原型（首次通常+15）。"
                      "没有现成恢复物时，比较同行程采集与返营制餐，空搜就换办法。")
    hats = [e["prefab"] for e in obs.get("equipment") or () if e.get("usable")
            and e.get("prefab") in ("tophat", "flowerhat", "walrushat") and not e.get("equipped")]
    if hats:
        info["脱战后可换"] = sorted(set(hats))
    if free["meat"] or free["smallmeat"]:
        info["备粮"] = "正餐有保证再晾余肉，大肉干回15、小肉干回10，怪物肉干扣5。"
    if actor.get("prefab") == "wathgrithr":
        info["恢复途径"] = "可通过安全战斗回理智和血。先算口粮，烤怪物肉仍扣10理智，能做肉丸时比较两者。"
    else:
        info["恢复途径"] = "按本人饮食核对番茄加两胡萝卜加冰、两土豆加蒜加浆果等回33的锅菜。"
    if forecast <= .25 * cap or any(e.get("prefab") in ("crawlinghorror", "terrorbeak")
                                    for e in obs.get("enemies") or ()):
        held, _ = equipment
        info["影怪"] = ("单只锁定自己、血量和退路够时可短闪反击，夜里先确保火边走位有光。"
                       "击杀者基础恢复爬行恐惧15、恐怖尖喙33，不追瞬移。"
                       if held & WEAPONS and held & HELMETS else
                       "缺合格武器或头盔，先脱险回光源，核对备用装备。")
