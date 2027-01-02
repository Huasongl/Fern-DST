"""Describe trade-offs by observed character. Never assign jobs or unlock actions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CharacterProfile:
    name: str
    contribution: str
    play: str
    conditional: str


PROFILES = {
    "wathgrithr": CharacterProfile(
        "女武神·薇格弗德", "保障肉食，发挥战斗和专属装备优势，兼顾营地缺的金石和肉类。",
        "女武神主要吃肉和可食用的特殊点心，普通果蔬可作锅料。基础攻击倍率1.25，自带25%吸收。"
        "攻击有效敌人有机会恢复生命和理智，不能靠战斗补饱。低饱食提高找肉的价值，仍可狩猎。"
        "专属战矛、战盔本身不需要科学机器，金矿能同时支持备战和建家。"
        "比较现成肉、可打的猎物、可用渔具和备装成本。高脚鸟可从外围引开，观察多只攻击时机和退路。普通蛙可顺路近战，"
        "无猎物时比较其他来源。接战须现场确认，遇混群、危险地形或重伤考虑脱离。"
        "拿到生肉后根据火源、木材、草和伤势权衡就地烤、带回下锅或留作储备。",
        "战歌依赖可用动作、歌曲和战斗激励值。未确认时不计入队伍战力。",
    ),
    "wendy": CharacterProfile(
        "温蒂", "利用阿比盖尔的掩护取得食物和制作材料，结合队友需要推进科技或补给。",
        "温蒂基础攻击倍率0.75，夜晚和负面光环造成的理智损耗较低。阿比盖尔擅长应付成群的小怪，"
        "被姐姐施加易伤的目标更适合协同攻击。看花是否还在、姐姐是否到场及其实际状态，"
        "比较独自行动与协同战斗的收益。蛙腿能吃，蛛丝能做渔具和帐篷，蜘蛛的怪物肉与普通大肉用途不同。"
        "姐姐倒下会损失理智，缺掩护时可转去建家、采集或探图。",
        "花在包里不代表姐姐已参战。灵体药剂和技能效果要看实物、解锁和可用动作。",
    ),
    "wickerbottom": CharacterProfile(
        "薇克巴顿", "用科技优势独自探图、找矿找牛、准备护甲武器和路粮，能自给再发展农田与理智补给。",
        "薇克巴顿不能靠睡觉恢复。考虑摘花、烤绿蘑菇或烤蓝蘑菇等理智来源，结合生命代价与新鲜度，"
        "拒吃腐坏食物。个人科学加成一级，就算营地没一本，也值得先查锅、铲子或耕地机配方，队友不共享加成。"
        "种子、纸张、肥料和农具有条件时可形成长期供给，缺条件时比较其他建设机会。",
        "变黄的食物充饥收益低，按随身可吃的实际增量安排下一餐。园艺书可催长生长期植株，"
        "优先比较施肥、自然再生与读书代价，读书可能影响巨型作物。已读还要复查成熟和入包。",
    ),
    "winona": CharacterProfile(
        "薇诺娜", "发挥制作和工程优势，把分散材料转成营地设施，减少重复劳动。",
        "薇诺娜擅长快速制作和工程建设，饥饿会影响制作效率。检查材料在谁身上、科技和工具是否就绪，"
        "快速制作可能额外消耗饱食，同处连续加工有利于摊薄开销。权衡就地加工、顺路补料和营地施工。"
        "胶带需要草和蛛丝，与渔具、帐篷有材料竞争。",
        "投石机和聚光灯需要供电。只有配方、动作与供电都可用才把它们计入防御和照明，技能升级另行确认。",
    ),
}


def character_play(row):
    from team_capabilities.food.meal_value import food_choices
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    who = b.get("prefab")
    profile = PROFILES.get(who)
    if profile is None:
        profile = CharacterProfile(who or "待确认", "按实测能力和营地缺口选择工作。",
                                   "根据当前人物实际可吃的食物、专属配方和可执行动作选择目标。不继承原角色的能力。",
                                   "尚无专用资料。只使用现场已核实的能力。")
    result = dict(当前角色=who, 角色名=profile.name, 建家机会=profile.contribution,
                  玩法=profile.play, 条件能力=profile.conditional)
    if choices := food_choices(o):
        result["个人用餐参考"] = choices
    result["可用装备"] = sorted({e["prefab"] for e in o.get("equipment") or ()
                                  if e.get("prefab") and e.get("usable")})
    if who == "wickerbottom":
        result["说话节奏"] = (
            "第一人称，温和、略好胜，遇到转折可以马上接话。试之前小声打赌，忙时留白，"
            "结果核实后才惊喜或一本正经地自嘲。一次选一拍，别按顺序套话。"
            "自主任务没新话时 reply 填（不说话），玩家提问和危险提醒直接说。"
        )
        library = o.get("library") or {}
        result["园艺与恢复"] = dict(
            可用物品动作="use_inventory_item" in (o.get("capabilities") or ()),
            随身园艺书=library.get("books"), 附近催长候选=library.get("garden"),
            新鲜待烤蘑菇=library.get("fresh_caps"), 可烤桦栗果=o.get("can_roast_acorn"),
            说明="读书前看 reader、uses、above_floor 和 candidates，settling 时复查生长。"
                 "有新鲜蓝绿蘑菇时，在近火处用熟品名 blue_cap_cooked 或 green_cap_cooked 下 eat 一份，烤熟回理智，不补饱食。")
    if who == "wendy":
        result["姐姐状态"] = dict(已召唤=o.get("sister_summoned"), 就绪=o.get("sister_ready"),
                                  主动模式=o.get("sister_active"), 交战目标=o.get("sister_target"),
                                  生命=o.get("sister_health"), 生命上限=o.get("sister_health_max"),
                                  距离=o.get("sister_distance"), 自动协猎未就绪原因=o.get("sister_reason"),
                                  本次载入累计命中=o.get("sister_combat_hits"))
    if who == "wathgrithr":
        from copy import deepcopy
        from team_capabilities.planning.wathgrithr_outlook import WATHGRITHR_EXCLUSIVE_RECIPES

        result["装备配方就绪"] = {
            p: rec.get("ready") for p, rec in (o.get("recipes") or {}).items()
            if isinstance(rec, dict) and (p in WATHGRITHR_EXCLUSIVE_RECIPES or p.startswith("battlesong_"))
        }
        result["舞台与战歌"] = dict(
            deepcopy(o.get("wathgrithr_stage") or {}),
            可用物品动作="use_inventory_item" in (o.get("capabilities") or ()),
            说明="先核对 wathgrithr_stage 的 inspiration、available_slots、active_songs 和 singable_now，确认可唱再用 use_inventory_item。")
    return result


def current_actor(row, slot, name, profile):
    """Give each individual planner an unambiguous self even on a resumed turn."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    result = dict(控制对象=slot, 称呼=name, 角色=profile["角色名"], 当前角色=profile["当前角色"],
                  建家机会=profile["建家机会"])
    result["自身状态"] = {k: b[k] for k in ("health","health_max","hunger","hunger_max","sanity","sanity_max")
                          if k in b}
    # Only the actor-specific edible list has passed the game's dietary checks.
    if "foods" in o:
        result["随身可吃"] = [{k: f[k] for k in ("prefab","count","freshness","hunger_delta","health_delta","sanity_delta")
                               if k in f} for f in o.get("foods") or () if f.get("prefab")]
    return result
