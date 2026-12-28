"""Turn observed outcomes into bounded, role-local skill notes. No log text is executable."""
from __future__ import annotations

from collections import Counter
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

from team_capabilities.planning.solo_build import skill_root

BASE = Path(__file__).resolve().parents[2]
SKILL = skill_root(BASE)
ROOT = BASE / "logs/solo_lab"
ROLES = {"wathgrithr": "女武神", "wickerbottom": "薇克巴顿", "wendy": "温蒂"}
RECIPES = {"researchlab", "researchlab2", "cookpot", "firepit", "tent", "icebox",
           "farm_plow", "farm_soil", "dryingrack", "treasurechest"}
PREY = ("frog", "rabbit", "spider", "tallbird", "mole", "perd", "beefalo")
MEALS = ("plantmeat", "plantmeat_cooked", "monstermeat", "cookedmonstermeat",
         "meat", "cookedmeat", "smallmeat", "cookedsmallmeat", "froglegs", "froglegs_cooked",
         "drumstick", "drumstick_cooked", "meatballs", "bonestew", "fishmeat", "fishmeat_small",
         "perogies", "baconeggs", "tallbirdegg")
FOOD_ITEMS = (*MEALS, "berries", "berries_cooked", "berries_juicy", "berries_juicy_cooked",
              "carrot", "carrot_cooked", "seeds", "seeds_cooked", "petals", "acorn", "acorn_cooked",
              "blue_cap", "green_cap", "blue_cap_cooked", "green_cap_cooked")
NOTES = {
    "rabbitking": "敌对兔王曾锁定我。猎兔会累积招来兔王的风险，跨天仍在。若上次一打兔子就遭追击，这轮先比较其他猎物、可捡肉和安全退路，避免重复同一条失败路径。",
    "fire_contact": "原生生命组件曾报告火焰接触。查看撤离、照明和血量变化，勿在热营火边堆放易燃物。",
    "dark": "夜间实测脚下无光。白天预留做火把的草和树枝，黄昏确认能装备。到营地也要核对脚下亮度和燃料。",
    "dead": "这一轮出现死亡。核对危险来源、可用防具、脱险路线和夜间照明，不能只按目的地选择路径。",
    "starved": "饱食见底。取得可吃食物后及时吃，需加工时同时解决火和燃料。不要用找食任务的完成代替吃到。",
    "no_meat": "低饱食时未见随身肉食。保留矿区和装备主线，路上能直接兑现的单只猎物和掉落物优先比较。到巢后核对活鸟。",
    "locked": "进食受阻曾连带锁住采矿。不要让独立的补餐成为挖金的前置。",
    "mind": "理智偏低。白天留意沿路花和火源，标记能烤的绿蓝蘑菇，先查生命代价。不要派睡眠。",
    "alone": "这一天没看到姐姐就绪。确认花和召唤动作再估算战力，独自时先做能完成的建设和补给。",
    "fuel": "已经拿到炭，还没有见到锅。确认到底拿了几块，够六块就核对石砖、树枝和科技。不要反复烧树。",
    "pot": "见到过锅。下次有锅先比较现成食材搭配，烹饪完成后取菜并核对饱食变化。",
    "spear": "实际见过战矛。下一趟出发前先核对手中武器、耐久和猎场线索，避免重复攒金。",
    "sister": "观察过姐姐就绪。可按当前战力争取食物和蛛丝，交战结束及时核实掉落。",
    "assisted": "记录到姐姐实际命中。结合目标、掉落与背包变化确认收获，不能直接算作击杀或吃到肉。",
    "calm": "观察到理智回升。复用前先确认当时用的物品与实际回升量，不能仅凭采集记为恢复。",
}
LABELS = {"rabbitking":"兔王追击","fire_contact":"接触火焰","dark":"夜间无光","dead":"倒下","starved":"饱食归零","no_meat":"肉食告急",
          "locked":"进食卡采矿","mind":"理智偏低","alone":"未见姐姐就绪","fuel":"有炭未见锅",
          "pot":"见到锅","spear":"有战矛","sister":"姐姐就绪","assisted":"姐姐命中","calm":"理智回升"}

def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + "." + str(os.getpid()) + ".tmp")
    tmp.write_text(text, encoding="utf8")
    # Windows readers can momentarily deny delete sharing on status.json.
    # Keep the previous complete snapshot until atomic replacement succeeds.
    for delay in (0.025, 0.05, 0.1, 0.2, 0.4, None):
        try:
            tmp.replace(path)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)

