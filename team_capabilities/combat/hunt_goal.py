"""Keep evidence for the planner. This module cannot choose or issue a trip."""
from team_capabilities.combat.buddy_hunts import dist, point, guard_needs_protein

PATH_FAILURES = {"move_to_blocked_destination", "move_to_shore_blocked",
                 "distant_move_to_unreachable", "move_arrival_without_progress"}


class HuntGoal:
    def __init__(self):
        self.run = None
        self.checked = []

    def observe(self, row):
        o = row["observation"]
        b, w = o["buddy"], o["world"]
        run = (w.get("world_id"), w.get("day"), b.get("guid"), b.get("prefab"))
        if run != self.run or b.get("dead"):
            self.run, self.checked = run, []
        if b.get("prefab") != "wathgrithr" or b.get("dead"):
            return
        bag = b.get("inventory") or {}
        pos = b.get("position")
        if not point(pos):
            return
        # The model may name tasks freely. Only failed movement to this location
        # and physical visits count. A lighting detour says nothing about the site.
        tasks = (row.get("current_task_board") or {}).get("tasks") or ()
        failed = [t["target"] for t in tasks if (t.get("target") or {}).get("type")=="move_to"
                  and (t.get("status") in ("failed","expired") or
                       t.get("status")=="blocked" and t.get("blocked_reason") in PATH_FAILURES)]
        hh = row.get("household") or {}
        sightings = [p for p in hh.get("hunt_marks") or () if point(p)
                     and p.get("kind") in ("tallbird","tallbirdnest") and p.get("world_id",run[0])==run[0]]
        regions = []
        for p in row.get("hunting_regions") or ():
            if not point(p) or p.get("world_id")!=run[0] or p.get("kind") not in ("Rocky","BGRocky"):
                continue
            if any(dist(p,prev)<16 for prev in self.checked):
                continue
            if dist(pos,p)<=12 or any(dist(p,t)<=12 for t in failed):
                self.checked.append(dict(x=p["x"],z=p["z"]))
            else:
                regions.append(dict(x=p["x"],z=p["z"],地形=p["kind"],距离=round(dist(p,pos))))
        self.checked = self.checked[-24:]
        return dict(大肉在包=sum(bag.get(p,0) for p in ("meat","cookedmeat")),
                    缺随身肉食=guard_needs_protein(row), 已查或受阻=len(self.checked),
                    近期目击或旧巢=[dict(类型=p["kind"],x=p["x"],z=p["z"],距今秒=p.get("age"))
                                   for p in sightings[:4]],
                    未核实岩地=regions[:6])
