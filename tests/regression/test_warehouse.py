import unittest
from copy import deepcopy
from . import test_foundation as tf
from team_capabilities.camp.buddy_camp import notes
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.survival.buddy_evening import check_plan
from team_capabilities.camp.buddy_warehouse import warehouse_hint,handoff
from team_capabilities.camp.buddy_stockpile import stockpile
from executor.companion_tasks import CompanionTasks
from executor.board_contract import validate_plan
from .test_production_rules import recipe


def box(guid,x=2,**contents):
    items=[dict(prefab=k,count=n,slot=i+1) for i,(k,n) in enumerate(contents.items())]
    return dict(guid=guid,prefab="treasurechest",x=x,z=0,distance=3,
                contents_known=True,items_complete=True,items=items,free_slots=9-len(items),slot_count=9)


class Warehouse(unittest.TestCase):
    def setUp(self):
        f=self.f=tf.Foundation()
        f.setUp()
        f.o["capabilities"]+=["storage","craft"]
        f.a["observation"]["capabilities"].append("give_buddy")
        f.o.update(buddy_id="buddy2",containers=[],farm=dict(near_home=True,has_seed_bin=False,has_supplies_bin=False))
        f.o["places"].update(home=dict(x=0,z=0,anchor_id=f.building["id"]),buildings=[f.building])
        f.o["recipes"]["treasurechest"]=recipe("treasurechest",dict(boards=3),ready=True,placement=True)
        f.b["inventory"]=dict(log=6,twigs=4,cutgrass=20,boards=6)

    def bins(self,**contents):
        f=self.f
        f.o["farm"].update(has_seed_bin=True,has_supplies_bin=True,seed_bin=9,supplies_bin=11)
        f.o["containers"]=[box(9,2),box(11,-2,**contents)]
        return f.o["containers"][1]

    def update(self):
        f=self.f
        f.refresh()
        hh=f.r["household"]
        hh["stockpile"]=stockpile(f.rows)
        hh["unload"]=handoff(f.rows)
        return hh

    def propose(self):
        self.update()
        return warehouse_hint(self.f.r).get("候选动作")

    def test_disjoint_domains(self):
        f=self.f
        self.assertEqual(self.propose()["recipe_id"],"treasurechest")
        self.assertEqual(f.run_next(),"place")
        f.o["farm"].update(has_seed_bin=True,seed_bin=9)
        f.o["containers"]=[box(9)]
        f.o["structures"]=deepcopy(f.o["containers"])
        second=self.propose()
        self.assertGreater(((second["x"]-2)**2+second["z"]**2)**.5,second["radius"])
        self.assertEqual(f.run_next(),"place")
        f.o["farm"].update(has_supplies_bin=True)
        self.assertFalse(self.propose())

    def test_dont_claim_on_reload_or_legacy(self):
        f=self.f
        f.o["containers"]=[box(55)]
        self.assertFalse(self.propose())
        f.o["containers"]=[]
        f.o["farm"]=dict(near_home=True)
        self.assertFalse(self.propose())

    def test_deposit_guard(self):
        f=self.f
        chest=self.bins()
        action=self.propose()
        self.assertEqual(action,dict(type="deposit",container_guid=11,prefab="cutgrass",count=10))
        check_plan(dict(tasks=[action]),f.r)
        self.assertEqual(f.run_next(),"deposit")
        for bad in (dict(action,container_guid=9),dict(action,container_guid=44),dict(action,count=11),
                    dict(action,prefab="log"),dict(action,type="withdraw")):
            with self.assertRaises(ValueError):check_plan(dict(tasks=[dict(target=bad)]),f.r)
        with self.assertRaises(ValueError):check_plan(dict(tasks=[action,action]),f.r)
        chest.update(reason="chest_busy")
        self.assertFalse(self.propose())
        with self.assertRaises(ValueError):check_plan(dict(tasks=[action]),f.r)

    def test_emergency_restock_has_priority_then_stop(self):
        f=self.f
        self.bins(cutgrass=10)
        f.b["inventory"].update(cutgrass=2)
        self.assertEqual(self.propose(),dict(type="withdraw",container_guid=11,prefab="cutgrass",count=3))
        self.assertEqual(f.run_next(),"withdraw")
        f.b["inventory"]["cutgrass"]=5
        self.assertFalse(self.propose())

    def test_pull_for_pit_and_no_ping_pong(self):
        f=self.f
        f.o["recipes"]["firepit"]=recipe("firepit",dict(log=2,rocks=12),placement=True)
        self.bins(rocks=10)
        f.b["inventory"].update(rocks=5,cutgrass=6)
        self.assertEqual(self.propose(),dict(type="withdraw",container_guid=11,prefab="rocks",count=7))
        f.b["inventory"].update(rocks=12)
        self.bins(rocks=3)
        self.assertFalse(self.propose())

    def test_manual_and_survival_override(self):
        f=self.f
        self.bins()
        for obj,field,value in ((f.b,"hunger",30),(f.b,"sanity",10),(f.o,"enemies",[{}]),
                (f.o["world"],"phase","dusk"),(f.r["interaction"],"mode","instruction"),
                (f.r["interaction"],"messages",[dict(source="voice",text="等一下")]),
                (f.r,"active_task_id","other"),(f.b,"position",dict(x=34,z=1))):
            old=obj.get(field)
            obj[field]=value
            self.assertFalse(self.propose(),field)
            obj[field]=old
        f.live.append(dict(id="other",status="ready",target=dict(type="farm_plot",plot_id="fill")))
        self.assertFalse(self.propose())

    def test_second_box_can_receive_timber_after_seed_box(self):
        f=self.f
        f.o["farm"].update(has_seed_bin=True,seed_bin=9)
        f.o["containers"]=[box(9)]
        f.o["places"]["buildings"].append(dict(box(9),status="observed",id="building:9"))
        f.o["recipes"]["treasurechest"].update(ready=False,reason="ingredients_missing")
        f.o["recipes"]["treasurechest"]["ingredients"][0].update(missing=3,carried=0)
        f.o["recipes"]["boards"]=recipe("boards",dict(log=4),ready=True)
        f.b["inventory"]["boards"]=0
        f.a["observation"]["buddy"]["inventory"]=dict(log=12)
        self.assertEqual(self.update()["unload"],dict(type="give_buddy",prefab="log",count=8,target_buddy_id="buddy2"))
        f.b["inventory"]["log"]=14
        self.assertFalse(self.update()["unload"])
        self.assertEqual(self.propose()["prefab"],"treasurechest")
        self.assertEqual(f.run_next(),"craft")

    def test_forager_keeps_tool_flint_after_one_trip(self):
        f=self.f
        self.bins(flint=8)
        f.a["observation"]["buddy"]["inventory"]=dict(flint=6)
        f.b["inventory"].update(flint=2)
        self.assertFalse(self.update()["unload"])
        f.a["observation"]["buddy"]["inventory"]["flint"]=16
        self.assertEqual(self.update()["unload"]["count"],10)

    def test_delivery_then_account_once(self):
        f=self.f
        self.bins()
        f.a["observation"]["buddy"]["inventory"]=dict(log=16)
        hh=self.update()
        self.assertEqual(hh["unload"],dict(type="give_buddy",prefab="log",target_buddy_id="buddy2",count=10))
        self.assertEqual(notes(f.s)["buddy1"]["近家交接"],hh["unload"])
        action=Forager("buddy1").patch(f.a,20)
        worker=CompanionTasks()
        worker.adopt(validate_plan(action,f.a),f.a["observation"])
        self.assertEqual(worker.next_action(f.a["observation"])[1],"give_buddy")
        f.a["observation"]["buddy"]["inventory"]["log"]=6
        f.b["inventory"]["log"]=16
        self.assertFalse(self.update()["unload"])
        self.assertEqual(f.r["household"]["stockpile"]["可用库存"]["log"],22)
        f.a["observation"]["buddy"].update(inventory=dict(rocks=20),position=dict(x=23,z=2))
        self.assertFalse(self.update()["unload"])