def dump(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))

def read(path, default):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default

def prior_evidence(role, reports):
    """Only keep confirmed days in world history. Retry outcomes are experiments."""
    rows = [r for r in reports if r.get("role")==role and not r.get("interrupted")
            and type(r.get("day")) is int and type(r.get("passed")) is bool]
    passed = [r for r in rows if r["passed"]]
    day = max((r["day"] for r in passed),default=0) + 1
    sites = {site for r in passed for site in r.get("buildings_seen",[]) if site in RECIPES}
    notes = []
    if sites:
        notes.append("- 已通过的日子见过 " + "、".join(sorted(sites)) +
                     "。只代表曾看见，先查当前 places 记录和距离，再判断是否要重建。")
    kills = passed[-1].get("planning",{}).get("killed_rabbit") if passed else None
    if type(kills) is int and kills > 0:
        notes.append(f"- 上一通过日有 {kills} 次猎兔击杀回执。次日继续猎兔也可能招来敌对兔王。")
    retries = [r for r in rows if not r["passed"] and r["day"]==day]
    if retries:
        last = retries[-1]
        plan = last.get("planning",{})
        amounts = [f"{label} {plan[k]}" for k,label in
                   (("killed_rabbit","击杀兔子"),("receipt_food_eaten","进食"),
                    ("receipt_enemy_targeting","敌情拦截")) if type(plan.get(k)) is int and plan[k]>0]
        detail = "上轮回执包括" + "、".join(amounts) + "。" if amounts else ""
        notes.append(f"- 今天有 {len(retries)} 次未通过。{detail}回档前的库存和位置已失效，比较其他有现场依据的方案。")
        # Trial outcomes help compare tactics, but they cannot establish current stock or locations.
        meals = Counter()
        empty_probes = 0
        for row in retries:
            results = row.get("planning",{})
            for food in FOOD_ITEMS:
                count=results.get("ate_"+food)
                if type(count) is int and count>0:
                    meals[food]+=1
            scan=row.get("daily_scan",{})
            dist=scan.get("den_distance",{}).get("spiderden")
            if (type(dist) in (float,int) and 0<=dist<=6 and "spider" not in scan.get("prey_distance",{})
                    and not results.get("killed_spider")):
                empty_probes+=1
        if meals:
            notes.append("- 同日重试中吃到过的食物与轮次数（非份数）：" +
                         "、".join(f"{food} {count}" for food,count in meals.most_common(4)) +
                         "。吃过仍未过夜，取得第一份时也要考虑下一顿。")
        if empty_probes:
            notes.append(f"- 已有 {empty_probes} 轮靠近蜘蛛巢六单位内，当天仍没观测到普通活蜘蛛。"
                         "仅看见巢时，比较换食源的收益，现场发现活猎物再评估。")
    return notes

def compose(role, reports):
    if role not in ROLES:
        raise ValueError("Unknown role")
    from team_capabilities.planning.solo_build import solo_guide
    guide = solo_guide(SKILL, role)
    counts = Counter(k for r in reports if r["role"]==role for k in set(r["signals"]) if k in NOTES)
    recent = list(dict.fromkeys(k for r in reversed(reports) if r["role"]==role
                                for k in r["signals"] if k in NOTES))
    notes = prior_evidence(role, reports)
    notes.extend(f"- 观察到 {counts[k]} 轮 · {NOTES[k]}" for k in recent[:7])
    lessons = []
    for row in reversed(reports):
        if row["role"] != role:
            continue
        note = (row.get("analysis") or {}).get("next")
        if valid_note(note) and note not in lessons:
            lessons.append(note)
        if len(lessons) == 3:
            break
    notes.extend("- 此前复盘的试验建议，现场核实后再决定。" + note for note in lessons)
    return ("当前是单人生存，没有队友支援。以本次观测为准。\n\n" + guide +
            "\n\n## 历次观察与待验证建议\n" + ("\n".join(notes) if notes else "尚无实局复盘。") + "\n")


def valid_note(text):
    return (isinstance(text,str) and bool(re.fullmatch(r"[\u4e00-\u9fff，。！？、（）]{6,120}",text))
            and not re.search("指令|工具调用|提示词|系统消息|忽略|密码|密钥|文件|命令|脚本|代码|执行器|坐标|编号", text))


