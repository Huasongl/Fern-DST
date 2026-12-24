"""Bounded, world-scoped recovery hints. Never restore inventory, jobs or threats."""
from collections import defaultdict
from math import floor, isfinite
import json
from pathlib import Path
import re

LANDMARKS = {"pond", "tallbirdnest", "spiderden"}
RESOURCES = {"goldnugget","rocks","log","twigs","cutgrass","flint","berries","carrot","charcoal","silk"}


def _read(file, world):
    try:
        if file.stat().st_size > 4_000_000:
            return {}
        data = json.loads(file.read_text(encoding="utf8"))
        if data.get("world_id") == world and data.get("version") == 1:
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _valid(x):
    return type(x) in (float,int) and abs(x)<1_000_000 and isfinite(x)


class SurveyCache:
    def __init__(self, root, world):
        self.world, self.next_save = world, 0
        self.folder = (Path(root) / world if root and isinstance(world,str)
                       and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}",world) else None)

    def restore(self,survey,tick):
        if not self.folder:return
        graph = _read(self.folder/'world_graph.json',self.world)
        regions=defaultdict(list)
        for c in (graph.get("cells") or [])[:16384]:
            if not isinstance(c,dict) or not c.get("land"):continue
            x,z=c.get("gx"),c.get("gz")
            if not (_valid(x) and _valid(z)):continue
            survey.visits[(floor(x/8),floor(z/8))]=tick-1
            if isinstance(c.get("node_id"),str):regions[c["node_id"]].append((x*4,z*4))
        for site in (graph.get("pois") or [])[:128]:
            if not isinstance(site,dict):continue
            kind=site.get("prefab")
            x,z=site.get("x"),site.get("z")
            if kind in LANDMARKS and _valid(x) and _valid(z):
                survey.sites[kind,(round(x),round(z))]=((floor(x/32),floor(z/32)),(x,z),tick-1,"pois")
        data=_read(self.folder/'team_survey.json',self.world)
        stamp=data.get("tick")
        # Keep only planning landmarks. Do not restore arrival, ownership or
        # interaction privileges from a prior controller process.
        if _valid(stamp) and 0<=stamp<=tick and isinstance(data.get("buildings"),list):
            from team_capabilities.perception.buddy_strategy import ANCHORS
            from team_capabilities.perception.buddy_household import _refresh_sites
            sites=[]
            for site in data["buildings"][:128]:
                if (not isinstance(site,dict) or not isinstance(site.get("prefab"),str)
                        or site["prefab"] not in ANCHORS or not _valid(site.get("x"))
                        or not _valid(site.get("z")) or site.get("status") not in ("unconfirmed","missing","unavailable")):continue
                sites.append(site)
            survey.building_world=self.world
            _refresh_sites(survey.building_memory,[dict(places=dict(buildings=sites))])
        restored=_valid(stamp) and 0<=tick-stamp<1600
        if restored:
            for row in (data.get("sites") or [])[:512]:
                if not isinstance(row,list) or len(row)!=6:continue
                kind,guid,x,z,seen,source=row
                if (not all(map(_valid,(x,z,seen))) or seen>tick or not isinstance(kind,str)
                        or kind not in RESOURCES or source not in ("nearby","work_targets")):continue
                key=guid if type(guid) is int else (round(x),round(z))
                survey.sites[kind,key]=((floor(x/32),floor(z/32)),(x,z),seen,source)
        # Legacy graph stores a product per region, not per tile. Use only as
        # a scouting hint, never a harvest coordinate or a mineral count.
        for node,products in (graph.get("products") or {}).items():
            points=regions.get(node)
            if not points or "goldnugget" not in products:continue
            x=sum(p[0] for p in points)/len(points)
            z=sum(p[1] for p in points)/len(points)
            gx,gz=min(points,key=lambda p:(p[0]-x)**2+(p[1]-z)**2)
            zone=(floor(gx/32),floor(gz/32))
            survey.historical_mines.add(zone)
            survey.mine_landings[zone]=(gx,gz)

    def save(self,survey,tick):
        if not self.folder or tick<self.next_save:return
        self.next_save=tick+20
        sites=[[kind,guid if type(guid) is int else None,*pos,at,src]
               for (kind,guid),(_,pos,at,src) in survey.sites.items()
               if kind in RESOURCES and src in ("work_targets","nearby")][:512]
        try:
            self.folder.mkdir(exist_ok=True,parents=True)
            f=self.folder/'team_survey.json'
            tmp=f.with_suffix(".tmp")
            from team_capabilities.perception.buddy_strategy import ANCHORS
            buildings=[b for b in survey.building_memory.values()
                       if survey.building_world==self.world and b["prefab"] in ANCHORS][-128:]
            tmp.write_text(json.dumps(dict(version=1,world_id=self.world,tick=tick,sites=sites,buildings=buildings),
                                      allow_nan=False,separators=(",",":")),encoding="utf8")
            tmp.replace(f)
        except (OSError,ValueError):
            pass
