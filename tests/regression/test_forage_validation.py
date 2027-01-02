from copy import deepcopy
from unittest import TestCase

from executor.companion_tasks import CompanionTasks, check_nextgen_safety, _repeated_forage_leg
from team_capabilities.combat.buddy_hunts import check_hunting_trip, meal_bank
from team_capabilities.planning.buddy_advisor_bridge import validate_plan_firewall
from team_capabilities.planning.model_backend import normalize_task_arguments


class ForageValidation(TestCase):
    def setUp(self):
        self.hole = dict(guid=103027, x=-366.13, z=-42.4)
        self.obs = dict(
            capabilities=["move", "deploy_structure_item"],
            buddy=dict(prefab="wathgrithr", inventory={"trap": 1},
                       position=dict(x=-374.05, z=-45.97)),
            world=dict(day=9, phase="day", time=.44),
            camp_work=dict(rabbit_holes=[self.hole]),
        )
        self.row = dict(observation=self.obs, interaction=dict(mode="autonomous"))
        self.move = dict(id="rabbit_approach", type="move_to", x=-366.13, z=-42.4)
        self.deploy = dict(type="deploy_structure_item", prefab="trap", x=-366.13, z=-42.4)

    def test_deployment_rechecks_latest_trap_not_stale_plan(self):
        check = lambda: check_nextgen_safety("deploy_structure_item", self.deploy, self.obs)
        self.assertIsNone(check())
        self.obs["buddy"]["inventory"].clear()
        self.assertEqual(check()[0], "rabbit_hole_unavailable")
        task = dict(id="d10_set_trap", target=self.deploy, status="ready")
        self.hole["occupied"] = True
        self.obs["buddy"]["inventory"]["trap"] = 1
        self.assertEqual(check()[0], "rabbit_hole_unavailable")
        CompanionTasks.progress(task, {}, {"_companion": self.obs})
        self.assertEqual(task["status"], "ready")
        for ready in (False, True):
            self.obs["camp_work"]["rabbit_traps"] = [dict(guid=333, ready=ready, x=-366.1, z=-42.4)]
            self.assertEqual(check()[0], "trap_already_set")
            task["status"] = "ready"
            CompanionTasks.progress(task, {}, {"_companion": self.obs})
            self.assertEqual(task["status"], "done")

    def test_day10_no_automatic_long_detour_for_old_ponds(self):
        self.obs["buddy"].update(position=dict(x=-332.83,z=-83.1), inventory=dict(log=2,cutgrass=3),
                                 hunger=27,hunger_max=120,health=158,health_max=200)
        self.obs["world"]["season"] = "autumn"
        ponds = [dict(kind="pond",x=x,z=z,age=120,remembered=True)
                 for x,z in [(-326.4,-189.3),(-349.8,-205.2)]]
        args = (self.obs, ponds, {"spear_wathgrithr"}, 110)
        home = dict(x=-426,z=-94)
        self.assertIsNotNone(meal_bank(*args))
        self.assertIsNone(meal_bank(*args, trio_home=home))
        ponds.append(dict(kind="frog",x=-332.83,z=-60,age=2))
        self.assertIsNotNone(meal_bank(*args, trio_home=home))

    def test_day10_auto_snack_loop_leaves_direct_orders_untouched(self):
        task = dict(id="0_snack_92a0d4f8f2ee",target=dict(type="move_to",x=-328.48,z=-154.97))
        rec = dict(waypoint_origins=[[-324,-107.95],[-324,-115.59],[-320.14,-115.99]])
        pos = dict(x=-323.65,z=-112.36)
        turn = dict(x=-324,z=-116)
        self.assertTrue(_repeated_forage_leg(task,rec,turn,pos))
        self.assertFalse(_repeated_forage_leg(task,rec,dict(x=-324,z=-120),pos))
        self.assertFalse(_repeated_forage_leg(dict(task,id="player"),rec,turn,pos))

    def normalize(self, *tasks):
        plan = dict(assignments=dict(buddy4=dict(tasks=list(tasks))))
        return normalize_task_arguments(plan, members=dict(buddy4=self.row))

    def test_guid_resolves_on_any_character(self):
        for prefab in ("wendy", "wickerbottom", "wathgrithr", "wilson"):
            self.obs["buddy"]["prefab"] = prefab
            task = dict(type="place_rabbit_trap", hole_guid=103027, id="trap_here")
            self.assertTrue(self.normalize(task))
            self.assertEqual(task, dict(self.deploy, id="trap_here"))
            self.assertFalse(self.normalize(task))
            validate_plan_firewall(dict(tasks=[dict(target=self.deploy)]), self.row, slot="buddy4")

    def test_approach_and_dependent_drop(self):
        task = dict(type="drop_item", prefab="trap", count=1, depends_on=["rabbit_approach"])
        self.assertFalse(self.normalize(task))
        self.assertTrue(self.normalize(self.move, task))
        self.assertEqual(task, dict(self.deploy, depends_on=["rabbit_approach"]))
        check_hunting_trip(dict(tasks=[dict(id=self.move["id"], target=self.move)]), self.row)

    def test_reject_stale_occupied_claimed_and_distant_sites(self):
        for changes in (dict(occupied=True), dict(collapsed=True), dict(x=120)):
            self.obs["camp_work"]["rabbit_holes"] = [dict(self.hole, **changes)]
            self.assertFalse(self.normalize(dict(type="place_rabbit_trap", hole_guid=103027)))
            with self.assertRaisesRegex(ValueError, "old rabbit"):
                check_hunting_trip(dict(tasks=[dict(id=self.move["id"], target=self.move)]), self.row)
        self.obs["camp_work"]["rabbit_holes"] = [self.hole]
        self.obs["_team_claimed_guids"] = [103027]
        self.assertFalse(self.normalize(dict(type="place_rabbit_trap", hole_guid=103027)))
        self.obs["_team_claimed_guids"] = []
        self.assertFalse(self.normalize(dict(type="place_rabbit_trap", hole_guid=12)))
        self.obs["buddy"]["inventory"].clear()
        self.assertFalse(self.normalize(dict(type="place_rabbit_trap", hole_guid=103027)))

    def test_pond_wait_uses_scheduled_day_not_current_dusk(self):
        self.obs["world"].update(phase="dusk", time=.8407253742218)
        pond = dict(kind="pond", x=-496.8, z=-81.9, frog_recheck_days=.1593)
        self.row["household"] = dict(hunt_marks=[pond])
        task = dict(id="d10_pond_check", target=dict(type="move_to", x=-492, z=-84))
        with self.assertRaisesRegex(ValueError, "not due"):
            check_hunting_trip(dict(tasks=[task]), self.row)
        task["start_at"] = dict(day=10, phase="day")
        check_hunting_trip(dict(tasks=[task]), self.row)
        pond["frog_recheck_days"] = .21
        with self.assertRaisesRegex(ValueError, "not due"):
            check_hunting_trip(dict(tasks=[task]), self.row)

    def test_night_equip_needs_live_fire_until_dawn(self):
        self.obs["world"].update(phase="night", next_phase="day", seconds_until_next_phase=45)
        self.obs["buddy"]["in_light"] = True
        self.obs["equipment"] = [dict(slot="hands", prefab="torch", equipped=True, usable=True)]
        fire = dict(prefab="firepit", lit=True, distance=2.7, x=-374, z=-43.27,
                    burn_seconds=234, fire_data_source="server_fueled")
        self.obs["refueling"] = dict(available=True, targets=[fire])
        plan = dict(tasks=[dict(target=dict(type="equip", prefab="spear_wathgrithr"))])
        validate_plan_firewall(plan, self.row, slot="buddy4")
        for changes in (dict(lit=False), dict(distance=7), dict(x=0), dict(burn_seconds=20),
                        dict(fire_data_source=None)):
            row = deepcopy(self.row)
            row["observation"]["refueling"]["targets"][0].update(changes)
            with self.assertRaisesRegex(ValueError, "night_light_lock"):
                validate_plan_firewall(plan, row, slot="buddy4")