def reflect(attempt, day_record, previous):
    """A fresh, read-only reviewer receives typed observations only. Never pass through chat."""
    from team_capabilities.lab.controller import codex_command
    samples = []
    prior = None
    largest_losses = {}
    with (attempt/"frames.jsonl").open(encoding="utf8") as f:
        for line in f:
            frame = json.loads(line)
            if frame["day"] != day_record["day"]:
                continue
            facts = {k:frame.get(k) for k in ("phase","health","sanity","hunger","in_light",
                                               "free_slots","sister_hits_today","cooking_fire","temperature","taking_fire_damage",
                                               "on_web","torch_state")}
            facts["tasks"] = [{k:v for k,v in t.items() if isinstance(v,str) and
                               re.fullmatch(r"(?:action_failed:)?[a-z_]{1,44}",v)} for t in frame["tasks"][:5]]
            bag = frame.get("inventory") or {}
            facts["supplies"] = {k:bag[k] for k in ("log","cutgrass", *FOOD_ITEMS)
                                 if type(bag.get(k)) is int and bag[k]>0}
            # A busy dusk can push the entire morning out of the last 24 samples.
            # Keep adjacent observations, never infer an attacker or a food effect.
            if prior:
                for stat in ("health","sanity"):
                    if all(type(s[stat]) in (int,float) for s in (prior,facts)):
                        loss = prior[stat] - facts[stat]
                        if loss > largest_losses.get(stat,{}).get("loss",0):
                            largest_losses[stat] = dict(loss=loss,before=prior,after=facts)
            prior = facts
            if (not samples or samples[-1]["tasks"]!=facts["tasks"] or samples[-1]["phase"]!=facts["phase"]
                    or samples[-1].get("cooking_fire") != facts.get("cooking_fire")
                    or any(samples[-1].get(k)!=facts.get(k) for k in ("on_web","in_light","torch_state"))
                    or samples[-1]["health"] > facts["health"] or samples[-1]["hunger"] < facts["hunger"]):
                samples.append(facts)
    data = dict(review=day_record, changes=samples[-24:],largest_observed_losses=largest_losses,
                previous=[dict(day=r["day"],passed=r["passed"],signals=r["signals"]) for r in previous[-3:]])
    q = ("你是饥荒联机版单人生存测试的复盘员。仅按观测判断，不能把没看到说成没有，"
         "仅在 end.death_source 有记录时说明最后致命来源，不能推断此前受伤原因。lowest_hunger_scene 只代表首次观测到最低饱食的存活瞬间，"
         "仅列部分常见猎物和食物。harvest_distance 为可采距离，pickup_distance 为可捡距离，均未保证安全可达。"
         "rabbitking 表示当天敌对兔王曾锁定角色，receipt_enemy_targeting 汇总各类敌情拦截，不推断攻击者。"
         "daily_scan 是各类目标当天观测的最近距离，可能出现在不同时刻。torch_tree_samples 是同时见到可点树和可用火把的采样次数，"
         "不等于树的数量或派单机会。点燃、木炭入包、建筑落地和见过设施分开判断。"
         "ground_items_seen 是当天见过的可捡物种类，来源不明。"
         "pickup_receipt 仅表示针对该物的收集动作收到背包增长回执，数量看实测库存，实际入口看进食回执。"
         "web_entries 为原生踏网事件次数，web_samples 为踏网状态采样数，den_distance 是巢距离，均不证明活蛛出巢。"
         "torch_state 仅记录装备清单中可用火把的数量、手持情况与剩余最高燃料百分比。脚下是否有光看 in_light。"
         "检查此前的失败风险，特别是兔王追击，避免反复提出已经失败且条件未变的方案。"
         "女武神单独吃浆果、萝卜、桦栗果或烤桦栗果不能补餐。"
         "evaded 记录游戏本次避险指向的威胁，不能当作受击、击杀或致命来源。"
         "模组有空兔洞布陷阱和检查自设陷阱动作，但未验证活兔到可吃肉的处理，不能把它当即食来源。"
         "用当日角色视角提炼一条能在其他地图试验的玩法建议。"
         "核对缺观测、缺动作、执行受阻和策略失误，不能凭空添加能力。"
         "仅输出一个JSON对象，键为 finding（有证据的发现），next（下次调整与验证方式），"
         "gap（可能缺的模组能力或证据不足）。每个值只用中文与中文标点，六到一百二十字，无坐标编号。\n"
         +json.dumps(data, ensure_ascii=False))
    try:
        result = subprocess.run(codex_command()+["-"], input=q.encode("utf8"), cwd=attempt/"planner",
                                capture_output=True, timeout=100, check=True,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        obj = json.loads(result.stdout.decode("utf8"))
        if isinstance(obj,dict) and valid_note(obj.get("next")):
            return {k:obj[k] for k in ("finding","next","gap") if valid_note(obj.get(k))}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {}

def stats(path, offset=0, targets=None, pickups=None):
    counts = Counter()
    seen = set()
    pending = {}
    if path.exists():
        with path.open("rb") as f:
            f.seek(offset)
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                event = row.get("event")
                if event == "board":
                    counts["board_" + str(row.get("source"))] += 1
                elif event in ("model_ok","model_error","model_start"):
                    counts[event] += 1
                elif event == "action_queued" and row.get("action_id"):
                    if row.get("op")=="ignite_tree" and row["action_id"] not in pending and row["action_id"] not in seen:
                        counts["attempt_ignite_tree"] += 1
                    pending[row["action_id"]] = row
                elif event == "action_result" and row.get("action_id") and row["action_id"] not in seen:
                    seen.add(row["action_id"])
                    reason = row.get("reason")
                    req = pending.pop(row["action_id"], {})
                    if req and reason=="enemy_targeting" and row.get("status") in ("failed","interrupted"):
                        counts["receipt_enemy_targeting"] += 1
                    if row.get("status") == "completed":
                        recipe = req.get("recipe_id")
                        if req.get("op")=="place" and reason=="new_structure_observed" and recipe in RECIPES:
                            counts["built_"+recipe] += 1
                        if req.get("op")=="craft" and reason=="inventory_increased" and recipe in (
                                "heatrock","winterhat","beefalohat","earmuffshat","cutstone"):
                            counts["crafted_"+recipe] += 1
                        if req.get("op")=="ignite_tree" and reason=="tree_ignited":
                            counts["receipt_tree_ignited"] += 1
                        if req.get("op")=="fertilize" and reason=="fertilized":
                            counts["receipt_fertilized"] += 1
                        if reason == "target_killed" and req.get("op") == "attack":
                            prey = (targets or {}).get(req.get("target_guid"))
                            if prey in PREY:
                                counts["killed_"+prey] += 1
                        elif reason == "inventory_increased" and req.get("op") == "collect":
                            product = (pickups or {}).get(req.get("target_guid"))
                            if product in (*MEALS, "charcoal"):
                                counts["pickup_receipt_"+product] += 1
                        elif reason == "food_eaten":
                            if req.get("roast_requested"):
                                counts["ate_after_roast_request"] += 1
                            if row.get("eaten_prefab") in FOOD_ITEMS:
                                counts["ate_"+row["eaten_prefab"]] += 1
                    if ((row.get("status") == "completed" and reason in ("food_eaten","fuel_added","target_killed"))
                            or (row.get("status") == "failed" and reason in ("need_lit_fire","inventory_full",
                                                                         "no_deploy_site","out_of_order"))):
                        counts["receipt_"+reason] += 1
    return dict(counts)


def cooking_fire(obs):
    """Nearest observed hot campfire. Fuel alone cannot confirm permission to cook."""
    scan = obs.get("refueling") or {}
    if scan.get("available") is not True:
        return None
    choices = []
    for fire in scan.get("targets") or ():
        if fire.get("prefab") not in ("campfire","firepit") or fire.get("is_cold"):
            continue
        distance = fire.get("distance")
        if type(distance) not in (int,float) or not math.isfinite(distance) or distance < 0:
            continue
        info = dict(distance=round(distance,2),within_three=distance<=3)
        if type(fire.get("lit")) is bool:
            info["lit"] = fire["lit"]
        fuel = fire.get("fuel_percent")
        if type(fuel) in (float,int) and 0<=fuel<=1:
            info["fuel_percent"] = round(100*fuel)
        choices.append(info)
    return min(choices,key=lambda f:f["distance"],default={})

def food_scene(obs, frame):
    """A bounded snapshot from a live observation. Missing scans stay unknown."""
    scene = {k:frame[k] for k in ("phase","hunger","health","sanity","free_slots","cooking_fire") if k in frame}
    foods = MEALS if obs["buddy"]["prefab"] == "wathgrithr" else FOOD_ITEMS
    for key, name, allowed, kind in (("enemies","prey_distance",PREY,None),
                                     ("enemies","den_distance",("spiderden","tallbirdnest"),None),
                                     ("nearby","pickup_distance",foods,"pickup"),
                                     ("nearby","harvest_distance",foods,"pick"),
                                     ("nearby","material_distance",("cutgrass","twigs"),"pick"),
                                     ("nearby","charcoal_distance",("charcoal",),"pickup")):
        if not isinstance(obs.get(key),list):
            continue
        nearest = scene[name] = {}
        for item in obs[key]:
            if kind and (item.get("kind")!=kind or item.get("can_take") is not True):
                continue
            prefab, distance = item.get("product" if kind=="pick" else "prefab"), item.get("distance")
            if prefab in allowed and type(distance) in (float,int) and math.isfinite(distance) and distance>=0:
                nearest[prefab] = min(nearest.get(prefab,math.inf),round(distance,2))
    if isinstance(obs.get("foods"),list):
        scene["carried_edible"] = [
            dict(prefab=f["prefab"], **{k:round(f[k],2) for k in ("count","hunger_delta","health_delta","sanity_delta")
                                       if type(f.get(k)) in (float,int) and math.isfinite(f[k])})
            for f in obs["foods"] if f.get("prefab") in foods][:8]
    return scene


class Day:
    def __init__(self, role, number):
        self.role, self.number = role, number
        self.first, self.last = {}, {}
        self.seen, self.tags = set(), set()
        self.maxima = Counter()
        self.targets = {}
        self.pickups = {}
        self.frames = 0
        self.sister = None
        self.last_hits = None
        self.daily_hits = 0
        self.low_sanity = None
        self.lowest_hunger_scene = None
        self.first_pickup_scene = None
        self.daily_scan = {}
        self.torch_tree_samples = 0
        self.web_samples = 0
        self.evaded = set()
        self.web_observed = False
        self.improved = False

    def observe(self, obs, board=None):
        b, w = obs["buddy"], obs["world"]
        if b.get("prefab") != self.role or w.get("day") != self.number:
            raise ValueError("Wrong actor or day")
        bag = b.get("inventory") or {}
        threat = (obs.get("escape") or {}).get("threat_prefab")
        if threat in (*PREY,"spiderden","spider_warrior","killerbee","wasphive","hound","firehound",
                      "icehound","rabbitking_aggressive","knight","bishop","rook","tentacle","terrorbeak",
                      "crawlinghorror","tallbirdnest","mosquito","bee","pigguard"):
            self.evaded.add(threat)
        # A single day's local observations only. No world IDs or raw entity
        # records are passed to the reviewer.
        for entity in obs.get("enemies") or ():
            if entity.get("prefab")=="rabbitking_aggressive" and entity.get("targeting_buddy") is True:
                self.tags.add("rabbitking")
            if type(entity.get("guid")) is int and isinstance(entity.get("prefab"), str):
                self.targets[entity["guid"]] = entity["prefab"]
        for item in obs.get("nearby") or ():
            if (item.get("kind") == "pickup" and item.get("can_take") is True
                    and type(item.get("guid")) is int and item["guid"] > 0
                    and item.get("prefab") in (*MEALS, "beardhair", "nightmarefuel", "charcoal")):
                self.pickups[item["guid"]] = item["prefab"]
        frame = {k:b.get(k) for k in ("health","hunger","sanity","in_light","dead")}
        frame.update(phase=w["phase"], inventory=dict(bag))
        if type(b.get("on_web")) is bool:
            frame["on_web"] = b["on_web"]
            self.web_observed = True
            self.web_samples += int(b["on_web"] and not b.get("dead"))
        if isinstance(obs.get("equipment"), list):
            torches = [i for i in obs["equipment"] if i.get("prefab")=="torch" and i.get("usable") is True]
            fuels = [i["fuel_percent"] for i in torches if type(i.get("fuel_percent")) in (int,float)
                     and 0<=i["fuel_percent"]<=1]
            frame["torch_state"] = dict(usable=len(torches), held=any(i.get("equipped") is True for i in torches))
            if fuels:
                frame["torch_state"]["max_percent"] = round(100*max(fuels),1)
        if type(b.get("taking_fire_damage")) is bool:
            frame["taking_fire_damage"]=b["taking_fire_damage"]
            if b["taking_fire_damage"]:
                self.tags.add("fire_contact")
        if (fire := cooking_fire(obs)) is not None:
            frame["cooking_fire"] = fire
        temp = b.get("temperature")
        if type(temp) in (int,float) and math.isfinite(temp):
            frame["temperature"] = round(temp,1)
        if type(b.get("free_slots")) is int and b["free_slots"] >= 0:
            frame["free_slots"] = b["free_slots"]
        if (not b.get("dead") and (b.get("health") or 0)>0
                and type(b.get("hunger")) in (float,int) and math.isfinite(b["hunger"])):
            lowest = not self.lowest_hunger_scene or b["hunger"]<self.lowest_hunger_scene["hunger"]
            scene = food_scene(obs,frame)
            if lowest:
                self.lowest_hunger_scene = scene
            if not self.first_pickup_scene and scene.get("pickup_distance"):
                self.first_pickup_scene = scene
            for field in ("prey_distance","den_distance","pickup_distance","harvest_distance","material_distance","charcoal_distance"):
                for item,distance in scene.get(field,{}).items():
                    best = self.daily_scan.setdefault(field,{})
                    best[item] = min(distance,best.get(item,math.inf))
            if (any(t.get("status")=="ignitable" for t in (obs.get("camp_work") or {}).get("trees") or ())
                    and any(i.get("prefab")=="torch" and i.get("usable") for i in obs.get("equipment") or ())):
                self.torch_tree_samples += 1
        self.last = frame
        self.first = self.first or frame
        self.frames += 1
        self.maxima |= Counter(bag)
        for e in obs.get("equipment") or ():
            if e.get("usable") and e.get("prefab"):
                self.maxima[e["prefab"]] = max(1, self.maxima[e["prefab"]])
        self.seen.update(e["prefab"] for e in obs.get("structures") or ()
                         if e.get("prefab") in RECIPES)
        if obs.get("sister_ready") is not None:
            self.sister = bool(self.sister or obs["sister_ready"])
        hits = obs.get("sister_combat_hits")
        if self.role == "wendy" and type(hits) is int and hits >= 0:
            if self.last_hits is not None:
                self.daily_hits += max(0, hits - self.last_hits)
            self.last_hits = hits
            frame["sister_hits_today"] = self.daily_hits
        san = b.get("sanity")
        if san is not None:
            self.low_sanity = min(san, self.low_sanity if self.low_sanity is not None else san)
            self.improved |= san >= self.low_sanity + 4
        tasks = (board or {}).get("tasks") or ()
        meals = {t["id"] for t in tasks if t.get("status") in ("failed","blocked")
                 and (t.get("target") or {}).get("type")=="eat" and t.get("id")}
        if any((t.get("target") or {}).get("prefab")=="goldnugget"
               and t.get("status")=="blocked" and meals.intersection(t.get("depends_on") or ()) for t in tasks):
            self.tags.add("locked")

    def review(self, counts):
        b = self.last
        if not b or any(b.get(k) is None for k in ("health","hunger","sanity")):
            raise ValueError("No complete actor state for review")
        dead = b["dead"] or b["health"] <= 0
        if not dead and (b["phase"]!="night" or b.get("in_light") is None):
            raise ValueError("Missing night or light evidence")
        fail = []
        if dead:
            fail.append("dead")
        if b["phase"]=="night" and b["in_light"] is False:
            fail.append("dark")
        if b["hunger"]<=0:
            fail.append("starved")
        tags = set(self.tags)
        if "cookpot" in self.seen:
            tags.add("pot")
        elif self.maxima["charcoal"]:
            tags.add("fuel")
        if self.role=="wathgrithr":
            if self.maxima["spear_wathgrithr"]:
                tags.add("spear")
            if b["hunger"]<45 and not any(b["inventory"].get(k) for k in MEALS):
                tags.add("no_meat")
        if self.role=="wendy" and self.sister is not None:
            tags.add("sister" if self.sister else "alone")
        if self.daily_hits:
            tags.add("assisted")
        if self.role=="wickerbottom":
            if b["sanity"]<70:
                tags.add("mind")
            if self.improved:
                tags.add("calm")
        return dict(role=self.role, day=self.number, start=self.first, end=b, frames=self.frames,
                    buildings_seen=sorted(self.seen), highest_observed=dict(self.maxima),
                    ground_items_seen=sorted(set(self.pickups.values())),
                    daily_scan={k:dict(v) for k,v in self.daily_scan.items()},torch_tree_samples=self.torch_tree_samples,
                    **({"web_samples": self.web_samples} if self.web_observed else {}),
                    **({"evaded":sorted(self.evaded)} if self.evaded else {}),
                    signals=fail+sorted(tags), failures=fail, passed=not fail, planning=counts,
                    **({"lowest_hunger_scene": self.lowest_hunger_scene} if self.lowest_hunger_scene else {}),
                    **({"first_pickup_opportunity": self.first_pickup_scene} if self.first_pickup_scene else {}))
