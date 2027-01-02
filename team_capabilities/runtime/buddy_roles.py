"""Local multi-slot mailbox router. No model keys, network listener, or executable payloads."""
from team_capabilities.paths import PROJECT_ROOT, role_state_dir
import hashlib
import math
import json
from pathlib import Path
import time
import uuid

from team_capabilities.perception.buddy_household import Household, team_world
from team_capabilities.perception.buddy_threat import ThreatTracker
from team_capabilities.combat.buddy_hunts import HuntBoard, share as share_game
from team_capabilities.survival.buddy_escape_guard import blocked_products
from team_capabilities.runtime.buddy_config import (
    backend_for,
    buddy_entry,
    buddy_slots,
    is_valid_provider,
    load_config,
    restricted_actions_for, for_roster,
)

HERE = PROJECT_ROOT
STORE = role_state_dir()


def read(path):
    try:
        if path.stat().st_size > 512000:
            return {}
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def put(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf8")
    temp.replace(path)


def slot_dir(folder, slot="buddy1"):
    """Keep buddy1 at root for backwards compatibility; isolate other slots in subfolders."""
    root = Path(folder)
    return root if slot == "buddy1" else root / slot


def lease(folder, slot="buddy1", *, cfg=None):
    box = slot_dir(folder, slot)
    cfg_row = read(box / "lease.json")
    provider = cfg_row.get("provider")
    if isinstance(provider, str) and is_valid_provider(provider):
        until = cfg_row.get("until")
        if type(until) in (float, int) and 0 < until - time.time() <= 600:
            return {**cfg_row, "provider": provider.strip().lower(), "slot": slot}
    if cfg is not None:
        try:
            if backend_for(slot, cfg).get("type") == "mailbox":
                return {"id": f"mailbox-{slot}", "provider": "mailbox", "slot": slot, "static": True}
        except ValueError:
            pass
    return None


def mailbox_plan(answer):
    """Normalize supported mailbox spellings before normal board validation."""
    raw = answer.get("plan")
    if not isinstance(raw, dict) or not raw.get("tasks"):
        raise ValueError("expected one task board")
    plan = dict(raw)
    if "cancel" in plan:
        ids = plan.pop("cancel")
        if ("cancel_task_ids" in plan or not isinstance(ids, list)
                or any(not isinstance(i, str) or not i.strip() for i in ids)):
            raise ValueError("expected a single list of task IDs")
        plan["cancel_task_ids"] = ids
    if set(plan) - {"tasks", "reply", "goal", "cancel_task_ids", "skill_choice"}:
        raise ValueError("unknown plan field")
    if "reply" not in plan and "reply" in answer:
        plan["reply"] = answer["reply"]
    tasks = plan["tasks"]
    if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
        raise ValueError("expected a list of tasks")
    plan["tasks"] = [dict(t) for t in tasks]
    for task in plan["tasks"]:
        for kind, alias, field in (("inventory", "item", "prefab"), ("farm_plot", "option_id", "plot_id")):
            if task.get("type") == kind and alias in task:
                value = task.pop(alias)
                if field in task or not isinstance(value, str) or not value.strip():
                    raise ValueError("expected a single task target")
                task[field] = value
    return plan


def subset(obj, fields):
    return {k: obj[k] for k in fields.split() if k in obj}


def brief(row):
    o = row.get("observation") or {}
    b = dict(o.get("buddy") or {})
    b.update(subset(o, "sister_summoned sister_health sister_health_max sister_target sister_combat_hits sister_distance sister_active"))
    return dict(
        **subset(
            b,
            "prefab position health health_max hunger hunger_max sanity sanity_max temperature dead in_light inventory free_slots pack_free_slots "
            "sister_summoned sister_health sister_health_max sister_target sister_combat_hits sister_distance sister_active",
        ),
        tasks=[dict(subset(t, "id target status depends_on blocked_reason"),
                    **({"activity":t["title"]} if t.get("title") in (
                        "一本建设","分区移栽","建家短采","护卫备战","单鸟狩猎","猎取蛙腿","拾取猎获","外出找猎场","核实猎场",
                        "个人照明","备好火把","备火把材料","首金协作","矿区连采","农田取水","补野炊材料") else {}))
               for t in (row.get("current_task_board") or {}).get("tasks", [])][-8:],
    )


class _SlotChannel:
    def __init__(self):
        self.owner = None
        self.version = None
        self.since = 0.0
        self.nonce = ""
        self.retry = 0.0


class Router:
    def __init__(self, folder=STORE, *, cfg=None):
        self.folder = Path(folder)
        self.cfg = cfg
        self.portal = self.key = None
        self.last_write = 0.0
        self.history = {}
        self.day_baselines = {}
        self.queried = set()
        self.channels = {}
        self.drops = {}
        self.discards = {}
        self.split = False
        self.threat = ThreatTracker()
        self.hunts = HuntBoard()
        self.household = Household()

    def _cfg(self):
        return self.cfg if self.cfg is not None else load_config()

    def _channel(self, slot):
        ch = self.channels.get(slot)
        if ch is None:
            ch = self.channels[slot] = _SlotChannel()
        return ch

    @property
    def retry(self):
        return self._channel("buddy1").retry

    @retry.setter
    def retry(self, value):
        for ch in self.channels.values():
            ch.retry = value
        self._channel("buddy1").retry = value

    def _remember_drops(self, slot, obs, now):
        # Sightings only. Never issue a pickup against a stale GUID.
        import math
        def located(p):
            return isinstance(p, dict) and all(isinstance(p.get(k), (int,float)) for k in ("x","z"))
        pos = (obs.get("buddy") or {}).get("position")
        view = obs.get("nearby")
        if not located(pos) or not isinstance(view, list):
            return
        fresh = {v["guid"]: (now, subset(v, "product x z guid can_take")) for v in view
                 if located(v) and v.get("kind")=="pickup" and v.get("guid")
                 and v.get("product") in ("horn","beefalowool","meat","houndstooth","gears","monstermeat","silk","pigskin")}
        saved = self.drops.setdefault(slot, {})
        for uid,(stamp,v) in list(saved.items()):
            if now-stamp>120 or now<stamp or math.hypot(v["x"]-pos["x"],v["z"]-pos["z"])<=3:
                del saved[uid]
        saved.update(fresh)
        while len(saved)>24:
            del saved[next(iter(saved))]

    def _guard_discards(self, slot, row, now):
        """Ignore freshly discarded clutter near the drop, never a player's order."""
        o = row.get("observation") or {}
        b = o.get("buddy") or {}
        pos = b.get("position") or {}
        if b.get("dead") or not o.get("bound"):
            self.discards.pop(slot, None)
            return
        ctrl = row.get("interaction") or {}
        if ctrl.get("mode") != "autonomous" or ctrl.get("instruction"):
            return
        if not all(type(pos.get(k)) in (float,int) and math.isfinite(pos[k]) for k in ("x","z")):
            return
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        previous = self.discards.setdefault(slot, {})
        current = set()
        for task in tasks:
            target = task.get("target") or {}
            if (task.get("status") != "done" or not task.get("id") or not target.get("prefab")
                    or target.get("type") not in ("drop_item", "drop_item_stack")):
                continue
            key = (b.get("guid"), task["id"])
            current.add(key)
            previous.setdefault(key, (now, pos["x"], pos["z"], target["prefab"]))
        avoid = set(row.get("unsafe_products") or ())
        for key,(stamp,x,z,item) in list(previous.items()):
            if key[0] != b.get("guid") or now < stamp or (now-stamp >= 20 and key not in current):
                del previous[key]
            elif now-stamp < 20 and math.hypot(x-pos["x"],z-pos["z"]) <= 4:
                if item in ("pinecone","twiggy_nut","ash","stinger","rottenegg","spoiled_food"):
                    avoid.add(item)
        if avoid:
            row["unsafe_products"] = sorted(avoid)

    def update(self, rows, now):
        from team_capabilities.camp.buddy_camp import PORTALS

        world = team_world(r.get("observation") or {} for r in rows.values())
        key = hashlib.sha256(str(world).encode()).hexdigest()[:16]
        for row in rows.values():
            row.pop("unsafe_products",None)
            row.pop("_near_team_farm",None)
            row.pop("_day_balance", None)
        if key != self.key:
            self.drops.clear()
            self.discards.clear()
            self.threat.reset()
            self.hunts = HuntBoard()
            self.key = key
            self.last_write = 0.0
            self.portal = read(self.folder / key / "portal.json") if world else None
            self.history = {}
            self.day_baselines.clear()
            self.queried.clear()
            for ch in self.channels.values():
                ch.version = None
                ch.nonce = ""
        if not world:
            self.household = Household()
            for row in rows.values():
                row.update(household={}, role_history=[], camp_portal=None)
            return
        from team_capabilities.food.buddy_fields import near_farm
        fields = [r["observation"]["farm"] for r in rows.values()
                  if (r.get("observation") or {}).get("farm")]
        for row in rows.values():
            buddy = row["observation"].get("buddy")
            if any(near_farm(dict(buddy=buddy, farm=f)) for f in fields
                   if f.get("grid") or f.get("tile") or f.get("giant_checks")):
                row["_near_team_farm"] = True
        try:
            state = self.household.update(rows, now)
        except (TypeError, ValueError, AttributeError, KeyError, ArithmeticError):
            # Incomplete optional telemetry must not stop the controller.
            self.household = Household()
            state = {}
        for slot, row in rows.items():
            row["household"] = state if slot in state.get("members", {}) else {}
            if set(rows)=={"buddy1","buddy2","buddy3","buddy4"}:
                row["_camp_team"]=True
                row["_camp_slot"]=slot
            o = row["observation"]
            self._remember_drops(slot, o, now)
            for poi in (o.get("perception") or {}).get("pois") or []:
                if poi.get("prefab") in PORTALS and "x" in poi and "z" in poi:
                    point = subset(poi, "prefab x z")
                    if self.portal != point:
                        self.portal = point
                        if world:
                            put(self.folder / key / "portal.json", point)
            item = brief(row)
            from team_capabilities.perception.buddy_household import personal_food
            item["personal_food"] = personal_food(o)
            world_state = o.get("world") or {}
            stamp = (world_state.get("day"), item.get("prefab"), (o.get("buddy") or {}).get("guid"))
            food = item["personal_food"]
            if stamp[0] is not None and food and not item.get("dead") and o.get("bound"):
                values = dict(生命=item.get("health"), 理智=item.get("sanity"),
                              饱食=food["hunger"], 即食库存=food.get("ready"), 合计=food.get("total"))
                if self.day_baselines.get(slot, (None,))[0] != stamp:
                    self.day_baselines[slot] = stamp, values
                start = self.day_baselines[slot][1]
                row["_day_balance"] = {
                    k: round(v-start[k], 2) for k, v in values.items()
                    if type(v) in (float, int) and type(start[k]) in (float, int)
                }
            h = self.history.setdefault(slot, [])
            if not h or h[-1]["tasks"] != item["tasks"] or h[-1].get("inventory") != item.get("inventory"):
                h.append(item)
                del h[:-5]
            elif "personal_food" in item:
                # Hunger and freshness can change without any new task or pickup.
                h[-1] = item
            row["role_history"] = [subset(i, "tasks inventory") for i in h[:-1][-2:]]
        for row in rows.values():
            row["camp_portal"] = self.portal
        if state:
            # Lua sends enemy x/z flat. Pass a copy to AGY's tracker, which
            # accepts position. Use the final zone list for both teammates.
            zones=[]
            for slot in state.get("members",{}):
                o=rows[slot].get("observation") or {}
                if not o.get("bound"):continue
                enemies=[dict(e,position=e.get("position") or subset(e,"x z"))
                         for e in o.get("enemies") or [] if isinstance(e,dict)]
                live=dict(o,enemies=enemies)
                zones=self.threat.evaluate_threat_recovery(world,slot,live,now=now)["avoid_zones"]
            if zones:
                for slot in state.get("members",{}):
                    o=rows[slot].get("observation") or {}
                    avoid=blocked_products(o,zones)
                    if avoid:rows[slot]["unsafe_products"]=sorted(avoid)
            # Only actual, owner-confirmed traps from this world affect handoffs.
            keeper=(rows.get("buddy2") or {}).get("observation") or {}
            field=keeper.get("hound_field")
            if ("buddy2" in state.get("members",{}) and keeper.get("bound")
                    and (keeper.get("places") or {}).get("home") and isinstance(field,dict)
                    and all(type(field.get(k)) is int for k in ("count","armed","limit"))
                    and 0<=field["armed"]<=field["count"]<=field["limit"]==3):
                state["hound_field"]=subset(field,"count armed limit")
            from team_capabilities.camp.buddy_stockpile import stockpile
            try:
                state["stockpile"]=stockpile(rows)
                from team_capabilities.camp.buddy_warehouse import handoff, handoffs_by_slot
                unloads=handoffs_by_slot(rows)
                state["unload"]=unloads.get("buddy1") or handoff(rows)
                state["unload_by_slot"]=unloads
            except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError):
                state["stockpile"]={}
            try:
                from team_capabilities.camp.buddy_production_shift import opening_bill
                state["opening_bill"]=opening_bill(rows)
            except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError):
                state["opening_bill"]={}
        for slot,row in rows.items():
            self._guard_discards(slot, row, now)
        if state:
            try:
                from team_capabilities.survival.buddy_evening import tent_assignments
                if any((r.get("observation",{}).get("world") or {}).get("phase") in ("dusk","night") for r in rows.values()):
                    state["tent_assignments"]=tent_assignments(rows,self._cfg()) if any(
                        t.get("prefab")=="tent" for r in rows.values()
                        for t in [*(r["observation"].get("structures") or []),
                                  *((r["observation"].get("places") or {}).get("buildings") or [])]) else {}
                from team_capabilities.camp.buddy_supply import opening_exchange
                state["camp_exchange"]=opening_exchange(rows)
            except (TypeError,ValueError,AttributeError,KeyError,ArithmeticError):
                state["tent_assignments"]={}
        if state:
            try:
                state["hunt_marks"]=self.hunts.update(world,rows,now)
                state["hunt_share"]=share_game(rows)
            except (TypeError,ValueError,AttributeError,KeyError,ArithmeticError):
                state.pop("hunt_marks",None)
        if now - self.last_write >= 4:
            for slot, h in self.history.items():
                put(self.folder / key / (slot + ".json"), {"recent": h})
            self.last_write = now

    async def _take_slot(self, client, snap, slot, cfg):
        from team_capabilities.camp.buddy_camp import notes
        from team_capabilities.voice.buddy_exchange import table
        from team_capabilities.voice import team_feed
        from executor.board_contract import validate_team_plan

        rows = snap["members"]
        now = time.monotonic()
        row = rows.get(slot) or {}
        entry = buddy_entry(slot, cfg)
        allow_handoff = entry.get("allow_external_handoff", True)
        link = lease(self.folder, slot, cfg=cfg) if allow_handoff else None
        inter = row.get("interaction") or {}
        live = bool(link and inter.get("enabled") and inter.get("mode") == "autonomous")
        owner = link.get("id") if live else None
        ch = self._channel(slot)
        box = slot_dir(self.folder, slot)
        if owner != ch.owner:
            if getattr(client, "pending", None) and slot in getattr(client, "versions", {}):
                client.cancel.set()
            ch.version = None
            ch.owner = owner
            client.handled.pop(slot, None)
            client.finished.pop(slot, None)
            put(box / "request.json", {"active": False, "slot": slot})
            fallback = backend_for(slot, cfg).get("type", "codex")
            print(slot, "routing", link["provider"] if owner else fallback, flush=True)
        if not owner or not row.get("ready"):
            return False
        version = row["version"]
        if ch.version != version or now - ch.since > 90:
            ch.version, ch.since, ch.nonce = version, now, uuid.uuid4().hex
            ch.retry = 0.0
        if now < ch.retry:
            return True
        ch.retry = now + 1
        answer = read(box / "answer.json")
        o = row["observation"]
        if answer.get("request") == ch.nonce:
            ch.version = None
            stage = "plan_format"
            try:
                plan = mailbox_plan(answer)
                from team_capabilities.survival.buddy_evening import check_plan
                stage = "evening_check"
                roster = for_roster(cfg, rows)
                # Only use the current, authenticated duo snapshot. No mailbox-supplied bin IDs.
                from team_capabilities.camp.buddy_warehouse import storage_view
                checked = storage_view(rows, slot, roster)
                check_plan(plan, checked)
                stage = "role_check"
                blocked_ops = restricted_actions_for(slot, roster)
                valid_peers = {s for s in buddy_slots(cfg) if s != slot}
                for t in plan["tasks"]:
                    if t.get("type") in blocked_ops:
                        raise ValueError("operation outside role")
                    if "target_buddy_id" in t and t.get("target_buddy_id") not in valid_peers:
                        raise ValueError("operation outside role")
                stage = "board_validation"
                result = validate_team_plan({"assignments": {slot: plan}}, dict(members=rows, request_ids=[slot]))
                patch = result["assignments"][0]["plan"]
                if (lease(self.folder, slot, cfg=cfg) or {}).get("id") != owner:
                    return True
                stage = "board_submit"
                ack = await client.rpc("submit_task_board", board={"assignments": {slot: patch}}, versions={slot: version})
                if not ack.get("accepted"):
                    raise ValueError("not accepted")
            except Exception as e:
                from team_capabilities.camp.buddy_warehouse import BinRefusal
                reason = {"reason": str(e)} if isinstance(e, BinRefusal) else {}
                put(box / "receipt.json", dict(request=ch.nonce, accepted=False, error=type(e).__name__, stage=stage, **reason))
                return True
            put(box / "receipt.json", dict(request=ch.nonce, accepted=True))
            if patch.get("reply"):
                await client.rpc("send_planning_reply", text=patch["reply"], version=ack["versions"][slot], buddy_id=slot)
            return True
        obs = subset(o, "foods equipment healers capabilities nearby enemies work_targets structures places farm refueling containers camp_work charcoal_progress set_aside thermal beefalo_hunt library sister_commands character_skills escape guarding recent_hit tree_chase")
        obs["world"] = subset(o.get("world", {}), "day phase season remaining_days_in_season seconds_until_next_phase moonphase isfullmoon")
        obs["recipes"] = {
            k: subset(r, "product ingredients ready placement reason")
            for k, r in (o.get("recipes") or {}).items()
            if r.get("supported")
        }
        obs["pois"] = (o.get("perception") or {}).get("pois", [])
        if (o.get("buddy") or {}).get("prefab") in ("wendy", "wickerbottom") and (
                len(rows) == 1 or for_roster(cfg, rows).get("duo_wendy")):
            from team_capabilities.planning.solo_build import camp_facts
            peer = next((v.get("observation") for k, v in rows.items() if k != slot), None) if len(rows) == 2 else None
            obs["camp_facts"] = camp_facts(row, peer=peer)
            if self.drops.get(slot):
                current = {v.get("guid") for v in o.get("nearby") or () if isinstance(v,dict)}
                obs["camp_facts"]["战后掉落（离视野只记位置）"] = [
                    dict(subset(v, "product x z guid"), 现场可拾=uid in current and bool(v.get("can_take"))
                         and v["product"] not in row.get("unsafe_products", ())
                         and not o.get("escape") and not o.get("guarding"))
                    for uid,(_,v) in self.drops[slot].items()]
            if len(rows) == 2:
                from team_capabilities.planning.solo_build import serving_facts
                obs["camp_facts"]["队友另计未交接"] = {
                    k: serving_facts(v["observation"], (v.get("current_task_board") or {}).get("tasks") or ())
                    for k, v in rows.items()
                    if k != slot and (v.get("observation") or {}).get("buddy")}
            obs["unsupported_recipes"] = {k: recipe.get("reason") for k, recipe in (o.get("recipes") or {}).items()
                                          if recipe.get("supported") is False and recipe.get("reason")}
        peers = {k: brief(v) for k, v in rows.items() if k != slot}
        primary_peer = next(iter(peers.values()), {})
        put(
            box / "request.json",
            dict(
                active=True,
                lease=owner,
                provider=link["provider"],
                request=ch.nonce,
                role=slot,
                updated=time.time(),
                goal=inter.get("goal"),
                review=row.get("review_reason"),
                me=brief(row),
                history=row["role_history"],
                peer=primary_peer,
                peers=peers,
                team={**table.read([slot]), **team_feed.context()},
                advice=notes(snap),
                observation=obs,
            ),
        )
        return True

    async def take(self, client, snap):
        rows = snap["members"]
        now = time.monotonic()
        self.update(rows, now)
        cfg = self._cfg()
        worlds = {((v.get("observation") or {}).get("world") or {}).get("world_id") for v in rows.values()}
        if len(worlds)>1:
            # Two shards during a reconnect cannot share peer positions or requests.
            if not self.split:
                for slot, ch in self.channels.items():
                    if ch.owner:
                        put(slot_dir(self.folder,slot) / "request.json", {"active": False, "slot": slot})
            self.split = True
            return {slot for slot in rows if self._channel(slot).owner}
        self.split = False
        external = set()
        for slot in buddy_slots(cfg):
            if slot in rows or self._channel(slot).owner is not None:
                if await self._take_slot(client, snap, slot, cfg):
                    external.add(slot)
        return external
