"""Deterministic supply stress test, not a DST server. Time, sightings,
successful combat, harvest and transit are scenario inputs. Food credit
requires a real controller attack, pickup, optional cook and eat order."""
from pathlib import Path
from unittest import TestCase

from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from . import test_guard_hunter as guard


def replay(*, gold=True, pot_day=2, opportunities=2, berries=True, trace=False, bird_days=(1,2,3,4,5), pond_backup=False):
    g=guard.GuardHunter()
    g.setUp()
    g.pick()
    b,o,bag=g.b,g.o,g.bag
    b.update(hunger_max=120,hunger=120)
    for k,r in g.rows.items():
        ob=r["observation"]
        ob.update(host_manager=k=="buddy2",owner=dict(guid=22))
        ob["buddy"]["guid"]=20+int(k[-1])
        ob["capabilities"]+=["cook_meal"]
    g.rows["buddy2"]["observation"]["buddy"]["prefab"]="wickerbottom"
    cfg=for_roster(load_config(Path(__file__).resolve().parents[2]/"team_config.example.json"),g.rows)
    limits={s:restricted_actions_for(s,cfg) for s in g.rows}
    c=CampDispatch()
    g.row["_independent_cook"]=True
    if gold:
        bag.update(flint=2,twigs=2,rocks=2,goldnugget=4)
        for name in ("spear_wathgrithr","wathgrithrhat"):
            rec=o["recipes"][name]
            rec["ready"]=True
            g.sync()
            assert g.patch().get("recipe_id")==name
            for part in rec["ingredients"]:
                bag[part["prefab"]]-=part["count"]
                if not bag[part["prefab"]]:
                    bag.pop(part["prefab"])
            bag[name]=1
        g.kit()
    pit=dict(id="building:21",prefab="firepit",status="observed",x=1,z=2,arrived=True)
    pot=dict(id="building:93",prefab="cookpot",status="observed",x=2,z=1,arrived=True)
    o["refueling"]=dict(available=True,targets=[dict(building_id=pit["id"],prefab="firepit",lit=True,distance=1,guid=21)])
    energy=dict(meat=25,froglegs=12.5,meatballs=62.5)
    report=[]
    starved=False
    for day in range(1,6):
        low=b["hunger"]
        drops=meals=snacks=0
        have_pot=day>=pot_day
        o["places"]["buildings"]=[pit]+([pot] if have_pot else [])
        # Two independent ponds or a single bird, not an instantly respawning quarry.
        windows=(90,210,270)[:opportunities]
        for second in range(0,480,15):
            phase,left=("day",300-second) if second<300 else (("dusk",420-second) if second<420 else ("night",480-second))
            for r in g.rows.values():
                r["observation"]["world"].update(day=day,phase=phase,seconds_until_next_phase=left)
            bird = gold and day in bird_days and second==90
            if second in windows and (bird or not gold or day not in bird_days or pond_backup):
                kind="tallbird" if bird else "frog"
                meat="meat" if bird else "froglegs"
                prey=dict(g.frog,prefab=kind,health=800 if bird else 100,hostile=bird,guid=day*1000+second)
                o["enemies"]=[prey]
                g.sync()
                order=guard.Forager("buddy4").patch(g.row,day*480+second)
                o["enemies"]=[]
                if order and order["tasks"][0]["target"].get("target_guid")==prey["guid"]:
                    for item in range(2 if bird else 1):
                        guid=prey["guid"]+item+1
                        o["nearby"]=[dict(prefab=meat,product=meat,kind="pickup",guid=guid,
                                          x=2,z=2,distance=2,can_take=True)]
                        g.sync()
                        grab=guard.Forager("buddy4").patch(g.row,day*480+second+item+1)
                        pickup = None
                        if grab:
                            native=guard.CompanionTasks()
                            native.adopt(guard.validate_plan(grab,g.row),o)
                            pickup = native.next_action(o)
                        o["nearby"]=[]
                        if pickup and pickup[1]=="collect" and pickup[2].get("target_guid")==guid:
                            bag[meat]=bag.get(meat,0)+1
                            drops+=1
            # Start at camp and eat carried leftovers before departure.
            if second==0 or 135<=second<420:
                if have_pot and berries and second==135:
                    bag["berries"]=6
                o["foods"]=[dict(prefab=p,count=bag[p],hunger_delta=n,health_delta=1,sanity_delta=0)
                            for p,n in energy.items() if bag.get(p)]
                o["camp_work"]=dict(available=True,fixtures=[dict(building_id=pot["id"],prefab="cookpot",
                    phase="closed",items=[],contents_known=True)] if have_pot else [],meals=[
                    dict(product="meatballs",ingredients=["berries"]*3+[p],cook_seconds=15)
                    for p in ("meat","froglegs") if have_pot and bag.get(p) and bag.get("berries",0)>=3])
                g.sync()
                c.plan(g.rows,day*480+second,limits,cfg=cfg)
                target=c.board("buddy4",g.row)["tasks"][0]["target"] if "buddy4" in c.orders else {}
                def spend(p):
                    bag[p]-=1
                    if not bag[p]:
                        bag.pop(p)
                if target.get("type")=="cook_meal":
                    for p in target["ingredients"]:
                        spend(p)
                    bag["meatballs"]=bag.get("meatballs",0)+1
                if target.get("type")=="eat":
                    food=target["prefab"]
                    spend(food)
                    b["hunger"]=min(120,b["hunger"]+energy[food])
                    meals+=int(food=="meatballs")
                    snacks+=int(food!="meatballs")
                if trace and target:
                    print(day,second,round(b["hunger"]),target["type"],target.get("prefab",""))
            b["hunger"]=max(0,b["hunger"]-75*15/480)
            low=min(low,b["hunger"])
            if b["hunger"]<=0:
                starved=True
                break
        report.append((day,round(low,1),drops,meals,snacks))
        if starved:
            break
    return report


class GuardFoodWindow(TestCase):
    def test_two_ponds_or_alternating_birds_and_frogs(self):
        for opts in (dict(gold=False),dict(bird_days=(1,4),pond_backup=True),dict(gold=True)):
            with self.subTest(opts=opts):
                days = replay(**opts)
                self.assertEqual(len(days),5)
                self.assertGreater(min(row[1] for row in days),0)
                self.assertGreaterEqual(sum(row[3] for row in days),3)

    def test_supply_failures_cannot_be_counted_as_stable_food(self):
        for opts in (dict(berries=False),dict(pot_day=4),dict(opportunities=1),dict(opportunities=0)):
            with self.subTest(opts=opts):
                days = replay(gold=False,**opts)
                self.assertEqual(days[-1][1],0)
                self.assertLessEqual(days[-1][0],3)
