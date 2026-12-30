"""Read-only field, loot and meal accounting for the solo Wickerbottom run."""


def field_grid(farm):
    result = []
    verified = farm.get("verified") or {}
    for plot in verified.get("last_plots") or ():
        cells = {}
        for value in plot.get("cells") or ():
            slot, _, kind = str(value).partition(":")
            if slot in "123456789" and len(slot) == 1 and kind:
                cells.setdefault(int(slot), []).append(kind)
        result.append({
            "田心": [plot.get("x"), plot.get("z")], "上次完整观察日": plot.get("day"),
            "需到场复查": farm.get("field_view") != "full",
            "未见占位": [i for i in range(1, 10) if i not in cells],
            "已有土堆": [i for i, kinds in cells.items() if kinds == ["farm_soil"]],
            "缺水": plot.get("dry_cells"), "待照料": plot.get("tend_cells"),
            "待辨认清理": plot.get("clear_cells"),
            "多重占位": [i for i, kinds in cells.items() if len(kinds) > 1],
        })
    return result


def loot_check(row):
    obs = row["observation"]
    history = row.get("role_history") or []
    old = history[-1].get("inventory") if history else None
    now = (obs.get("buddy") or {}).get("inventory") or {}
    drops = ("meat", "monstermeat", "gears", "horn", "beefalowool", "houndstooth", "pigskin", "silk")
    delta = None if not isinstance(old, dict) else {
        k: now.get(k, 0) - old.get(k, 0) for k in drops if now.get(k, 0) != old.get(k, 0)}
    seen = [item for item in obs.get("nearby") or ()
            if item.get("kind") == "pickup" and item.get("product") in drops]
    return {"较上次背包净变化": delta, "地面可见": [
        {k: item[k] for k in ("guid", "product", "distance", "can_take") if k in item}
        for item in seen[:12]], "附近蜘蛛": sum(
            str(e.get("prefab", "")).startswith("spider") for e in obs.get("enemies") or ())}


def review(row, servings, safety):
    """Count only accessible food. Never spend the same portion on two meals."""
    obs = row["observation"]
    actor, world = obs["buddy"], obs.get("world") or {}
    farm = obs.get("farm") or {}
    night = world.get("phase") == "night"
    hunger = actor.get("hunger")
    need = max(0, 75 - hunger) if isinstance(hunger, (int, float)) else None
    available = servings["可补饱食"]
    pots = [p for p in (obs.get("camp_work") or {}).get("fixtures") or ()
            if p.get("prefab") == "cookpot"]
    gaps = {key: round(target - actor[key], 1)
            for key, target in (("health", 90), ("hunger", 75), ("sanity", 125))
            if isinstance(actor.get(key), (int, float)) and actor[key] < target}
    return {
        "阶段": "夜间初检，仍可补救" if night else "日间盘点",
        "当前相位剩余秒": safety["当前相位剩余秒"],
        "夜间照明待核": night and safety["照明防耗尽预警"],
        "距入冬三值目标": gaps,
        "随身即食": available,
        "留150后当餐可用": round(max(0, available - 150), 1),
        "当餐补到75另留150至少缺": round(max(0, 150 + need - available), 1) if need is not None else None,
        "锅内另核": [{k: p[k] for k in ("building_id", "phase", "product") if k in p} for p in pots],
        "九格": field_grid(farm), "战后": loot_check(row),
    }
