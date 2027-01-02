"""Session-specific extension of Fern's existing planning client."""
import time
from team_capabilities.execution.independent_turns import IndependentTurns
from team_capabilities.execution.planner_recovery import PlanningRecovery
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch, SLOTS, duplicate_build
from team_capabilities.camp.buddy_foundation import survival_goal
from team_capabilities.combat.buddy_hunts import guard_short, optional_watch
from team_capabilities.execution.buddy_autonomy import owner as decision_owner, needs_review, decision_point
from team_capabilities.execution import buddy_forage as work
from team_capabilities.execution.buddy_forage import (
    SLOT, Forager, expedition_orders, lit_here, local_work_in_progress, plan_camp_and_pond, review_cooldown,
)
from team_capabilities.expedition.buddy_ponds import PondDispatch
from team_capabilities.observability.dialogue import internal_reply
from team_capabilities.perception.buddy_goal_memory import GoalJournal, prepare as prepare_goal, spends_reserve
from team_capabilities.perception.safety import danger
from team_capabilities.runtime.buddy_config import buddy_slots, camp_manager_slots, load_config, restricted_actions_for
from team_capabilities.survival.buddy_evening import light


def with_foraging(base, *, persist_goals=False):
    if getattr(base, "local_foraging", False):
        return base

    class ForageClient(base):
        local_foraging = True

        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            slots = buddy_slots()
            self.local_actors = {s: Forager(s) for s in slots}
            self.forager = self.local_actors.get(SLOT) or next(iter(self.local_actors.values()))
            self.picks = {}
            self.roles=work.Router()
            from team_capabilities.expedition.buddy_gold19 import FirstGold
            from team_capabilities.expedition.buddy_quarry import QuarryTrip
            self.quarry=QuarryTrip()
            self.quarries={s:(self.quarry if s=="buddy3" else QuarryTrip()) for s in slots}
            from team_capabilities.planning.buddy_campaign import Director
            from team_capabilities.paths import FERN_ROOT
            self.director=Director(FERN_ROOT/"data"/"agent_memory"/"worlds" if persist_goals else None)
            self.recipe_retry={}
            from team_capabilities.expedition.buddy_salvage19 import Salvage
            self.first_gold=FirstGold()
            self.salvage=Salvage(self.roles.folder,defer_commit=True)
            self.ponds = PondDispatch()
            self.goal_journal = GoalJournal() if persist_goals else None
            self.camp = CampDispatch(self.goal_journal)
            self.pond_offers = {}
            self.pond_receivers = set()
            self.offers={}
            self.review_after={}
            self.individual = IndependentTurns()
            self.recovery = PlanningRecovery()
            self.burn_reviews = {}
            self.individual_enabled = False
            from team_capabilities.broadcast.state import PresenterState
            from team_capabilities.voice.buddy_exchange import SoloRemarks
            self.remarks = SoloRemarks()
            self.instruction_slots = set()
            self.presenter = PresenterState() if persist_goals else None

        def _publish_state(self,data,cfg):
            if self.presenter:
                try:
                    self.presenter.update(data,cfg)
                except (OSError,TypeError,ValueError,KeyError,AttributeError):
                    # Presentation failures must never reject a game observation.
                    pass

        def close(self):
            self.individual.stop()
            self._publish_state({},None)
            self.director.stop()
            if self.goal_journal is not None:
                self.goal_journal.close()
            super().close()

        def plan(self, snapshot, requested, cancel):
            try:
                result = super().plan(snapshot, requested, cancel)
            except Exception:
                self.recovery.record(snapshot, requested, cancel, failed=True)
                raise
            self.recovery.record(snapshot, requested, cancel, failed=False)
            return result

        async def _dispatch_independent(self, snapshot, requested):
            if not self.individual_enabled:
                return False
            requested = list(requested)
            for k,r in snapshot["members"].items():
                if (r.get("_burn_window") and r.get("ready") and k not in requested
                        and self.finished.get(k) != r.get("intent_version")):
                    requested.append(k)
            await self.individual.dispatch(self, snapshot, requested)
            return True

        async def cycle(self):
            self.first_snapshot = True
            before=self.pending
            await super().cycle()
            if before is None and self.pending and getattr(self,"local_routines",False):
                # Never throttle changed player intent or a different world / life.
                for slot in self.versions:
                    self.review_after[slot]=(self.request_markers[slot][0],time.monotonic()+40)
                    self.camp.goals.reviewed(slot)

        async def _apply(self,members,plans):
            # Discard an incompatible proposal as a unit, including its cancellations.
            def compatible(row, plan):
                tasks = plan.get("tasks") or ()
                if spends_reserve(row,[t.get("target") or {} for t in tasks]):
                    return False
                old = (row.get("current_task_board") or {}).get("tasks") or ()
                return not any(duplicate_build(row,t.get("target") or {}) and not any(
                    t.get("id")==p.get("id") and t.get("target")==p.get("target") for p in old)
                    for t in tasks)
            plans={k:v for k,v in plans.items() if compatible(members.get(k,{}),v)}
            if not plans:return
            if getattr(self,"local_routines",False):
                plans={k:v for k,v in plans.items() if k in self.versions}
                watch=(plans.get("buddy4") or {}).get("tasks") or ()
                if (set(members)!=SLOTS and watch and all(optional_watch(t) for t in watch)
                        and guard_short(members["buddy4"])):
                    # Drop only a new stand-alone patrol, never an existing order.
                    plans.pop("buddy4")
                    self.handled["buddy4"]=self.marker(members["buddy4"])
                    self.blocked_until["buddy4"]=time.monotonic()+8
                if not plans:return
            await super()._apply(members,plans)

        async def rpc(self, name, **kw):
            if name == "send_planning_reply":
                # A terminal reply can finish a player's instruction in Fern.
                # Normal speech is independent of the already submitted board.
                outcome = kw.get("outcome")
                terminal = outcome == "completed" or (
                    outcome == "blocked" and kw.get("buddy_id") in self.instruction_slots
                )
                if not terminal and internal_reply(kw.get("text")):
                    return {"accepted": False, "quiet": True}
            aside = name=="send_planning_reply" and self.remarks.optional(
                kw.get("buddy_id"),kw.get("text") or "",kw.get("outcome"))
            if aside and not self.remarks.allow(kw["text"],time.monotonic()):
                return {"accepted":False,"quiet":True}
            data = await super().rpc(name, **kw)
            if aside and data.get("accepted",True) and data.get("queued",True) and data.get("ok",True) and not data.get("error"):
                self.remarks.sent(kw["text"],time.monotonic())
            if name=="get_planning_state":
                self.instruction_slots = {
                    slot for slot, row in (data.get("members") or {}).items()
                    if (row.get("interaction") or {}).get("mode") == "instruction"
                }
                self.remarks.update(data)
                rows = data.get("members") or {}
                if not data.get("paused") and len(rows) > 1:
                    from team_capabilities.planning.food_handoff import review_meal_waits
                    review_meal_waits(rows)
            if name == "get_planning_state" and getattr(self, "first_snapshot", False):
                self.first_snapshot = False
                rows=data.get("members") or {}
                from team_capabilities.runtime.buddy_config import for_roster
                cfg = for_roster(load_config(), rows)
                from team_capabilities.runtime.buddy_config import backend_for
                self.individual_enabled = bool(
                    cfg.get("managed_trio") and not data.get("paused")
                    and getattr(self, "external_backend", None) is not None and not self.pending
                    and not cfg.get("shared_codex_planner")
                    and all(backend_for(k, cfg).get("type") in ("codex", "agy")
                            and backend_for(k, cfg).get("session_mode", "persistent") == "persistent"
                            and (r.get("interaction") or {}).get("mode") == "autonomous"
                            and not (r["interaction"].get("instruction") or r["interaction"].get("messages"))
                            for k,r in rows.items()))
                if not self.individual_enabled:
                    self.individual.stop()
                self._publish_state(data,cfg)
                for slot,row in rows.items():
                    row.pop("_burn_window",None)
                    row.pop("_ai_turn",None)
                    row.pop("_avoid_blind_search", None)
                    row.pop("_trio_hunter", None)
                    row.pop("_trio_meal", None)
                    row.pop("_optional_transfer", None)
                    if row.get("observation"):
                        row["observation"].setdefault("buddy_id",slot)
                for s in buddy_slots(cfg):
                    self.local_actors.setdefault(s, Forager(s))
                if data.get("paused") or not set(rows)<=set(self.local_actors):return data
                if not rows:return data
                now=time.monotonic()
                for slot,row in rows.items():
                    self.local_actors[slot].prepare_rest(row,now)
                try:
                    external=await self.roles.take(self,data)
                    if isinstance(external, bool):
                        external = {"buddy1"} if external else set()
                except Exception as exc:
                    from team_capabilities.runtime.buddy_roles import lease,STORE
                    external={s for s in rows if lease(STORE, s, cfg=cfg)}
                    print("role update deferred",type(exc).__name__,flush=True)
                from team_capabilities.camp.buddy_hearth20 import hearth
                from team_capabilities.survival.buddy_ration20 import ration
                self.urgent_offers={}
                local={k:r for k,r in rows.items() if k not in external}
                prepare_goal(local, independent=cfg.get("independent_squad", False))
                from team_capabilities.planning.food_handoff import optional_transfer
                advise = cfg.get("managed_trio") and (getattr(self, "external_backend", None) is not None
                                                       or getattr(self, "companion_model", None) is not None)
                for fn,title in ((hearth,"营地照明"),(ration,"肉食支援")):
                    if fn is ration and (cfg.get("independent_squad") or cfg.get("duo_wendy")
                                         or set(local)=={"buddy1","buddy2","buddy3","buddy4"}):
                        # Independent actors never fall back to a priority courier on disconnect.
                        continue
                    try:
                        for who,target in fn(local).items():
                            if spends_reserve(local[who],[target]):continue
                            if advise and fn is ration and optional_transfer(local, who, target):
                                local[who]["_optional_transfer"] = target
                                continue
                            self.urgent_offers.setdefault(who,{})[title]=target
                    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError) as exc:
                        print("dispatch skipped",title,type(exc).__name__,flush=True)
                # Planning isolation must not disable the native survival routines.
                self.local_routines=any(cfg.get(k) is True for k in
                                        ("local_routines","shared_codex_planner","duo_wendy","solo_wendy"))
                now = time.monotonic()
                from team_capabilities.planning.buddy_campaign import use_team
                coordinated=False
                brain=getattr(self,"external_backend",None)
                spec=use_team(cfg,local,brain)
                if spec:
                    try:
                        coordinated=self.director.update(local,now,brain.team_strategy,spec)
                    except (TypeError,ValueError,AttributeError,KeyError,ArithmeticError) as exc:
                        self.director.stop()
                        print("strategy skipped",type(exc).__name__,flush=True)
                elif self.director.world is not None:
                    self.director.suspend()
                restricted={k:restricted_actions_for(k,cfg) for k in local}
                # Keep the entire roster visible, but reserve actors before any
                # module suggests a new board (including a two-party transfer).
                ready_answer = self.pending is not None and self.pending.done() and not self.pending.cancelled()
                owners = {k:decision_owner(r,answer_ready=ready_answer and self.versions.get(k)==r.get("version")
                                             and k in self.versions) for k,r in local.items()}
                struggling = self.recovery.refresh(local)
                if struggling and not coordinated and not self.pending:
                    for k, r in local.items():
                        if (k not in struggling or owners[k] != "survival"
                                or self.urgent_offers.get(k, {}).get("营地照明")
                                or self.finished.get(k) == r.get("intent_version")):
                            continue
                        board = self.recovery.board_for(k, r, restricted[k])
                        if not board or spends_reserve(r, [t["target"] for t in board["tasks"]]):
                            continue
                        try:
                            work.validate_plan(board, r)
                        except ValueError:
                            continue
                        result = await self.rpc("submit_task_board", board={"assignments": {k: board}},
                                                versions={k: r["version"]})
                        if result.get("accepted"):
                            self.recovery.accepted(k, r, board)
                            r["ready"] = False
                            if k in self.individual.active:
                                self.individual.active[k].cancel.set()
                            print("local survival after planning failures", k, board["tasks"][0]["target"]["type"], flush=True)
                            return data
                if self.individual_enabled and not coordinated:
                    from team_capabilities.food.buddy_kitchen import urgent_supper
                    from team_capabilities.survival.dusk_camp import evening_step
                    for k, r in local.items():
                        if owners[k] not in ("local", "survival") or "营地照明" in self.urgent_offers.get(k, {}):
                            continue
                        board = urgent_supper(r, k, restricted[k]) or evening_step(local, k, restricted[k])
                        if not board or spends_reserve(r, [t["target"] for t in board["tasks"]]):
                            continue
                        try:
                            work.validate_plan(board, r)
                        except ValueError:
                            continue
                        result = await self.rpc("submit_task_board", board={"assignments": {k: board}},
                                                versions={k: r["version"]})
                        if result.get("accepted"):
                            # Invalidate only this actor's pre-delivery answer. Refresh
                            # pot claims before dispatching any more kitchen work.
                            r["ready"] = False
                            if k in self.individual.active:
                                self.individual.active[k].cancel.set()
                            return data
                    from team_capabilities.execution.charcoal_window import opportunity
                    for k,r in local.items():
                        if owners[k] not in ("executor","local"):
                            continue
                        window = opportunity(r, restricted[k])
                        if window and (k in self.individual.active or
                                self.burn_reviews.get(k) != (r.get("intent_version"), window[0])):
                            r["_burn_window"] = window
                            owners[k] = "model"
                squad=cfg.get("independent_squad") and set(local)==SLOTS
                has_planner = brain is not None or getattr(self,"companion_model",None) is not None
                solo_ai = has_planner and cfg.get("solo_wendy") and set(local)=={"buddy1"}
                duo_ai = has_planner and cfg.get("duo_wendy") and set(local)=={"buddy1","buddy2"}
                food_review = set()
                if has_planner and cfg.get("managed_trio"):
                    from team_capabilities.planning.food_handoff import trio_food_review
                    food_review = trio_food_review(local)
                    if food_review and not coordinated and not self.pending:
                        from team_capabilities.survival.trio_meals import first_meal
                        busy_slots = {k for k,v in owners.items() if v not in ("local","survival")}
                        busy_slots.update(self.individual.active)
                        meal = first_meal(local, restricted, busy_slots)
                        if meal:
                            actor,target = meal
                            if optional_transfer(local, actor, target):
                                local[actor]["_optional_transfer"] = target
                            else:
                                local[actor]["_trio_meal"] = target
                                self.urgent_offers.setdefault(actor,{})["三人救急"] = target
                review=set()
                if self.local_routines and not self.pending and now >= self.retry_at:
                    for k,r in local.items():
                        if (coordinated or owners[k]!="local" or r.get("_trio_meal") or not r.get("ready") or not survival_goal(r)
                                or self.finished.get(k)==r.get("intent_version")):
                            continue
                        changed = self.marker(r)!=self.handled.get(k)
                        if not changed and not (k in self.blocked_until and now >= self.blocked_until[k]):
                            continue
                        idle = (squad or solo_ai or duo_ai or self.individual_enabled or k in food_review) and decision_point(r)
                        # Completed work is a fresh choice even inside the retry
                        # cooldown. Unchanged blocked boards still back off.
                        previous = None if idle and changed else self.review_after.get(k)
                        if needs_review(r,previous,now,queued=idle or squad and k in self.camp.goals.review):
                            if squad:
                                review.add(k)
                            else:
                                owners[k]="model"
                for k in self.individual.active.keys() & local.keys():
                    local[k]["_ai_turn"] = True
                    if owners[k] == "local":
                        owners[k] = "model"
                busy={k for k,v in owners.items() if v in ("player","model","executor")}
                camp_light_only=set()
                handoff_only=review.copy()
                # An idle actor gets the first choice. A low food bar on its own
                # does not authorize a local scouting trip while the model thinks.
                if squad and not coordinated and not self.pending and now>=self.retry_at:
                    for k,r in local.items():
                        if (owners[k]=="survival" and decision_point(r) and r.get("ready")
                                and survival_goal(r) and not danger(r["observation"])
                                and self.finished.get(k)!=r.get("intent_version")
                                and self.marker(r)!=self.handled.get(k)):
                            handoff_only.add(k)
                if (squad or duo_ai) and self.pending:
                    # Reserve both outstanding requests and peers finishing a
                    # job while someone else's inference is still in flight.
                    handoff_only.update(k for k,r in local.items()
                                        if owners[k] in ("local","survival") and (k in self.versions or
                                            decision_point(r) and r.get("ready") and survival_goal(r)
                                            and self.marker(r)!=self.handled.get(k)))
                from team_capabilities.camp.buddy_camp_pantry import lit_camp_fire
                guard=(local["buddy4"].get("observation") or {}).get("buddy") if squad else None
                starving=(guard and guard.get("hunger_max") and guard.get("hunger") is not None
                          and guard["hunger"]<=.2*guard["hunger_max"])
                for k,row in local.items():
                    actor=self.local_actors[k]
                    o=row.get("observation") or {}
                    w=o.get("world") or {}
                    b=o.get("buddy") or {}
                    if not b or danger(o) or now < max(actor.cooldown,actor.dodge_until,actor.voice_until):
                        busy.add(k)
                    if (w.get("phase")=="night" or w.get("phase")=="dusk" and (w.get("seconds_until_next_phase") or 0)<50):
                        if not b or k in self.urgent_offers:
                            busy.add(k)
                        elif not light(o):
                            # A lit pit allows rest and camp meals, not a trip into the dark.
                            camp_light_only.add(k)
                            if not lit_here(o):
                                if not starving or not lit_camp_fire(dict(row,_independent_cook=True)):
                                    busy.add(k)
                                elif k!="buddy4":
                                    handoff_only.add(k)
                expedition_busy=busy|handoff_only|camp_light_only|({"buddy2"} if self.ponds.water.active else set())
                self.offers=expedition_orders(self,rows,external,restricted,expedition_busy)
                if coordinated:
                    from team_capabilities.execution.team_orders import field_orders
                    field_orders(self,local,expedition_busy,restricted,now)
                plan_camp_and_pond(self,local,now,restricted,busy,cfg=cfg,handoff_only=handoff_only)
                # Only a handoff actually assigned this tick can defer a new review.
                recipients={t["target_buddy_id"] for _,t in self.camp.orders.values() if t["type"]=="give_buddy"}
                for k in review-self.camp.orders.keys()-recipients:
                    owners[k]="model"
                if squad:
                    for k in handoff_only & local.keys():
                        local[k]["_ai_turn"]=True
                if solo_ai or duo_ai:
                    # Use the same emergency-only gate between plans and while
                    # waiting. Local errands must not invalidate a pending answer.
                    for row in local.values():
                        row["_ai_turn"]=True
                managers = set(camp_manager_slots(cfg))
                if cfg.get("duo_wendy") and set(local)=={"buddy1","buddy2"}:
                    # Wendy manages the first pot locally and also needs live recipes.
                    local["buddy1"]["_duo_kitchen"]=True
                # Sender checks the receiver's live ready bit before local
                # work suppresses that receiver's planner request.
                for slot in sorted(rows, key=self.pond_receivers.__contains__):
                    row=rows[slot]
                    if slot in external:
                        row["ready"]=False
                        continue
                    if owners[slot] in ("player","model","executor"):
                        if owners[slot]=="executor" and not self.pending:
                            row["ready"]=False
                        continue
                    if (slot in managers or row.get("_duo_kitchen")) and not self.pending and row.get('ready') and not row.get('active_task_id'):
                        o=row.get('observation') or {}
                        control=row.get('interaction') or {}
                        if control.get('enabled') and control.get('mode')=='autonomous' and o.get('token') and o.get('recipes') and not danger(o):
                            for rid in ('researchlab','firepit','fishingrod','cookpot','cutstone','boards','transistor','researchlab2','tent','rope','farm_plow_item','farm_hoe','shovel','wateringcan','hammer'):
                                if rid in o['recipes'] or (o.get('token'),rid) in self.roles.queried:continue
                                key=(o.get('token'),rid)
                                if now<self.recipe_retry.get(key,0):continue
                                try:
                                    await super().rpc('buddy_recipes',revision=control['revision'],binding_token=o['token'],recipe_id=rid,buddy_id=slot)
                                    self.roles.queried.add(key)
                                    self.recipe_retry.pop(key,None)
                                except Exception:self.recipe_retry[key]=now+15
                                break
                    if await self.local_actors[slot].step(self,data,manager=slot in managers,restricted=restricted_actions_for(slot,cfg)):
                        self.director.idle_since.pop(slot,None)
                        if len(rows)==1 and not self.pending:return {**data,"paused":True}
                        # Other actors can still request a review. Keep this member visible as context.
                        row["ready"]=False
                    elif coordinated and row.get("_strategy") and not self.pending:
                        # A stalled worker can still request a native board after a grace period.
                        if row.get('ready') and not row.get('active_task_id'):
                            self.director.idle_since.setdefault(slot,now)
                        else:
                            self.director.idle_since.pop(slot,None)
                        if now-self.director.idle_since.get(slot,now)<18:
                            row["ready"]=False
                        elif now>=self.director.next_call:
                            self.director.stalled.add(slot)
                    elif (self.local_routines and not self.pending and row.get("ready")
                          and slot not in self.individual.active
                          and not (row.get("_avoid_blind_search") and decision_point(row))
                          and (local_work_in_progress(row,self.local_actors[slot],time.monotonic())
                               or review_cooldown(row,self.review_after.get(slot),time.monotonic()))):
                        # Only suppress a new request. Preserve visibility to teammates
                        # and let an existing model response go through version checks.
                        row["ready"]=False
            return data

    return ForageClient
