"""Local frontier/memory adapter backed by WorldGraph two-level topological routing."""
import heapq
import math
import time
from collections import OrderedDict, deque
from contextlib import contextmanager

from common.task_timing import number
from executor.area_reservations import AreaReservations
from executor.navigation_intents import WORK_SOURCES, sources_for
from executor.region_resources import room_resources
from executor.world_graph import CELL, NEIGHBORS, MAX_SOURCES, WorldGraph, cell_at


LOCAL_ROUTE_LIMIT = 80
KNOWN_ROUTE_LIMIT = 320
CLOCKWORKS = frozenset(("knight","rook","bishop"))
CLOCKWORK_BUFFER = 12
CLOCKWORK_MEMORY = 45
POND_BUFFER = 14
BISHOPS = frozenset(("bishop", "bishop_nightmare"))
BISHOP_BUFFER = 22
BISHOP_MEMORY = 90
BISHOP_CELLS = tuple((x,z) for x in range(-6,7) for z in range(-6,7))
KNOWN_SOURCE_TTL = 900
ORE_SOURCE_TTL = 1600
EMPTY_AREA_TTL = 300
EMPTY_AREA_LIMIT = 320
ARRIVAL_RADIUS = .5  # jev_companion_perception.lua
ROAD_EXPLORE_BONUS = 12.0
TEAMMATE_REPEL_RADIUS = 24.0
TEAMMATE_REPEL_WEIGHT = 0.75
LONG_LEG_BONUS_WEIGHT = 0.25
# Express terrain confidence as a bounded detour, never an unconditional tier.
ROOM_BONUS = 16.0
TEAM_LEG_TTL = 10.0
EMPTY_SUPPLY_SECONDS = 30
EMPTY_SUPPLY_RADIUS = 8 * CELL
# A 20-unit scan covers a five-cell radius. Only score unknown cells,
# never route through them or assume that they contain usable ground.
VISION = tuple((x,z) for x in range(-5,6) for z in range(-5,6) if x*x+z*z<=25)
FOOD_PROBES = frozenset(("carrot","berries","berries_juicy","smallmeat","meat","froglegs"))
OPENING_PROBES = FOOD_PROBES | {"cutgrass", "twigs", "petals", "flint", "rocks", "log", "goldnugget"}
# Sparse fringe tiles can be tiny holes in an otherwise surveyed area.
COVERAGE_OFFSETS = tuple((i, j) for i in range(-3, 4) for j in range(-3, 4)
                         if i*i + j*j <= 9)
OPENING_BEARINGS = {"buddy1": "east", "buddy2": "north", "buddy3": "west", "buddy4": "south"}
TERRAIN_CLUES = {"grass": "perma_grass", "twigs": "ground_twigs"}


SURVEY_TITLES = {r: f"沿岸远探·{r}" for r in (100, 160, 220)}
# Coastal / coastal shore in the surface world's tile table. Unknown, void
# and blocked terrain are not shoreline observations.
COAST_TILES = frozenset((201, 202))
SHORE_SCAN = tuple((i,j) for i in range(-2,3) for j in range(-2,3) if 0<i*i+j*j<=5)


def pond_clusters(pois):
    """Observed ordinary ponds only. The same site keeps its identity after a reload."""
    sites = {(p["x"], p["z"]): p for p in pois if p.get("prefab") == "pond"
             and number(p.get("x")) and number(p.get("z"))}
    clusters = set()
    for center, p in sites.items():
        if str(p.get("node_id")).rsplit(":", 1)[-1] == "Pondopolis":
            clusters.add(center)
        group = [xy for xy in sites if math.dist(center, xy) <= 16]
        if len(group) >= 3:
            clusters.update(group)
    return tuple(clusters)


def crosses_ponds(start, end, ponds):
    # Outside: reject even a long stride with two clear endpoints. Inside:
    # increase nearest-bank clearance without cutting closer to any nearer bank.
    if not ponds:
        return False
    ax, az = start
    dx, dz = end[0]-ax, end[1]-az
    length_sq = dx*dx + dz*dz
    if not length_sq:
        return False
    initial = min((x-ax)**2 + (z-az)**2 for x,z in ponds)
    limit = min(initial, POND_BUFFER**2)
    for x,z in ponds:
        t = max(0., min(1., ((x-ax)*dx + (z-az)*dz)/length_sq))
        if (ax-x+t*dx)**2 + (az-z+t*dz)**2 < limit - 1e-6:
            return True
        if initial < POND_BUFFER**2 and (end[0]-x)**2 + (end[1]-z)**2 <= initial:
            return True
    return False


def _fresh_source(source, now):
    ore=source.get("prefab")=="rock2" and source.get("work")=="MINE"
    return source["available"] and 0<=now-source["seen_at"]<=(ORE_SOURCE_TTL if ore else KNOWN_SOURCE_TTL)


def survey_band(task):
    """Only locally assigned survey tasks opt in. Leave player orders alone."""
    if task.get("id","").startswith("0_snack_"):
        if task.get("title") in ("分区顺收","外出找猎场"):
            return "breadth" if (task.get("target") or {}).get("direction")=="east" else "opening"
        return next((r for r,title in SURVEY_TITLES.items() if task.get("title")==title), None)


def _quiet_scan(observed):
    if observed.get("escape") or (observed.get("perception") or {}).get("hazards"):
        return False
    return all(isinstance(e, dict) and e.get("prefab") in ("rabbit", "gobbler")
               and e.get("hostile") is False and not e.get("targeting_buddy")
               and not e.get("targeting_owner") for e in observed.get("enemies") or ())


def shore_normal(cells, cell):
    """Estimate the direction to observed water, following bends in the coast."""
    gx,gz=cell
    x=z=0.
    for dx,dz in SHORE_SCAN:
        info=cells.get((gx+dx,gz+dz))
        if info and info.get("land") is False and info.get("tile") in COAST_TILES:
            weight=1./(dx*dx+dz*dz)
            x+=dx*weight
            z+=dz*weight
    n=math.hypot(x,z)
    if n>.1:return x/n,z/n


def _terrain_match(sources, prefabs):
    return bool(sources and (sources.intersection(prefabs) or
                any(s in sources and hint in prefabs for s, hint in TERRAIN_CLUES.items())))

# Generation tables include rare spawns, e.g. one gold vein in a forest.
# Keep these as weak hints. Actual matching memory and failed legs rank first.
def _habitat_bonus(sources, info, tiles, priors):
    if not sources:
        return 0.0
    room = info.get("room_type") or ""
    expected = priors.get(room, ())
    tile = tiles.get(info.get("tile"))
    weak = ROOM_BONUS if _terrain_match(sources, expected) else 0.0
    if "rock2" in sources or "rock1" in sources:
        if room in ("BGRocky", "Rocky", "GenericRockyNoThreat", "MolesvilleRocky", "RockyBuzzards"):
            return 36.0 if room == "GenericRockyNoThreat" else 31.0
        if room in ("TallbirdNests", "Tallbirdfield", "SpiderVillage", "HoundyBadlands", "BGChessRocky"):
            return 0.0
        if tile == "ROCKY" or room == "BGDirt":
            return 25.0
        if "rock2" in sources and "rock1" not in sources:
            return weak * .5
    if "poop" in sources and (tile == "SAVANNA" or room in ("BGSavanna","Plain","BeefalowPlain","BarePlain")):
        return 28.0
    if sources.intersection(("berrybush","berrybush_juicy","carrot_planted")):
        if room in ("BGGrass","BGDeciduous") or tile in ("GRASS","DECIDUOUS"):
            return 23.0
    if "evergreen" in sources and (tile in ("FOREST","DECIDUOUS") or room in ("BGForest","BGDeepForest","BGDeciduous")):
        return 23.0
    if "grass" in sources:
        if tile == "SAVANNA" or room in ("BGSavanna", "Plain", "BeefalowPlain"):
            return 32.0
        if tile == "GRASS" or room == "BGGrass":
            return 25.0
        if tile == "FOREST" or room in ("BGForest", "BGDeepForest"):
            return 0.0
    if "sapling" in sources and (tile in ("GRASS","FOREST") or room in ("BGGrass","BGForest")):
        return 20.0
    return weak


DIRECTIONS = {
    "east": (1.0, 0.0),
    "west": (-1.0, 0.0),
    "north": (0.0, 1.0),
    "south": (0.0, -1.0),
    "ne": (0.70710678, 0.70710678),
    "nw": (-0.70710678, 0.70710678),
    "se": (0.70710678, -0.70710678),
    "sw": (-0.70710678, -0.70710678),
}


class ResourceSearch:
    def __init__(self, clock=time.monotonic, *, graph: WorldGraph | None = None):
        self.clock = clock
        self.graph = graph if graph is not None else WorldGraph(clock=clock)
        if not hasattr(self.graph, "area_reservations"):
            self.graph.area_reservations = AreaReservations(self.graph.clock)
            self.graph.area_reservations.reset(self.graph.world_id)
            self.graph._empty_routes = {}
        self._area_choices = {}
        self._area_lease = None
        self._candidate_supply = []
        self._preview = False
        self._stocks = {}
        self.tiles = {}
        # CompanionTasks clones share this graph, but not their task clocks.
        # Negative evidence is transient and never part of graph persistence.
        if not hasattr(self.graph, "_empty_search_areas"):
            self.graph._empty_search_areas = OrderedDict()
            self.graph._empty_search_world = self.graph.world_id
        if not hasattr(self.graph, "_scan_passes"):
            self.graph._scan_passes = OrderedDict()
        if not hasattr(self.graph, "_scout_legs"):
            self.graph._scout_legs = {}
        if not hasattr(self.graph, "_food_paths"):
            self.graph._food_paths = deque(maxlen=48)
            self.graph._food_claims = {}
        if not hasattr(self.graph, "_frontier_claims"):
            self.graph._frontier_claims = {}
        if not hasattr(self.graph, "_grass_routes"):
            self.graph._grass_routes = {}
        if not hasattr(self.graph, "_search_trails"):
            self.graph._search_trails = {}
        if not hasattr(self.graph, "_landing_scans"):
            self.graph._landing_scans = OrderedDict()
        self.frontier_choice = None
        self.fanout = False
        self.quiet_scan = False
        self.grass_range = 0
        self.survey_home = None
        self.food_choice = None
        self.actor = self.bearing = self.cargo_origin = None
        self.world_id = self.graph.world_id
        self.cells = self.graph.cells
        self.sources = self.graph.sources
        self.paused = {}
        self.detours = deque(maxlen=8)
        # Actor-local. Replacing the board must not turn an interrupted
        # approach into a fresh shortcut; it is not a permanent map hazard.
        self.autonomous_travel = False
        self.pursuits = OrderedDict()
        self.contested_goals = deque(maxlen=8)
        self.detour_cells = set()
        self.ponds = ()
        self.pond_cells = set()
        # Separate per-actor history from the shared map. A failed approach
        # for one buddy does not invalidate another buddy's sighting.
        self.stalls = {}
        self.watch_supply = False
        self._dry_route = None
        self._dry_patches = deque(maxlen=16)
        self._dry_pause = None
        self.last_leg_result = None
        self.recent_legs = OrderedDict()
        self.recent_points = OrderedDict()
        self.probes = deque(maxlen=6)
        self.sightings = ()
        self.last_version = None
        self.position = None
        self.strategy = None
        self.inflight = None

    @contextmanager
    def preview(self):
        """TaskService can still reject a batch after observing all actors."""
        previous = self._preview
        self._preview = True
        try:
            yield
        finally:
            self._preview = previous

    def inherit_area(self, previous):
        if self.graph is previous.graph and previous._area_lease is not None:
            self._area_lease = previous._area_lease
            if previous is not self:
                previous._area_lease = None

    def observe(self, observed):
        if self.inflight:
            self.inflight.pop("_empty", None)
            self.inflight.pop("_landing", None)
        world = (observed.get("world") or {}).get("world_id")
        if isinstance(world, str) and world and world != self.world_id:
            self._area_choices.clear()
            self._candidate_supply = []
            if not self._preview:
                self._area_lease = None
            self.last_version = self.position = self.inflight = None
            self.paused.clear()
            self.detours.clear()
            self.pursuits.clear()
            self.contested_goals.clear()
            self.ponds = ()
            self.pond_cells.clear()
            self.detour_cells.clear()
            self.stalls.clear()
            self._dry_route = self._dry_pause = None
            self._dry_patches.clear()
            self.last_leg_result = None
            self.recent_legs.clear()
            self.recent_points.clear()
            self.probes.clear()
            self.sightings = ()
            self.world_id = world
        version = observed.get("version")
        if number(version) and number(self.last_version) and version < self.last_version:
            return
        if version != self.last_version:
            self._area_choices.clear()
        self.last_version = version
        actor = observed.get("buddy_id") or (observed.get("buddy") or {}).get("guid")
        if self.actor is not None and actor != self.actor:
            self.pursuits.clear()
            self.contested_goals.clear()
        self.actor = actor
        buddy = observed.get("buddy") or {}
        bag = buddy.get("inventory")
        self._stocks = dict(bag) if isinstance(bag, dict) else {}
        if not self._preview and self.actor and world and world == self.graph.world_id:
            trail = self.graph._empty_routes.get(self.actor)
            if trail and any(self._stocks.get(p, 0) > n for p, n in trail[-1][2].items()):
                self.graph._empty_routes.pop(self.actor, None)
        if observed.get("escape") or buddy.get("dead") or observed.get("enabled") is False:
            self.release_area()
        self.cargo_origin = self.survey_home = None
        state = observed.get("world") or {}
        day = state.get("day")
        self.bearing = (DIRECTIONS.get(OPENING_BEARINGS.get(self.actor))
                        if number(day) and 1 <= day <= 3 and state.get("phase") == "day" else None)
        perception = observed.get("perception") or {}
        if not perception:
            return
        size = perception.get("cell_size")
        if size != CELL:
            return
        self.frontier_choice = None
        self.fanout = bool(self.actor and not observed.get("is_self") and state.get("season")=="autumn"
                           and number(day) and 1<=day<=10 and state.get("phase")=="day")
        self.quiet_scan = _quiet_scan(observed)
        left = state.get("seconds_until_next_phase")
        self.grass_range = min(180, max(0, (left-25)*2)) if number(left) else 0
        self.graph.observe(observed)
        ids = perception.get("tile_ids")
        self.tiles = {n: k for k,n in ids.items() if type(n) is int} if isinstance(ids,dict) else {}
        # A loaded actor can look for the next patch on the way home.
        # This is a scoring preference only. Explicit headings, known resources,
        # hard safety checks and movement to a specific destination stay intact.
        bag=(observed.get("buddy") or {}).get("inventory") or {}
        # An axe or pick is a tool for the opening expedition. Do not steer
        # the miner back before finding any construction inputs.
        thresholds=(("goldnugget",1),("rocks",3),("log",2),("pickaxe",1),("axe",1))
        if (state.get("season")=="autumn" and number(day) and 1<=day<=3
                and state.get("phase") in ("day","dusk")):
            thresholds=(("goldnugget",1),("rocks",4),("log",4))
        loaded=(isinstance(bag,dict) and not observed.get("is_self") and observed.get("buddy_id")
                and any(number(bag.get(p)) and bag[p]>=n for p,n in thresholds))
        scout=(self.fanout and self.actor in ("buddy1","buddy3") and day<=5 and isinstance(bag,dict)
               and not bag.get("goldnugget") and self.quiet_scan)
        if loaded or scout:
            home=(observed.get("places") or {}).get("home") or {}
            if not (number(home.get("x")) and number(home.get("z"))):
                home=next((p for p in self.graph.pois.values()
                           if p.get("prefab") in ("multiplayer_portal","multiplayer_portal_moonrock")),{})
            if number(home.get("x")) and number(home.get("z")):
                if loaded:self.cargo_origin=(home["x"],home["z"])
                if scout:self.survey_home=(home["x"],home["z"])
        if not self._preview and self.graph.area_reservations.world_id != self.graph.world_id:
            self.graph.area_reservations.reset(self.graph.world_id)
            self.graph._empty_routes.clear()
        if self.graph._empty_search_world != self.graph.world_id:
            self.graph._empty_search_areas.clear()
            self.graph._scan_passes.clear()
            self.graph._frontier_claims.clear()
            self.graph._grass_routes.clear()
            self.graph._search_trails.clear()
            self.graph._landing_scans.clear()
            self.graph._scout_legs.clear()
            self.graph._food_paths.clear()
            self.graph._food_claims.clear()
            self.graph._empty_search_world = self.graph.world_id
        stamp = self.graph.clock()
        point = (observed.get("buddy") or {}).get("position") or {}
        if not all(number(point.get(k)) for k in ("x", "z")):
            return
        position = (point["x"], point["z"])
        self.position = position
        now = self.clock()
        self._observe_clockworks(observed, now)
        # Separate from the eight transient combat detours: a lake district
        # may have more than eight sites and both players can discover it.
        self.ponds = () if state.get("season") == "winter" else pond_clusters(self.graph.pois.values())
        self.pond_cells.clear()
        for x,z in self.ponds:
            gx,gz = cell_at(x,z)
            for i,j in VISION:
                if (CELL*(gx+i)-x)**2 + (CELL*(gz+j)-z)**2 < POND_BUFFER**2:
                    self.pond_cells.add((gx+i,gz+j))
        # A receipt may precede its updated inventory. Use the next observed
        # gain too, including gains from a teammate or a loose pickup.
        def expired(dry):
            return (dry["actor"] != self.actor or now >= dry["until"]
                    or self._stocks.get(dry["product"], 0) > dry["stock"])
        if self._dry_route and (expired(self._dry_route)
                                or math.dist(position, self._dry_route["origin"]) > EMPTY_SUPPLY_RADIUS):
            self._dry_route = None
        if self._dry_pause and (expired(self._dry_pause)
                                or math.dist(position, self._dry_pause["origin"]) > EMPTY_SUPPLY_RADIUS):
            self._dry_pause = None
        if self._dry_patches:
            self._dry_patches = deque((p for p in self._dry_patches if not expired(p)), maxlen=16)
        for key, (until, start, stock, _) in list(self.stalls.items()):
            if now >= until or math.dist(start, position) >= CELL or self._stocks.get(key, 0) > stock:
                del self.stalls[key]
        leg = self.inflight
        if leg and "_unknown" in leg and perception.get("cells") and math.dist(
                position, (leg["x"], leg["z"])) <= ARRIVAL_RADIUS:
            leg["_gain"] = sum(self.cells.get(c, {}).get("land", False) for c in leg["_unknown"])
        if world and world == self.graph.world_id:
            self._check_empty_areas(observed)
        seen = set()
        for row in observed.get("nearby", []):
            if not all(number(row.get(k)) for k in ("guid", "x", "z")):
                continue
            identity = row["guid"]
            seen.add(identity)
            nid = self.graph.node_at(row["x"], row["z"])
            self.sources[identity] = {
                "guid": identity,
                "prefab": row.get("prefab"),
                "product": row["product"],
                "x": row["x"],
                "z": row["z"],
                "node_id": nid,
                "seen_at": stamp,
                "available": row.get("can_take") is not False,
            }
            self.sources.move_to_end(identity)
        work_targets = observed.get("work_targets")
        for row in work_targets or []:
            if not all(number(row.get(k)) for k in ("guid", "x", "z")):
                continue
            nid = self.graph.node_at(row["x"], row["z"])
            for product in row.get("products", []):
                identity = (row["guid"], product)
                seen.add(identity)
                self.sources[identity] = {
                    "guid": row["guid"],
                    "prefab": row.get("prefab"),
                    "product": product,
                    "work": row["work"],
                    "remaining": row.get("remaining"),
                    "stage": row.get("stage"),
                    "x": row["x"],
                    "z": row["z"],
                    "node_id": nid,
                    "seen_at": stamp,
                    "available": row.get("remaining")!=0,
                }
                self.sources.move_to_end(identity)
        radius = perception.get("resource_radius", 15)
        work_complete = observed.get("work_targets_complete")
        if work_complete is None:
            work_complete = work_targets is not None and len(work_targets) < 24
        work_cutoff = 0.0
        if work_targets and not work_complete:
            dists = [r["distance"] for r in work_targets if number(r.get("distance"))]
            if not dists:
                dists = [math.hypot(r["x"] - position[0], r["z"] - position[1])
                         for r in work_targets if number(r.get("x")) and number(r.get("z"))]
            work_cutoff = max(dists, default=0.0)
        for identity, source in self.sources.items():
            if identity in seen:
                continue
            dist = math.hypot(source["x"] - position[0], source["z"] - position[1])
            if source.get("work"):
                if (work_complete and dist <= radius) or (not work_complete and work_cutoff > 0.5 and dist < work_cutoff - 0.5):
                    source["available"] = False
            else:
                if observed.get("resources_complete") is True and dist <= radius:
                    source["available"] = False
        if len(self.sources)>MAX_SOURCES:
            # Protect scarce gold targets from churn in dense grass/forest
            # scans without growing the shared index or pinning exhausted ore.
            for key,source in list(self.sources.items()):
                if source["product"]=="goldnugget" and _fresh_source(source,stamp):continue
                del self.sources[key]
                if len(self.sources)<=MAX_SOURCES:break
            while len(self.sources)>MAX_SOURCES:self.sources.popitem(last=False)
        leases = self.graph.area_reservations
        active_leases = () if self._preview else leases.active()
        for lease in active_leases:
            if lease.guid is None or lease.product == "pond":
                continue
            source = self.sources.get((lease.guid, lease.product)) or self.sources.get(lease.guid)
            if (not source or not _fresh_source(source,stamp) or source.get("product") != lease.product
                    or not lease.covers(source["x"], source["z"])):
                leases.release(lease.actor, lease.product)
        now = self.clock()
        self.paused = {k: until for k, until in self.paused.items() if until > now}

    def _check_empty_areas(self, observed):
        areas = self.graph._empty_search_areas
        leg = self.inflight
        landings = self.graph._landing_scans
        if not areas and not leg and not landings:
            return
        now = self.graph.clock()
        sightings = [(r.get("product"), r) for r in observed.get("nearby") or []]
        sightings.extend((p, r) for r in observed.get("work_targets") or [] for p in r.get("products") or [])
        # A partial update can still invalidate a previous complete scan.
        for p, r in sightings if landings else ():
            if p not in OPENING_PROBES or not number(r.get("x")) or not number(r.get("z")):
                continue
            gx, gz = cell_at(r["x"], r["z"])
            for dx, dz in ((0, 0), *NEIGHBORS):
                scan = landings.get((gx+dx, gz+dz))
                if scan:
                    scan[1].discard(p)
        for key, (x, z, radius, until) in list(areas.items()):
            if until <= now or any(p == key[0] and number(r.get("x")) and number(r.get("z"))
                                   and math.hypot(r["x"]-x, r["z"]-z) <= radius for p, r in sightings):
                del areas[key]
                self.graph._scan_passes.pop(key, None)

        # on_result refreshes the observation before calling result(). Never
        # infer arrival from a completed command or the previous leg's origin.
        if (not leg or not leg.get("products") or leg.get("strategy") in {"known_source", "waypoint"}
                or observed.get("resources_complete") is not True or observed.get("nearby") is None
                or not all(number(leg.get(k)) for k in ("x", "z"))):
            return
        x, z = self.position
        radius = observed["perception"].get("resource_radius")
        if not number(radius) or radius <= 0 or math.hypot(x-leg["x"], z-leg["z"]) > ARRIVAL_RADIUS:
            return
        products = set(leg["products"])
        # Remember complete scans across task changes without declaring the
        # entire area empty for products this task did not request.
        if self.fanout:
            products.update(OPENING_PROBES)
        products.difference_update(p for p, _ in sightings)
        if observed.get("work_targets_complete") is not True or observed.get("work_targets") is None:
            # A truncated rock/tree list cannot rule out a mine or tree.
            products.difference_update({"goldnugget", "rocks", "flint", "nitre", "ice", "log",
                                        "twigs", "charcoal", "pinecone", "acorn", "twiggy_nut"})
            products = {p for p in products if not p.startswith("dug_")}
        if self.fanout:
            leg["_landing"] = products.intersection(OPENING_PROBES)
        leg["_empty"] = (products.intersection(leg["products"]), x, z, min(20, radius))

    def _landing_costs(self, first_legs, products):
        """Prefer another landing on a comparable route, including after a replan."""
        scans = self.graph._landing_scans
        if not (scans and products and self.fanout and self.quiet_scan and self.world_id == self.graph.world_id):
            return {}
        now = self.graph.clock()
        wanted = set(products)
        costs = {}
        for key, point in first_legs.items():
            scan = scans.get(cell_at(point["x"], point["z"]))
            if scan and wanted <= scan[1] and 0 <= now-scan[0] < EMPTY_AREA_TTL:
                costs[key] = 24. - 12.*(now-scan[0])/EMPTY_AREA_TTL
        return costs

    @staticmethod
    def _rank_seeds(queue, costs):
        # Dijkstra only retains one first leg per cell. On equally short
        # paths, break ties before a repeated leg can hide the alternative.
        seeds = [(d, costs.get(first, 0.), length, first, cell) for d,length,first,cell in queue]
        heapq.heapify(seeds)
        return seeds

    def _search_seeds(self, queue, landing_costs, first_legs):
        # Keep real distance for search limits even when ranking a risky route.
        seeds = [(d+self._pond_cost(first_legs[first]), d, penalty, neg, first, cell)
                 for d,penalty,neg,first,cell in self._rank_seeds(queue, landing_costs)]
        heapq.heapify(seeds)
        return seeds

    def _dry_legs(self, first_legs, products):
        # A visible resource always wins before this frontier tie-breaker.
        # If all exits were scanned, prefer the edge of an old sparse scan to
        # crossing the center of multiple recent misses. No exit is forbidden.
        areas = self.graph._empty_search_areas
        if not products or not areas or self.world_id != self.graph.world_id:
            return {}
        now = self.graph.clock()
        wanted = set(products)
        scans = [(p,x,z,r,min(1.,(until-now)/EMPTY_AREA_TTL))
                 for (p,_),(x,z,r,until) in areas.items()
                 if p in wanted and r>0 and until>now]
        result = {}
        for i, point in first_legs.items():
            weights = {}
            for p,x,z,r,recent in scans:
                dx,dz=point["x"]-x,point["z"]-z
                if abs(dx)>r or abs(dz)>r:continue
                depth=1.-math.hypot(dx,dz)/r
                if depth>=0:
                    weights[p]=weights.get(p,0.)+recent*(.25+.75*depth)
            if wanted<=weights.keys():
                result[i]=min(14.,7.*min(weights.values()))
        return result

    def _repeat_cost(self, point, products, now):
        """Prefer a different first step after repeated empty scans by any teammate."""
        if not products or self.world_id != self.graph.world_id:
            return 0.
        visits = self.graph._scan_passes
        if not visits:
            return 0.
        gx, gz = cell_at(point["x"], point["z"])
        # Bounded lookup on offered land only. A newly seen source invalidates
        # its own evidence, and unrelated products do not inherit the penalty.
        pressure = 0.
        for p in products:
            weight = 0.
            for dx, dz in ((0, 0), *NEIGHBORS):
                times = visits.get((p, (gx+dx, gz+dz)))
                if times:
                    weight += sum(max(0., 1.-(now-t)/EMPTY_AREA_TTL) for t in times)
            pressure = max(pressure, weight)
        return min(42., 16.*max(0., pressure-1.))

    def _matching_memory(self, product, observed, *, source_prefabs=None):
        tools = {work for item in observed.get("equipment", []) if item.get("usable")
                 for work in item.get("tools", [])}
        prefab_filter = set(source_prefabs) if source_prefabs else None
        now = self.graph.clock()
        matches = []
        self._area_choices.pop(product, None)
        avoided = [p["origin"] for p in self._dry_patches if p["product"] == product] if self.watch_supply else ()
        claimed = set(observed.get("_team_claimed_guids") or ())
        if product in FOOD_PROBES and self.actor and self.world_id==self.graph.world_id:
            tick=self.graph.clock()
            claimed.update(guid for owner,(guid,until) in self.graph._food_claims.items()
                           if owner!=self.actor and tick<until)
        for row in self.sources.values():
            if row.get("guid") in claimed or cell_at(row["x"],row["z"]) in self.detour_cells:
                continue
            if (row["product"] != product or not _fresh_source(row,now)
                    or self.cells.get(cell_at(row["x"],row["z"]),{}).get("land") is False):
                continue
            if any(math.dist((row["x"], row["z"]), loc) <= 2*CELL for loc in avoided):
                continue
            if row.get("work") and row["work"] not in tools:
                continue
            if prefab_filter is not None and row.get("prefab") not in prefab_filter:
                continue
            matches.append(row)
        # An elapsed timer permits a scouting leg only. There is no pickup GUID
        # until the local server actually offers the mature plant.
        if not matches and self.world_id and self.world_id == self.graph.world_id:
            for r in self.graph.regrowth.candidates(product, self.position):
                point = r["x"], r["z"]
                if (cell_at(*point) in self.detour_cells or prefab_filter is not None and r["prefab"] not in prefab_filter
                        or not self.cells.get(cell_at(*point), {}).get("land")
                        or any(math.dist(point, loc) <= 2*CELL for loc in avoided)):
                    continue
                matches.append(dict(r, node_id=self.graph.node_at(*point), recheck=True))
        self._candidate_supply = matches
        if not self.actor or not self.world_id or self.world_id != self.graph.world_id:
            return matches
        # Count each observed, usable mark as one potential pickup. A scarce
        # patch is covered by one courier. A rich patch can support more than
        # one worker, but never send two of them to the same rock.
        peers = [r for r in self.graph.area_reservations.active() if r.actor != self.actor]
        if not peers:
            return matches
        occupied = {r.guid for r in peers if r.guid is not None}
        relevant = [r for r in peers if r.product == product]
        full = [r for r in relevant if sum(r.covers(m["x"], m["z"]) for m in matches)
                <= sum(p.quantity for p in relevant if r.covers(p.x, p.z))]
        return [m for m in matches if m.get("guid") not in occupied
                and not any(r.covers(m["x"], m["z"]) for r in full)]

    def _known_destination(self, source, point, needed):
        self.strategy = "known_source"
        product, guid = source["product"], source.get("guid")
        if not guid:
            return
        if product in FOOD_PROBES:
            self.food_choice = (guid, product, point["id"])
        if not self.actor or not self.world_id or self.world_id != self.graph.world_id:
            return
        x, z = source["x"], source["z"]
        # Nearby nodes are estimates, not promises of inventory. Limit a
        # worker's first pass through a dense field to leave a second lane.
        capacity = sum(m["product"] == product and math.hypot(m["x"] - x, m["z"] - z) <= 12
                       for m in self._candidate_supply)
        spare = self.graph.area_reservations.available(self.actor, product, x, z, capacity=capacity)
        if spare < 1:
            return
        quantity = min(max(1, needed), spare, capacity if capacity < 4 else (capacity + 1) // 2)
        self._area_choices[product] = (point["id"], guid, x, z, quantity, capacity)

    def release_area(self):
        # Board previews share the world graph. Only the search that started
        # the actual leg can cancel it; an old instance cannot cancel a renewal.
        if self._preview:
            return
        lease = self._area_lease
        self._area_lease = None
        leases = self.graph.area_reservations
        if lease and any(r is lease for r in leases.active()):
            leases.release(lease.actor, lease.product)

    def _commit_area(self, args, target):
        if self._preview:
            return
        # The executor may evaluate more than one candidate before accepting
        # the first task. Match by material AND leg, not the most recent call.
        if target and target.get("type") == "inventory":
            product = target.get("prefab")
        elif self.strategy == "known_source":
            product = next((p for p, choice in self._area_choices.items()
                            if choice[0] == args.get("point_id")
                            and (not args.get("products") or p in args["products"])), None)
        else:
            product = None
        choice = self._area_choices.get(product)
        self._area_choices.clear()
        self.release_area()
        if not choice or choice[0] != args.get("point_id"):
            return
        self.strategy = "known_source"
        self.frontier_choice = None
        point_id, guid, x, z, quantity, capacity = choice
        self.food_choice = (guid, product, point_id) if product in FOOD_PROBES else None
        leases = self.graph.area_reservations
        # A second dispatch may have committed while this request was awaiting
        # the server. Never steal its GUID, re-evaluate on the very next leg.
        if leases.reserve(self.actor, product, x, z, quantity=quantity, capacity=capacity,
                          ttl=TEAM_LEG_TTL, guid=guid):
            self._area_lease = next(r for r in leases.active() if r.actor == self.actor and r.product == product)

    def retry_deferred(self, product):
        if (self.watch_supply and self._dry_pause and self._dry_pause["product"] == product
                and self.clock() < self._dry_pause["until"]):
            return True
        entry = self.stalls.get(product)
        return bool(entry and entry[3] >= 2 and entry[0] > self.clock())

    def remember_pursuit(self, landing):
        if not self.autonomous_travel or not all(number(landing.get(k)) for k in ("x", "z")):
            return
        center = (landing["x"], landing["z"])
        self.pursuits[center] = self.clock() + 90
        self.pursuits.move_to_end(center)
        if len(self.pursuits) > 8:
            self.pursuits.popitem(last=False)

    def note_contested_goal(self, target):
        """Remember incidents by destination, independent of task IDs and intermediate legs."""
        if self.autonomous_travel and all(number(target.get(k)) for k in ("x","z")):
            self.contested_goals.append((self.clock(), (target["x"],target["z"])))

    def goal_pressure(self, target):
        if not self.autonomous_travel or not all(number(target.get(k)) for k in ("x","z")):
            return 0
        now = self.clock()
        return sum(1 for when, pos in self.contested_goals
                   if 0 <= now-when <= 45 and math.dist(pos,(target["x"],target["z"])) <= 12)

    def pursuit_zones(self):
        if self.autonomous_travel and self.pursuits:
            now = self.clock()
            for center, until in self.pursuits.items():
                if until > now:
                    yield until, center, CELL

    def _observe_clockworks(self, observed, now):
        # A pursuit closes a local corridor for this actor only, not the shared map.
        # Ranged and melee sightings have different lifetimes.
        if any(end <= now for end, _, _ in self.detours):
            self.detours = deque((d for d in self.detours if d[0] > now), maxlen=self.detours.maxlen)
        escape = observed.get("escape") or {}
        kind = escape.get("threat_prefab") if isinstance(escape, dict) else None
        if not self._preview:
            hazards = (observed.get("perception") or {}).get("hazards") or ()
            centers = []
            for h in hazards:
                if not (number(h.get("x")) and number(h.get("z"))):continue
                center=(h["x"],h["z"])
                ranged=h.get("prefab") in BISHOPS
                if ranged or (kind in CLOCKWORKS and h.get("prefab") in CLOCKWORKS
                              and math.dist(self.position,center)<=16):
                    centers.append((center,ranged))
            if not centers and self.inflight and (kind in CLOCKWORKS or kind in BISHOPS):
                centers.append((self.position,kind in BISHOPS))
            for center,ranged in centers:
                radius=BISHOP_BUFFER if ranged else CLOCKWORK_BUFFER
                previous=next((d for d in self.detours if d[2]==radius and math.dist(center,d[1])<CELL*2),None)
                if previous:
                    if not ranged:continue
                    self.detours.remove(previous)
                self.detours.append((now+(BISHOP_MEMORY if ranged else CLOCKWORK_MEMORY),center,radius))
        self.detour_cells.clear()
        for _,(x,z),radius in (*self.detours, *self.pursuit_zones()):
            gx,gz=cell_at(x,z)
            for i,j in (BISHOP_CELLS if radius==BISHOP_BUFFER else VISION):
                if (CELL*(gx+i)-x)**2+(CELL*(gz+j)-z)**2 < radius**2:
                    self.detour_cells.add((gx+i,gz+j))

    def _pond_cost(self, point):
        # A risk premium, never an impassable tile. Outbound legs stay cheap.
        if point.get("pond_risk") or (self.position and crosses_ponds(
                self.position, (point["x"], point["z"]), self.ponds)):
            return 40
        return 0

    def _crosses_detour(self, point, *, pursuit_only=False):
        if not self.position or not (self.detours or self.pursuits):
            return False
        zones = tuple(self.pursuit_zones())
        if not pursuit_only and self.detours:
            zones += tuple(self.detours)
        ax,az=self.position
        dx,dz=point["x"]-ax,point["z"]-az
        for _,(x,z),radius in zones:
            rx,rz=ax-x,az-z
            dot=rx*dx+rz*dz
            # Allow an actor still inside the buffer to move out, including sideways.
            if dot>=0:continue
            t=min(1., -dot/(dx*dx+dz*dz))
            if (rx+t*dx)**2+(rz+t*dz)**2<radius**2:return True
        return False

    def point_paused(self, point):
        # The server normally uses cell IDs. A refreshed offer with another
        # ID at the same coordinates must not bypass the failed leg cooldown.
        if not self.paused:
            return False
        now = self.clock()
        gx, gz = cell_at(point["x"], point["z"])
        return (self.paused.get(point["id"], -math.inf) > now or
                self.paused.get(f"{gx}:{gz}", -math.inf) > now)

    def _offered_first_legs(self, points, max_distance, *, relax_recent=False):
        origin = cell_at(*self.position)
        now = self.clock()
        first_legs, queue = {}, []
        for point in points:
            identity = point.get("id")
            if (not isinstance(identity, str)
                    or (not relax_recent and self.recent_legs.get((origin, identity), -math.inf) > now)
                    or not all(number(point.get(k)) for k in ("x", "z")) or self.point_paused(point)
                    or self._crosses_detour(point)):
                continue
            distance = math.hypot(point["x"] - self.position[0], point["z"] - self.position[1])
            cell = cell_at(point["x"], point["z"])
            if not 3 <= distance <= min(20, max_distance) or not self.cells.get(cell, {}).get("land"):
                continue
            if self._crosses_water(point["x"],point["z"]):
                continue
            first_legs[identity] = point
            heapq.heappush(queue, (distance, -distance, identity, cell))
        if not first_legs and not relax_recent:
            return self._offered_first_legs(points, max_distance, relax_recent=True)
        return origin, first_legs, queue

    def _road_credit(self, cell):
        info = self.cells.get(cell, {})
        if not info.get("road"):
            return 0.
        return 1.0 if info.get("road_kind") == "cobblestone" else .6

    def _first_leg_credit(self, origin, cell):
        # A straight offer crosses the same road tiles as several grid hops.
        # Keep endpoint-only scoring for turns, uncertain terrain and detours.
        dx, dz = cell[0] - origin[0], cell[1] - origin[1]
        steps = abs(dx) + abs(dz)
        credit = self._road_credit(cell)
        if (dx and dz) or steps < 2:
            return credit
        for i in range(1, steps):
            via = (origin[0] + i * (dx // steps), origin[1] + i * (dz // steps))
            if via in self.detour_cells or not self.cells.get(via, {}).get("land"):
                return self._road_credit(cell)
            credit += self._road_credit(via)
        return credit

    def _step_toward_point(self, points, target_x, target_z, max_distance, *, exact=False, straight_roads=False):
        """Route along observed grid (<=320u) toward (target_x, target_z), else pick closest safe offered leg."""
        target_cell = cell_at(target_x, target_z)
        origin, first_legs, queue = self._offered_first_legs(points, max_distance)
        if not first_legs:
            return None
        # Give a small travel discount only to known roads. Keep the
        # actual lengths for the route limit; never create an unoffered leg.
        # Round scoring only: repeated trail discounts (0.6) must tie a single
        # long offer so the existing negative first distance breaks the tie.
        queue = [(round(dist + self._pond_cost(first_legs[first]) - (self._first_leg_credit(origin, cell) if straight_roads
                                else self._road_credit(cell)), 8), dist, neg, first, cell)
                 for dist, neg, first, cell in queue]
        heapq.heapify(queue)
        visited = {origin}
        # An unreachable portal on the opposite shore must not lure us into
        # the same dead end on consecutive passes.
        best_cell_dist = math.dist(self.position,(target_x,target_z)) - 1
        best_first = None
        while queue:
            cost, distance, first_distance, first, cell = heapq.heappop(queue)
            if cell in visited:
                continue
            visited.add(cell)
            if cell == target_cell:
                return first_legs[first]
            d_to_target = math.hypot(cell[0] * CELL - target_x, cell[1] * CELL - target_z)
            if d_to_target < best_cell_dist:
                best_cell_dist = d_to_target
                best_first = first
            if distance + CELL <= KNOWN_ROUTE_LIMIT:
                gx, gz = cell
                for dx, dz in NEIGHBORS:
                    ncell = (gx + dx, gz + dz)
                    if ncell not in visited and ncell not in self.detour_cells and self.cells.get(ncell, {}).get("land"):
                        heapq.heappush(queue, (round(cost + CELL - self._road_credit(ncell) + (12 if ncell in self.pond_cells else 0), 8),
                                               distance + CELL, first_distance, first, ncell))
        return None if exact else first_legs.get(best_first)

    def _crosses_water(self,x,z):
        ax,az=self.position
        origin=cell_at(ax,az)
        steps=max(1,math.ceil(math.hypot(ax-x,az-z)))
        return any(c!=origin and self.cells.get(c,{}).get("land") is False
                   for i in range(1,steps)
                   for c in (cell_at(ax+(x-ax)*i/steps,az+(z-az)*i/steps),))

    def shore_check(self, x, z):
        """Classify a target against the current observation's shared land grid."""
        if (not self.position or self.world_id != self.graph.world_id
                or not number(x) or not number(z)):
            return None
        if self.cells.get(cell_at(x,z),{}).get("land") is False:
            return "blocked_destination"
        if math.dist(self.position,(x,z))<=20 and self._crosses_water(x,z):
            return "shore_detour"

    def leave_pond_edge(self, observed):
        """Only try short, surveyed steps away from a pond after stationary timeouts."""
        grid = observed.get("perception") or {}
        if (not self.position or observed.get("escape") or grid.get("hazards")
                or grid.get("cell_size") != CELL or (observed.get("world") or {}).get("phase") == "night"):
            return None
        _, legs, _ = self._offered_first_legs(grid.get("points") or (), 10)
        step = self._pond_exit(grid, legs.values(), 6)
        if step:
            return dict(x=step["x"],z=step["z"])

    def _pond_exit(self, grid, legs, radius):
        def xy(p):
            return p["x"],p["z"]
        shores=[p for p in grid.get("pois") or () if p.get("prefab")=="pond"
                and number(p.get("x")) and number(p.get("z")) and math.dist(xy(p),self.position)<=radius]
        if not shores:return None
        def clearance(p):
            return min(math.dist(xy(p),xy(s)) for s in shores)
        step=max(legs,key=clearance,default=None)
        if step and clearance(step)>=8:
            return step

    def pursuit_detour(self, x, z, observed):
        """A short offered leg outside the interrupted approach, not a new destination."""
        grid = observed.get("perception") or {}
        buddy = observed.get("buddy") or {}
        if (not self.position or grid.get("cell_size") != CELL or observed.get("escape")
                or observed.get("guarding") or grid.get("hazards")
                or ((observed.get("world") or {}).get("phase") == "night" and not buddy.get("in_light"))
                or any(e.get("hostile") or e.get("targeting_buddy") for e in observed.get("enemies") or ())):
            return None
        ax, az = self.position
        distance = math.hypot(x-ax, z-az)
        origin, offers, _ = self._offered_first_legs(grid.get("points") or (), 10)
        choices = []
        for p in offers.values():
            dx, dz = p["x"]-ax, p["z"]-az
            # At least 45 degrees off course, without retreating deep into the unknown.
            if (abs(dx*(z-az) - dz*(x-ax)) < .707*distance*math.hypot(dx,dz)
                    or math.hypot(x-p["x"], z-p["z"]) > distance+4
                    or self.recent_legs.get((origin, p["id"]), -math.inf) > self.clock()
                    or self._pond_cost(p)):
                continue
            choices.append(p)
        if choices:
            self.strategy = "waypoint"
            return (self._pond_exit(grid, choices, 10)
                    or min(choices, key=lambda p: math.hypot(x-p["x"], z-p["z"])))

    def building_detour(self, x, z, observed, trail):
        """Allow two short legs without progress, never back onto the recent path."""
        grid = observed.get("perception") or {}
        if (not self.position or observed.get("escape") or grid.get("hazards")
                or grid.get("cell_size") != CELL):
            return None
        distance = math.dist(self.position, (x, z))
        if len(trail) >= 2 and all(math.dist(p, (x, z)) < distance + 2 for p in trail[-2:]):
            return None
        origin, offered, _ = self._offered_first_legs(grid.get("points") or (), 20)
        visited = {cell_at(*p) for p in trail}
        now = self.clock()
        choices = []
        for point in offered.values():
            gx, gz = cell_at(point["x"], point["z"])
            # The general router relaxes recent edges if nothing else is offered.
            if (gx, gz) in visited or any(self.recent_legs.get((origin, key), -math.inf) > now
                                           for key in (point["id"], f"{gx}:{gz}")):
                continue
            choices.append(point)
        if choices:
            self.strategy = "waypoint"
            short = [p for p in choices if math.dist(self.position, (p["x"], p["z"])) <= 10]
            return (self._pond_exit(grid, short, 7)
                    or min(short or choices, key=lambda p: math.hypot(p["x"]-x, p["z"]-z)))

    def hungry_return(self, x, z, observed):
        """Only extend the dry-land fallback for a hungry trip to a known hearth/home."""
        b = observed.get("buddy") or {}
        places = observed.get("places") or {}
        if (not number(b.get("hunger")) or not number(b.get("hunger_max"))
                or b["hunger_max"] <= 0 or not 0 <= b["hunger"] <= .25*b["hunger_max"]
                or observed.get("guarding") or b.get("dead")):
            return False
        anchors = [places.get("home") or {}]
        # Out of sight a remembered firepit is "unconfirmed". Its coordinates
        # give a bearing only, never evidence of a cooker or a safe final leg.
        anchors.extend(p for p in places.get("buildings") or () if p.get("prefab") == "firepit"
                       and p.get("status") in ("observed", "known", "unconfirmed"))
        return any(number(p.get("x")) and number(p.get("z"))
                   and math.hypot(x-p["x"], z-p["z"]) <= 6 for p in anchors)

    def building_retrace(self, x, z, observed, *, hungry=False):
        """Prefer a recent trail. On an urgent return also use nearby verified dry cells."""
        grid = observed.get("perception") or {}
        phase = (observed.get("world") or {}).get("phase")
        if (not self.position or grid.get("cell_size") != CELL or observed.get("escape")
                or grid.get("hazards") or any(not hungry or e.get("hostile") is not False
                    or e.get("targeting_buddy") for e in observed.get("enemies") or ())
                or not (phase == "day" or hungry and phase == "dusk")):
            return None
        px, pz = self.position
        origin = cell_at(px, pz)
        land = {(c["gx"], c["gz"]) for c in grid.get("cells") or ()
                if c.get("land") and number(c.get("gx")) and number(c.get("gz"))}
        now = self.clock()
        best = None
        remaining = math.hypot(x-px, z-pz) - 2
        rank = None
        for gx, gz in sorted(land):
            key = f"{gx}:{gz}"
            visited = self.recent_points.get(key, (0, 0))[1] > now
            if (not visited and not hungry) or self.recent_legs.get((origin, key), -math.inf) > now:
                continue
            tx, tz = gx*CELL, gz*CELL
            distance = math.hypot(tx-px, tz-pz)
            left = math.hypot(x-tx, z-tz)
            if not 3 <= distance <= (10 if visited else 8) or left >= remaining:
                continue
            point = dict(id=key, x=tx, z=tz)
            if self.point_paused(point) or self._crosses_detour(point) or self._pond_cost(point):
                continue
            steps = math.ceil(distance)
            samples = [cell_at(px+(tx-px)*i/steps, pz+(tz-pz)*i/steps) for i in range(steps+1)]
            path = set(samples)
            if hungry:
                for (ax, az), (bx, bz) in zip(samples, samples[1:]):
                    path.update(((ax,bz), (bx,az)))
                if any(self.paused.get(f"{i}:{j}", -math.inf)>now for i,j in path-{origin}):
                    continue
            if not path <= land or path & (self.detour_cells | self.pond_cells):
                continue
            if any(p.get("prefab") == "pond" and number(p.get("x")) and number(p.get("z"))
                   and math.hypot(p["x"]-tx, p["z"]-tz) < 4 for p in grid.get("pois") or ()):
                continue
            score = (not visited, left)
            if rank is None or score < rank:
                rank, best = score, dict(x=tx, z=tz)
        return best

    def building_stuck(self):
        entry = self.stalls.get("@visit_building")
        return bool(entry and entry[0] > self.clock() and entry[3] >= 2)

    def building_exit(self, x, z, observed):
        """Try at most two short side steps from the same blocked origin."""
        grid = observed.get("perception") or {}
        if (not self.position or not self.building_stuck() or self.stalls["@visit_building"][3] >= 4
                or observed.get("escape") or grid.get("hazards") or grid.get("cell_size") != CELL):
            return None
        px, pz = self.position
        dx, dz = x-px, z-pz
        _, legs, _ = self._offered_first_legs(grid.get("points", []), 10)
        choices = []
        for leg in legs.values():
            vx, vz = leg["x"]-px, leg["z"]-pz
            if abs(vx*dz-vz*dx) >= abs(vx*dx+vz*dz):
                choices.append(leg)
        if choices:
            self.strategy = "waypoint"
            return min(choices, key=lambda p: math.hypot(p["x"]-px,p["z"]-pz))

    def select_waypoint(self, target_x, target_z, observed, *, max_distance=20, connected_only=False):
        """Two-level routing to any observed land coordinate (local grid <=320u, else region-graph portal)."""
        self.observe(observed)
        self.strategy = None
        perception = observed.get("perception") or {}
        if not self.position or perception.get("cell_size") != CELL:
            return None
        points = perception.get("points", [])
        target_cell = cell_at(target_x, target_z)
        if self.cells.get(target_cell,{}).get("land") is False:
            return None
        straight = not (observed.get("escape") or perception.get("hazards"))
        # Level 1: direct local grid Dijkstra if target cell is known land within 320u
        if self.cells.get(target_cell, {}).get("land"):
            leg = self._step_toward_point(points, target_x, target_z, max_distance, exact=True, straight_roads=straight)
            if leg is not None:
                self.strategy = "waypoint"
                return leg
        if connected_only:
            # A nearer point on the same shore may never reach the opposite bank.
            return None
        # Level 2: cross-region topological graph routing
        start_node = self.graph.node_at(*self.position)
        target_node = self.graph.nearest_node_to(target_x, target_z)
        if start_node and target_node:
            if start_node == target_node:
                leg = self._step_toward_point(points, target_x, target_z, max_distance, straight_roads=straight)
                if leg is not None:
                    self.strategy = "waypoint"
                    return leg
            else:
                hop = self.graph.next_portal_toward(start_node, {target_node})
                if hop is not None:
                    portal = hop[0]
                    leg = self._step_toward_point(points, portal["x"], portal["z"], max_distance, straight_roads=straight)
                    if leg is not None:
                        self.strategy = "waypoint"
                        return leg
        return None

    def approach_waypoint(self, x, z, observed):
        """Close an unmapped gap without inventing land or looping on lateral legs."""
        self.observe(observed)
        grid = observed.get("perception") or {}
        if not self.position or grid.get("cell_size") != CELL:
            return None
        distance = math.hypot(x-self.position[0],z-self.position[1])
        _, offered, _ = self._offered_first_legs(grid.get("points") or (),20)
        def remaining(p):
            return math.hypot(p["x"]-x,p["z"]-z)
        point = min(offered.values(),key=remaining,default=None)
        if point and remaining(point) <= distance-2:
            self.strategy = "waypoint"
            return point

    def supply_leg(self, observed, products, points, blocked):
        """Use the shared resource index for idle gathering, then explore fresh land."""
        self.strategy=None
        if not self.position or not self.world_id or self.graph.world_id!=self.world_id:
            return None
        candidates=[]
        products=[p for p in products if not self.retry_deferred(p)]
        if not products:return None
        for product in products:
            # Idle workers can pick up loose items but cannot start a tool job.
            candidates.extend(r for r in self._matching_memory(product,observed)
                              if not r.get("work") and r.get("guid") not in blocked
                              and math.dist(self.position,(r["x"],r["z"]))>3)
        if candidates:
            self._candidate_supply=candidates
            leg=self._known_leg(points,candidates,20,1)
            if leg:return leg
        # select_explore also checks the shared failed-scan and reservation history.
        return self.select_explore(dict(observed,perception=dict(observed["perception"],points=points)),
                                   stop_on_products=products)

    def select_known(self, product, observed, *, max_distance=20, source_prefabs=None, needed=1):
        self.observe(observed)
        self.strategy = None
        if self.retry_deferred(product):
            return None
        perception = observed.get("perception") or {}
        if not self.position or perception.get("cell_size") != CELL:
            return None
        points = perception.get("points", [])
        memory = self._matching_memory(product, observed, source_prefabs=source_prefabs)
        return self._known_leg(points,memory,max_distance,needed)

    def _known_leg(self,points,memory,max_distance,needed):
        if not memory:return None
        local = self.route_to_frontier(points, memory, set(), max_distance, mode="known_only", needed=needed)
        if local is not None:
            return local
        # A region's product history survives harvesting and even a reload.
        # Only a still-available, usable source can bypass the search budget.
        start_node = self.graph.node_at(*self.position)
        if not start_node:
            return None
        target_nodes = {r["node_id"] for r in memory if r.get("node_id") and r["node_id"] != start_node}
        if not target_nodes:
            return None
        hop = self.graph.next_portal_toward(start_node, target_nodes)
        if hop is None:
            return None
        leg = self._step_toward_point(points, hop[0]["x"], hop[0]["z"], max_distance)
        if leg is not None:
            destination = min((r for r in memory if r.get("node_id") == hop[1]),
                              key=lambda r: math.dist(self.position, (r["x"], r["z"])))
            self._known_destination(destination, leg, needed)
        return leg

    @staticmethod
    def _teammate_penalty(cx, cz, avoid_positions):
        if not avoid_positions:
            return 0.0
        nearest = min(math.hypot(cx - ax, cz - az) for ax, az in avoid_positions)
        if nearest < TEAMMATE_REPEL_RADIUS:
            return (TEAMMATE_REPEL_RADIUS - nearest) * TEAMMATE_REPEL_WEIGHT
        return 0.0

    def select(self, product, observed, *, max_distance=20, source_prefabs=None, mode="any", avoid_positions=None):
        self.observe(observed)
        self.strategy = None
        if self.retry_deferred(product):
            return None
        perception = observed.get("perception") or {}
        if not self.position or perception.get("cell_size") != CELL:
            return None
        tools = {work for item in observed.get("equipment", []) if item.get("usable")
                 for work in item.get("tools", [])}
        sources = {source for source in sources_for(product)
                   if source not in WORK_SOURCES or ("CHOP" if WORK_SOURCES[source][0] == "axe" else "MINE") in tools}
        if source_prefabs:
            filtered = sources.intersection(source_prefabs)
            if filtered:
                sources = filtered
        # Bias the first pick's loose-flint search toward rocky ground. The
        # inventory matcher still requires an actual pickup or a usable tool.
        if (product=="flint" and not source_prefabs and "MINE" not in tools
                and (observed.get("world") or {}).get("day")==1
                and (observed.get("buddy") or {}).get("prefab")=="wathgrithr"):
            sources.add("rock2")
        # Prefer woodland only as a route hint. A live tree is never counted
        # as available charcoal and ignition still requires a separate action.
        if (product == "charcoal" and not source_prefabs and "CHOP" in tools
                and observed.get("host_manager") and (observed.get("world") or {}).get("season") == "autumn"
                and "ignite_tree" in (observed.get("capabilities") or ())
                and any(e.get("prefab")=="torch" and e.get("usable") for e in observed.get("equipment") or ())):
            sources.update(("evergreen","evergreen_sparse","deciduoustree"))
        memory = ([] if mode == "frontier_only"
                  else self._matching_memory(product, observed, source_prefabs=source_prefabs))
        points = perception.get("points", [])
        leg = self.route_to_frontier(points, memory, sources, max_distance, mode=mode,
                                     avoid_positions=avoid_positions, products=(product,))
        if leg is not None or mode == "known_only":
            return leg
        # Level 2 macro fallback when local 80u frontier is exhausted (e.g. dead-end peninsula).
        start_node = self.graph.node_at(*self.position)
        if not start_node:
            return None
        prior_nodes, any_nodes = self.graph.frontier_nodes(sources=sources, exclude={start_node})
        for target_nodes, strategy in ((prior_nodes, "room_prior"), (any_nodes, "unknown_frontier")):
            if not target_nodes:
                continue
            hop = self.graph.next_portal_toward(start_node, target_nodes)
            if hop is not None:
                portal_leg = self._step_toward_point(points, hop[0]["x"], hop[0]["z"], max_distance)
                if portal_leg is not None:
                    self.strategy = strategy
                    return portal_leg
        return None

    def select_explore(self, observed, *, max_distance=20, direction=None, stop_on_products=None, stop_on_pois=None, avoid_positions=None, survey=None):
        self.observe(observed)
        self.strategy = None
        if self.retry_deferred("@explore"):
            return None
        perception = observed.get("perception") or {}
        if not self.position or perception.get("cell_size") != CELL:
            return None
        # Local opening plans can reuse a teammate's sighting before spending
        # another search leg. Never override a player heading or a hunting task.
        scout = (survey in (*SURVEY_TITLES, "breadth", "opening") and self.fanout
                and "goldnugget" in (stop_on_products or ()) and not stop_on_pois
                and self.quiet_scan and not (observed["buddy"].get("inventory") or {}).get("goldnugget"))
        if scout and (not direction or survey == "breadth"):
            known=self.select_known("goldnugget",observed,max_distance=max_distance)
            if known:return known
        sources = set()
        if stop_on_products:
            tools = {work for item in observed.get("equipment", []) if item.get("usable")
                     for work in item.get("tools", [])}
            for product in stop_on_products:
                for source in sources_for(product):
                    if source not in WORK_SOURCES or ("CHOP" if WORK_SOURCES[source][0] == "axe" else "MINE") in tools:
                        sources.add(source)
        # Habitat hint only. _matching_memory still requires a usable pickaxe.
        if scout and survey in SURVEY_TITLES and not direction:
            sources.add("rock2")
        poi_set = set(stop_on_pois) if stop_on_pois else None
        points = perception.get("points", [])
        leg = self.route_to_explore(
            points, max_distance, direction=direction, sources=sources,
            poi_prefabs=poi_set, avoid_positions=avoid_positions, products=stop_on_products, survey=survey,
        )
        if leg is not None:
            return leg
        # Level 2 macro fallback: escape fully-explored dead-end region via region graph.
        start_node = self.graph.node_at(*self.position)
        if not start_node:
            return None
        prior_nodes, any_nodes = self.graph.frontier_nodes(sources=sources, poi_prefabs=poi_set, exclude={start_node})
        for target_nodes in (prior_nodes, any_nodes):
            if not target_nodes:
                continue
            hop = self.graph.next_portal_toward(start_node, target_nodes)
            if hop is not None:
                portal_leg = self._step_toward_point(points, hop[0]["x"], hop[0]["z"], max_distance)
                if portal_leg is not None:
                    self.strategy = "explore_region_hop"
                    return portal_leg
        return None

    def _leg_costs(self, first_legs, avoid_positions, *, directed=False, products=None):
        """Spread simultaneous searches. A single narrow path stays usable."""
        now = self.graph.clock()
        allies = [(x, z) for owner, (x, z, until) in self.graph._scout_legs.items()
                  if owner != self.actor and until > now]
        # A known destination occupies a patch even though it is not a
        # scouting leg. Keep blind searches from re-entering it immediately.
        if products and not directed:
            allies.extend((r.x, r.z) for r in self.graph.area_reservations.active()
                          if r.actor != self.actor and r.product in products)
        costs = {}
        food=FOOD_PROBES.intersection(products or ())
        recent_food=[(x,z) for owner,x,z,wanted,until in self.graph._food_paths
                     if owner!=self.actor and until>now and food.intersection(wanted)] if food else []
        local_now = self.clock()
        spread = not directed and self._teammate_penalty(*self.position, avoid_positions) > 0
        for identity, p in first_legs.items():
            repeat = self.recent_points.get(identity, (0, -math.inf))[1] > local_now
            overlap = self._teammate_penalty(p["x"], p["z"], allies)
            cost = overlap * 1.6 + (18.0 if repeat else 0.0) + self._pond_cost(p)
            # A teammate may finish its leg between two peers' polls.
            # Discourage its exact trail briefly; a sole exit remains legal.
            if recent_food and any((p["x"]-x)**2+(p["z"]-z)**2<=36 for x,z in recent_food):
                cost+=30.0
            cost += self._repeat_cost(p, products, now)
            if self.fanout and not directed:
                if self.quiet_scan and products and not (spread and self.bearing):
                    # Prefer a full stride on comparable safe frontiers. No
                    # minimum step: a bend or narrow pass may need a short hop.
                    length = math.hypot(p["x"]-self.position[0], p["z"]-self.position[1])
                    cost += max(0., 12. - length)
                # Reward an immediately useful scan as well as the eventual
                # frontier. A short known corridor can still be the best route.
                gx,gz=cell_at(p["x"],p["z"])
                coverage=sum((gx+dx,gz+dz) not in self.cells for dx,dz in VISION)
                closest=min((math.hypot(p["x"]-ax,p["z"]-az) for ax,az in allies),default=20)
                cost += max(0.,14.-closest)*1.6
                cost -= (9. if coverage else 0.)+min(24.,.7*coverage)
            if self.cargo_origin and not directed and not food:
                x,z=self.cargo_origin
                before=math.hypot(self.position[0]-x,self.position[1]-z)
                if before>48:
                    after=math.hypot(p["x"]-x,p["z"]-z)
                    cost+=max(-20.,min(20.,(after-before)*1.25))
            # Opening lanes break ties only. The explicit exploration heading,
            # live sightings and a route for returning home always take priority.
            if spread and self.bearing:
                dx, dz = p["x"] - self.position[0], p["z"] - self.position[1]
                length = math.hypot(dx, dz)
                # Leave the overlapping scan circles near spawn. A short
                # leg is still legal when a coast or obstacle narrows the path.
                cost += 1.5 * max(0.0, 14.0 - length)
                cost -= 12.0 * (dx*self.bearing[0] + dz*self.bearing[1]) / max(1.0, length)
            costs[identity] = cost
        return costs

    def _stalled_trail(self, products):
        if not products or not self.quiet_scan or self.world_id != self.graph.world_id:
            return ()
        now = self.graph.clock()
        trail = [c for stamp, c in self.graph._search_trails.get(self.actor, ()) if now-stamp <= 90]
        return trail if len(trail) >= 3 and trail[-1] == cell_at(*self.position) else ()

    def _fresh_frontier(self, candidates, first_legs, trail, avoid_positions, landing_costs, coastal=None):
        # A scanned first step may be the only way out. Score the connected
        # destination, avoiding tiny map holes and the area just searched.
        best = None
        for first, cell, distance, first_len, bonus, *_ in candidates:
            gx, gz = cell
            if any((gx-x)**2+(gz-z)**2 <= 16 for x,z in trail):
                continue
            gain = sum((gx+i, gz+j) not in self.cells for i,j in VISION)
            if gain < 12:
                continue
            cost = distance + self._frontier_cost(cell, bonus, avoid_positions)
            cost += landing_costs.get(first, 0.)
            if coastal:
                cost += self._survey_cost(cell, coastal)
            p = first_legs[first]
            if cell_at(p["x"],p["z"]) in trail:
                cost += 16
            rank = (cost, -first_len, first, cell)
            if best is None or rank < best:
                best = rank
        if best:
            _, _, first, goal = best
            self.frontier_choice = (first, goal)
            self.strategy = "leave_scanned_patch"
            return first_legs[first]

    def _leave_patch(self, first_legs, products, avoid_positions):
        # A loop can involve many distinct grid points inside one 15u scan.
        # Prefer one offered step outside the cluster, without declaring a
        # resource absent, blocking narrow exits, or overriding a known target.
        if not products or len(self.probes)<self.probes.maxlen:
            return
        if self.clock()-self.probes[0][0]>90:
            return
        common=set(products)
        for _,_,_,wanted in self.probes:
            common.intersection_update(wanted)
        if not common:
            return
        x=sum(p[1] for p in self.probes)/len(self.probes)
        z=sum(p[2] for p in self.probes)/len(self.probes)
        if (math.hypot(self.position[0]-x,self.position[1]-z)>14
                or any(math.hypot(px-x,pz-z)>14 for _,px,pz,_ in self.probes)):
            return
        costs=self._leg_costs(first_legs,avoid_positions,directed=True,products=products)
        dry=self._dry_legs(first_legs,products)
        exits=[]
        for key,leg in first_legs.items():
            distance=math.hypot(leg["x"]-x,leg["z"]-z)
            if distance<16 or self.recent_points.get(key,(0,0))[1]>self.clock():
                continue
            penalty=self._teammate_penalty(leg["x"],leg["z"],avoid_positions)
            exits.append((key in dry,penalty+costs[key]+dry.get(key,0)-distance,key))
        if exits:
            self.strategy="leave_scanned_patch"
            return first_legs[min(exits)[2]]

    def _frontier_cost(self, cell, bonus, avoid_positions, *, directed=False):
        gx, gz = cell
        repel = self._teammate_penalty(gx * CELL, gz * CELL, avoid_positions)
        if self.fanout and not directed and self.world_id == self.graph.world_id:
            now = self.graph.clock()
            overlap = max((max(0., 1.-math.hypot(gx-x,gz-z)/10)
                           for who,(x,z,until) in self.graph._frontier_claims.items()
                           if who!=self.actor and until>now),default=0.)
            unseen = sum((gx+dx,gz+dz) not in self.cells for dx,dz in VISION)
            return repel + 24.*overlap - .45*unseen*(1.-overlap) - bonus
        unseen = sum((gx+dx, gz+dz) not in self.cells for dx, dz in COVERAGE_OFFSETS)
        return repel - min(14, unseen) * 1.2 - bonus

    def _overlap_heading(self, products):
        """Yield only on the trailing route after three matching empty legs."""
        routes = self.graph._empty_routes
        mine = list(routes.get(self.actor, ()))[-3:]
        if (len(mine) != 3 or self.graph.clock() - mine[0][0] > 60
                or math.dist(self.position, mine[-1][1]) > CELL):
            return
        for actor, path in routes.items():
            if actor == self.actor:
                continue
            other = list(path)
            for end in range(len(other), 2, -1):
                peer = other[end-3:end]
                if (self.graph.clock() - peer[0][0] > 60
                        or (peer[0][0], str(actor)) >= (mine[0][0], str(self.actor))
                        or any(a[1] != b[1] for a, b in zip(peer, mine))
                        or not set(products).intersection(*(r[2] for r in peer + mine))):
                    continue
                active = self.graph._scout_legs.get(actor)
                if end < len(other):
                    return other[end][1]
                if active and active[2] > self.graph.clock():
                    return active[:2]
                # Both actors are between polls. Use the last heading.
                return tuple(2 * b - a for a, b in zip(mine[-2][1], mine[-1][1]))

    def _split_candidates(self, candidates, first_legs, products):
        if (not products or not self.actor or not self.quiet_scan or not self.world_id
                or self.world_id != self.graph.world_id or len(first_legs) < 2):
            return candidates
        heading = self._overlap_heading(products)
        if not heading:
            return candidates
        x, z = self.position
        dx, dz = heading[0] - x, heading[1] - z
        norm = math.hypot(dx, dz)
        if not norm:
            return candidates
        previous = {r[1] for r in self.graph._empty_routes[self.actor]}
        forks = set()
        for key, leg in first_legs.items():
            if (leg["x"], leg["z"]) in previous:
                continue
            lx, lz = leg["x"] - x, leg["z"] - z
            cosine = (lx*dx + lz*dz) / (norm * math.hypot(lx, lz))
            # Collinear shorter steps and backtracking are not forks.
            if -.5 <= cosine <= .65:
                forks.add(key)
        split = [row for row in candidates if row[0] in forks]
        return split or candidates

    def _grass_patches(self):
        """A surveyed plain can still have grass. Recheck it, never promise a pickup."""
        now = self.graph.clock()
        taken = {node for actor,(node,_,_,until) in self.graph._grass_routes.items()
                 if actor != self.actor and until > now}
        # Only complete, recent scans count. New sightings invalidate these misses.
        misses = {}
        for (product,cell),(_,_,_,until) in self.graph._empty_search_areas.items():
            if product == "cutgrass" and until > now:
                node = self.cells.get(cell,{}).get("node_id")
                misses[node] = misses.get(node,0)+1
        targets = {}
        for name in self.graph.product_nodes("cutgrass") - taken:
            node = self.graph.nodes[name]
            if node["room_type"] not in ("Plain","BGSavanna","BeefalowPlain","BGGrass","BarePlain"):
                continue
            if not node["cells"] or misses.get(name,0) >= 2:
                continue
            center = (node["sum_x"]/len(node["cells"]), node["sum_z"]/len(node["cells"]))
            # A small inner band makes the approach stable across successive legs.
            # Stop steering once the next local scan can already see the center.
            distance = math.dist(self.position,center)
            if not 12 < distance <= min(160,self.grass_range):
                continue
            for cell in node["cells"]:
                if math.dist((cell[0]*CELL,cell[1]*CELL),center) <= 8:
                    targets[cell] = (name, 24*misses.get(name,0) + (24 if node["room_type"]=="BarePlain" else 0))
        return targets

    def _grass_forks(self, candidates, legs):
        """Prefer a different first corridor, but keep a sole bridge or beach exit."""
        now = self.graph.clock()
        x,z = self.position
        ahead = [(px-x,pz-z) for actor,(_,px,pz,until) in self.graph._grass_routes.items()
                 if actor!=self.actor and until>now and 3 <= math.hypot(px-x,pz-z) <= 24]
        if not ahead:
            return candidates
        def separate(key):
            dx,dz = legs[key]["x"]-x,legs[key]["z"]-z
            return all(dx*ax+dz*az < .8*math.hypot(dx,dz)*math.hypot(ax,az) for ax,az in ahead)
        return [item for item in candidates if separate(item[0])] or candidates

    def route_to_frontier(self, points, memory, sources, max_distance, *, mode="any", avoid_positions=None, products=None, needed=1):
        # Rank destinations along observed land. Only dispatch the first,
        # server-offered leg; later legs are revalidated from the new position.
        trail = self._stalled_trail(products) if mode != "known_only" else ()
        origin, first_legs, queue = self._offered_first_legs(points, max_distance, relax_recent=bool(trail))
        self.food_choice=None
        source_cells = {cell_at(row["x"], row["z"]) for row in memory} if mode != "frontier_only" else set()
        landing_costs = self._landing_costs(first_legs, products) if not source_cells and mode != "known_only" else {}
        queue = self._search_seeds(queue, landing_costs, first_legs)
        wide = bool(products and self.quiet_scan and mode != "known_only")
        grass = (wide and self.fanout and self.world_id and self.world_id==self.graph.world_id
                 and not source_cells and tuple(products)==("cutgrass",) and "grass" in sources)
        patches = self._grass_patches() if grass else {}
        revisits = []
        route_limit = KNOWN_ROUTE_LIMIT if source_cells or wide else LOCAL_ROUTE_LIMIT
        # A dedicated equipped miner can follow walked land to the unexplored edge
        # of a proven quarry. Historical room products never authorize a work action.
        quarry = set()
        if (wide and mode == "any" and not source_cells and not trail
                and tuple(products) == ("rocks",) and sources.intersection({"rock1", "rock2"})):
            for node_id in self.graph.product_nodes("rocks"):
                node = self.graph.nodes[node_id]
                if node["room_type"] in ("Rocky", "BGRocky", "GenericRockyNoThreat"):
                    quarry.update(node["frontier"])
            if quarry:
                route_limit = max(route_limit, 420)
        priors = room_resources()
        visited = {origin}
        candidates = []
        while queue:
            score, distance, penalty, neg_first_dist, first, cell = heapq.heappop(queue)
            if (score > LOCAL_ROUTE_LIMIT and candidates and not (source_cells or trail or quarry)
                    and (not patches or distance > self.grass_range)):
                break
            if cell in visited:
                continue
            visited.add(cell)
            gx, gz = cell
            neighbors = [(gx + dx, gz + dz) for dx, dz in NEIGHBORS]
            if cell in source_cells:
                source = next(r for r in memory if cell_at(r["x"], r["z"]) == cell)
                self._known_destination(source, first_legs[first], needed)
                return first_legs[first]
            if cell in patches and distance <= self.grass_range:
                revisits.append((first,cell,distance,-neg_first_dist,patches[cell][1]))
            if mode != "known_only" and (wide or distance <= LOCAL_ROUTE_LIMIT) and any(next_cell not in self.cells for next_cell in neighbors):
                matches_prior = _habitat_bonus(sources, self.cells[cell], self.tiles, priors)
                candidates.append((first, cell, distance, -neg_first_dist, matches_prior))
            if distance + CELL <= route_limit:
                for next_cell in neighbors:
                    if next_cell not in visited and next_cell not in self.detour_cells and self.cells.get(next_cell, {}).get("land"):
                        extra = 12 if next_cell in self.pond_cells else 0
                        heapq.heappush(queue, (score + CELL + extra, distance + CELL, penalty, neg_first_dist, first, next_cell))
        if mode == "known_only":
            return None
        if grass:
            if revisits:
                costs = self._leg_costs(first_legs,avoid_positions,products=products)
                first, goal, *_ = min(self._grass_forks(revisits, first_legs),
                    key=lambda r: (r[2]+r[4]+costs[r[0]]+landing_costs.get(r[0],0.),-r[3],r[1]))
                self.frontier_choice = (first,goal)
                self.strategy = "room_prior"
                return first_legs[first]
            candidates = self._grass_forks(candidates, first_legs)
        original_candidates = candidates
        candidates = self._split_candidates(candidates, first_legs, products)
        if trail:
            leg = self._fresh_frontier(candidates, first_legs, trail, avoid_positions, landing_costs)
            if leg:
                return leg
        exit_leg = (self._leave_patch(first_legs, products, avoid_positions)
                    if candidates is original_candidates else None)
        if exit_leg or not candidates:
            return exit_leg
        dry = self._dry_legs(first_legs, products)
        costs = self._leg_costs(first_legs, avoid_positions, products=products)

        def score(item):
            first, cell, distance, first_len, matches_prior = item
            long_bonus = min(first_len, 18.0) * LONG_LEG_BONUS_WEIGHT
            cost = distance + costs[first] + self._frontier_cost(cell, matches_prior, avoid_positions)
            cost += landing_costs.get(first, 0.)
            return (first in dry, cost - long_bonus + dry.get(first,0), -first_len)

        if quarry:
            preferred = [item for item in candidates if item[1] in quarry and item[0] not in dry
                         and item[3] > 0 and item[4] >= 31.0]
            if preferred:
                candidates = preferred
            else:
                candidates = [item for item in candidates if item[2] <= LOCAL_ROUTE_LIMIT] or candidates
        chosen_first, goal, _, _, matches_prior = min(candidates, key=score)
        self.frontier_choice = (chosen_first, goal)
        self.strategy = "room_prior" if matches_prior else "unknown_frontier"
        return first_legs[chosen_first]

    def _home_layers(self, frontiers):
        """Five connected tiles per breadth band. Ignore pockets behind water."""
        home=cell_at(*self.survey_home)
        if not self.cells.get(home,{}).get("land"):return {}
        distance={home:0}
        queue=deque([home])
        while queue:
            cell=queue.popleft()
            depth=distance[cell]
            if depth>=32:continue  # 128 units from camp, bounded even late in a run
            for dx,dz in NEIGHBORS:
                n=cell[0]+dx,cell[1]+dz
                if n not in distance and self.cells.get(n,{}).get("land"):
                    distance[n]=depth+1
                    queue.append(n)
        return {c:distance[c]//5 for _,c,*_ in frontiers if c in distance
                and sum((c[0]+i,c[1]+j) not in self.cells for i,j in VISION)>=12}

    def _survey_cost(self, cell, radius):
        # A soft perimeter: allow a detour inland at a bay, and never invent a
        # landing. All candidates already have a route over observed land.
        hx,hz=self.survey_home
        px,pz=self.position
        x,z=cell[0]*CELL,cell[1]*CELL
        dx,dz=x-px,z-pz
        step=max(1.,math.hypot(dx,dz))
        before=math.hypot(px-hx,pz-hz)
        after=math.hypot(x-hx,z-hz)
        cost=max(0.,after-radius)*2.
        normal=shore_normal(self.cells,cell)
        if normal and sum((cell[0]+i,cell[1]+j) not in self.cells for i,j in VISION)>=12:
            # Keep water on the same side, including when the coast curves
            # back toward home. A known dead end may still be exited either way.
            nx,nz=normal
            return cost-10.-14.*(nz*dx-nx*dz)/step
        if before<.7*radius:
            if before<8:return cost+10.*dx/step  # opening west lane
            return cost-14.*(after-before)/step
        tangent=((pz-hz)*dx-(px-hx)*dz)/(step*before)
        return cost-12.*tangent+.5*max(0.,before-after)

    def route_to_explore(self, points, max_distance, *, direction=None, sources=None, poi_prefabs=None, avoid_positions=None, products=None, survey=None):
        coastal=(survey in SURVEY_TITLES and self.actor=="buddy3" and self.survey_home and not direction and not poi_prefabs
                 and "goldnugget" in (products or ()))
        trail = self._stalled_trail(products) if not direction and not poi_prefabs else ()
        origin, first_legs, queue = self._offered_first_legs(points, max_distance, relax_recent=bool(trail))
        wide = products and self.quiet_scan and not direction and not poi_prefabs
        landing_costs = self._landing_costs(first_legs, products) if wide else {}
        queue = self._search_seeds(queue, landing_costs, first_legs)
        route_limit = KNOWN_ROUTE_LIMIT if wide else LOCAL_ROUTE_LIMIT
        priors = room_resources()
        visited = {origin}
        frontiers = []
        while queue:
            score, distance, penalty, neg_first_dist, first, cell = heapq.heappop(queue)
            if score > LOCAL_ROUTE_LIMIT and frontiers and not trail:
                break
            if cell in visited:
                continue
            visited.add(cell)
            gx, gz = cell
            neighbors = [(gx + dx, gz + dz) for dx, dz in NEIGHBORS]
            if any(next_cell not in self.cells for next_cell in neighbors):
                info = self.cells[cell]
                room_type = info.get("room_type")
                matches_prior = max(
                    _habitat_bonus(sources, info, self.tiles, priors),
                    ROOM_BONUS if WorldGraph.room_matches_poi(room_type, poi_prefabs) else 0.0,
                )
                on_road = bool(info.get("road"))
                frontiers.append((first, cell, distance, -neg_first_dist, matches_prior, on_road))
            if distance + CELL <= route_limit:
                for next_cell in neighbors:
                    if next_cell not in visited and next_cell not in self.detour_cells and self.cells.get(next_cell, {}).get("land"):
                        extra = 12 if next_cell in self.pond_cells else 0
                        heapq.heappush(queue, (score + CELL + extra, distance + CELL, penalty, neg_first_dist, first, next_cell))
        if trail:
            leg = self._fresh_frontier(frontiers, first_legs, trail, avoid_positions, landing_costs, survey if coastal else None)
            if leg:
                return leg
        if not direction and not poi_prefabs:
            exit_leg = self._leave_patch(first_legs, products, avoid_positions)
            if exit_leg:
                return exit_leg
        if not frontiers:
            return None
        px, pz = self.position
        breadth=(survey=="breadth" and direction=="east" and self.actor=="buddy1" and self.survey_home)
        layers=self._home_layers(frontiers) if breadth else {}
        inner=min(layers.values(),default=0)
        dir_vec = DIRECTIONS.get(direction)
        dry = self._dry_legs(first_legs, products)
        directed=dir_vec is not None and not layers
        costs=self._leg_costs(first_legs,avoid_positions,directed=directed,products=None if directed else products)

        if coastal:
            # Skirting already charted water is less useful than revealing a
            # fresh inland strip. A known corridor remains usable as an exit.
            for key,p in first_legs.items():
                gx,gz=cell_at(p["x"],p["z"])
                gain=sum((gx+i,gz+j) not in self.cells for i,j in VISION)
                costs[key]+=10. if not gain else -.65*gain

        def score(item):
            first, cell, distance, first_len, matches_prior, on_road = item
            cost = distance + costs[first] + self._frontier_cost(cell, matches_prior, avoid_positions, directed=directed)
            cost += landing_costs.get(first, 0.)
            cost -= min(first_len, 18.0) * LONG_LEG_BONUS_WEIGHT
            if coastal:
                cost+=self._survey_cost(cell,survey)
            if dir_vec is not None:
                vx, vz = cell[0] * CELL - px, cell[1] * CELL - pz
                alignment = (vx * dir_vec[0] + vz * dir_vec[1]) / (math.hypot(vx, vz) or 1.0)
                if layers:
                    # East breaks ties. Skip small holes and allow a better food
                    # patch, claimed frontier or danger to outweigh layer order.
                    cost+=min(36.,14.*(layers.get(cell,inner+3)-inner))-6.*alignment
                else:
                    cost -= 18.0 * alignment
            elif on_road:
                cost -= ROAD_EXPLORE_BONUS + self._road_credit(cell)
                if poi_prefabs and set(poi_prefabs) & {"pigking", "pighouse"}:
                    # A road through a suitable biome is a lead, not proof of a village.
                    cost -= 3 * self._road_credit(cell)
            return (first in dry, cost + (0 if dir_vec is not None else dry.get(first,0)), distance)

        chosen_first, goal, _, _, matches_prior, on_road = min(frontiers, key=score)
        self.frontier_choice = (chosen_first, goal)
        if coastal:
            self.strategy = "explore_coast" if shore_normal(self.cells,goal) else "explore_ring"
        elif layers:
            self.strategy = "explore_breadth"
        elif matches_prior:
            self.strategy = "explore_prior"
        elif dir_vec is not None:
            self.strategy = "explore_direction"
        elif on_road:
            self.strategy = "explore_road"
        else:
            self.strategy = "explore_frontier"
        return first_legs[chosen_first]

    def inventory_stops(self, products):
        """Ignore only repeated local sightings for one inventory leg.

        Lua can report resource_found before moving, even when the board
        cannot collect the source. Keep the task and all new stops intact.
        """
        if self.position:
            # Never short-circuit a detour on the very same off-bank sighting.
            across={r["product"] for r in self.sources.values() if r["product"] in products
                    and r["available"] and math.dist(self.position,(r["x"],r["z"]))<=20
                    and self.shore_check(r["x"],r["z"])}
            if across:products=[p for p in products if p not in across]
        if self.watch_supply and self.position and self._dry_patches:
            muted = {p["product"] for p in self._dry_patches if math.dist(self.position, p["origin"]) <= 2*CELL}
            products = [p for p in products if p not in muted]
        if len(self.sightings) < 2 or self.position is None:
            return products
        now = self.clock()
        if any(now - stamp > 12 or math.dist(pos, self.position) > CELL
               for stamp, pos, _ in self.sightings):
            return products
        repeated = self.sightings[0][2] & self.sightings[1][2]
        return [item for item in products if item not in repeated]

    def start_leg(self, task_id, args, *, target=None):
        origin = cell_at(*self.position) if self.position else None
        self.last_leg_result = None
        # Called only after the game has accepted the action, never on a dry run.
        if self.actor is not None and self.world_id and self.world_id == self.graph.world_id:
            self._commit_area(args, target)
            legs = self.graph._scout_legs
            now = self.graph.clock()
            claims=self.graph._frontier_claims
            for who,(_,_,_,until) in list(self.graph._grass_routes.items()):
                if who==self.actor or until<=now:
                    del self.graph._grass_routes[who]
            for who,(_,_,until) in list(claims.items()):
                if who==self.actor or until<=now:
                    del claims[who]
            if self.fanout and self.frontier_choice and self.frontier_choice[0]==args.get("point_id"):
                claims[self.actor]=(*self.frontier_choice[1],now+TEAM_LEG_TTL)
                if "cutgrass" in (args.get("products") or ()) and number(args.get("x")) and number(args.get("z")):
                    node = self.cells.get(self.frontier_choice[1],{}).get("node_id")
                    self.graph._grass_routes[self.actor] = (node,args["x"],args["z"],now+TEAM_LEG_TTL)
            self.frontier_choice=None
            food=FOOD_PROBES.intersection(args.get("products") or ())
            self.graph._food_claims.pop(self.actor,None)
            if food and self.strategy!="waypoint" and number(args.get("x")) and number(args.get("z")):
                self.graph._food_paths.append((self.actor,args["x"],args["z"],food,now+TEAM_LEG_TTL))
                if self.strategy=="known_source" and self.food_choice:
                    guid,product,point_id=self.food_choice
                    if product in food and point_id==args.get("point_id"):
                        self.graph._food_claims[self.actor]=(guid,now+TEAM_LEG_TTL)
            self.food_choice=None
            for owner, (_, _, until) in list(legs.items()):
                if until <= now or owner == self.actor:
                    del legs[owner]
            if (self.strategy not in {"waypoint", "known_source"} and
                    number(args.get("x")) and number(args.get("z"))):
                legs[self.actor] = (args["x"], args["z"], now + TEAM_LEG_TTL)
        self.inflight = {"task_id": task_id, "origin_cell": origin, "strategy": self.strategy, **args}
        # Target is the board objective, while products may include incidental
        # ore stops or may have been muted by inventory_stops.
        kind = (target or {}).get("type")
        key = target.get("prefab") if kind == "inventory" else (
            "@"+kind if kind in ("explore", "idle_supply", "visit_building") else None)
        self.inflight.update(_start=self.position, _objective=key, _stock=self._stocks.get(key, 0))
        if self.watch_supply and key and kind == "inventory":
            self.inflight["_supply_start"] = self.clock()
            lease = self._area_lease
            if lease and lease.product == key and self.strategy == "known_source":
                self.inflight["_source_pos"] = (lease.x, lease.z)
        self.inflight["_before"] = {p: self._stocks.get(p, 0) for p in args.get("products") or ()}
        # Capture the footprint before movement. Intermediate polls may already
        # have merged the new cells into the shared graph by the time we arrive.
        if (self.actor and self.world_id and args.get("products") and self.strategy not in {"known_source", "waypoint"}
                and number(args.get("x")) and number(args.get("z"))):
            gx, gz = cell_at(args["x"], args["z"])
            self.inflight["_unknown"] = frozenset((gx+i, gz+j) for i,j in VISION if (gx+i,gz+j) not in self.cells)

    def break_supply_run(self):
        """Stop timing across combat, player intervention, work and transfers."""
        self._dry_route = None

    def _review_supply(self, leg, reason, now, gain):
        """Only accepted inventory searches count. Never change shared world facts."""
        key = leg["_objective"]
        started = leg.get("_supply_start")
        if (started is None or not self.watch_supply or gain > 0 or now < started
                or reason not in {"search_leg_arrived", "resource_found"}):
            self._dry_route = None
            return
        dry = self._dry_route
        if (not dry or dry["product"] != key or dry["actor"] != self.actor
                or math.dist(self.position, dry["origin"]) > EMPTY_SUPPLY_RADIUS):
            dry = self._dry_route = dict(actor=self.actor, product=key, stock=leg["_stock"],
                                         origin=self.position, since=started, hits=0, last_hit=None, visits=set())
        dry["until"] = now + TEAM_LEG_TTL
        elapsed = now - dry["since"]
        report = self.last_leg_result
        report["supply_seconds"] = round(elapsed, 2)
        cell = cell_at(*self.position)
        if leg.get("strategy") == "known_source":
            if cell in dry["visits"]:
                dry["loop"] = True
            dry["visits"].add(cell)
        # Arrivals with muted products must not erase the previous false
        # detection. New nearby, usable entities still bypass memory routing.
        if reason == "resource_found" and key in (leg.get("products") or ()):
            dry["hits"] += 1
            if dry["last_hit"] and math.dist(self.position, dry["last_hit"]) <= CELL:
                # A short stop may mean a visible but unsafe source. Cool down the actual
                # landing as well as the sighting, even if another leg resets recent_legs.
                if leg.get("strategy")=="known_source" and report["displacement"]<1:
                    self.paused[leg["point_id"]]=now+20
                self._dry_patches.append(dict(actor=self.actor, product=key, stock=leg["_stock"],
                                              origin=self.position, until=now+20))
                source = leg.get("_source_pos")
                if source and 2*CELL < math.dist(source, self.position) <= 20:
                    self._dry_patches.append(dict(self._dry_patches[-1], origin=source))
                self.release_area()
                report.update(decision="change_source", supply_reason="repeated_sighting")
                dry["last_hit"] = None
            else:
                dry["last_hit"] = self.position
        if elapsed >= EMPTY_SUPPLY_SECONDS and (dry["hits"] >= 2 or dry.get("loop")):
            self._dry_pause = dict(actor=self.actor, product=key, stock=leg["_stock"],
                                   origin=self.position, until=now+15)
            self._dry_route = None
            self.release_area()
            report.update(decision="defer_search", supply_reason="no_inventory_progress")

    def _review_leg(self, status, reason, now):
        leg = self.inflight
        start, key = leg["_start"], leg["_objective"]
        x, z = leg.get("x"), leg.get("z")
        if not start or not self.position or not number(x) or not number(z):
            return
        distance = math.dist(start, self.position)
        gain = self._stocks.get(key, 0) - leg["_stock"]
        failed = reason in {"search_point_unavailable", "move_rejected", "search_leg_timeout", "action_timeout"}
        # A receipt can precede its matching position snapshot. Successful
        # arrivals, resource stops and evasions are never charged as stalls.
        change = "continue"
        if failed:
            change = "change_point"
            gx, gz = cell_at(x,z)
            self.paused[f"{gx}:{gz}"] = now + 30
        if key and failed and distance < 1 and gain <= 0:
            old = self.stalls.get(key)
            count = old[3]+1 if old and old[0] > now else 1
            self.stalls[key] = (now + (15 if count >= 2 else 30), start, leg["_stock"], count)
            if count >= 2:
                change = "defer_search"
        elif key and (distance >= 1 or gain > 0 or reason == "search_leg_arrived"):
            self.stalls.pop(key, None)
        self.last_leg_result = dict(start=start, target=(x,z), end=self.position, objective=key,
                                    point_id=leg["point_id"], strategy=leg.get("strategy"),
                                    displacement=round(distance,2), inventory_delta=gain,
                                    status=status, reason=reason, decision=change)
        if status == "completed":
            self._review_supply(leg, reason, now, gain)

    def result(self, status, reason):
        if self.inflight:
            if self.actor is not None and self.world_id == self.graph.world_id:
                self.graph._scout_legs.pop(self.actor, None)
                if status!="completed" or reason!="search_leg_arrived":
                    self.release_area()
                    self.graph._frontier_claims.pop(self.actor, None)
                    self.graph._grass_routes.pop(self.actor,None)
                if status!="completed" or reason!="search_leg_arrived":
                    self.graph._food_claims.pop(self.actor,None)
            identity = self.inflight["point_id"]
            now = self.clock()
            self._review_leg(status, reason, now)
            until = now + 30
            x,z=self.inflight.get("x"),self.inflight.get("z")
            wanted=self.inflight.get("products")
            if self.actor and self.world_id and self.world_id == self.graph.world_id:
                routes = self.graph._empty_routes
                before = self.inflight.get("_before")
                if (status == "completed" and reason == "search_leg_arrived" and before
                        and self.inflight.get("strategy") in {"room_prior", "unknown_frontier", "leave_scanned_patch"}
                        and number(x) and number(z) and self.position and math.dist(self.position, (x,z)) <= ARRIVAL_RADIUS
                        and all(self._stocks.get(p, 0) <= n for p,n in before.items())):
                    routes.setdefault(self.actor, deque(maxlen=8)).append((self.graph.clock(), (x,z), before))
                else:
                    routes.pop(self.actor, None)
            if status == "completed" and reason == "resource_found" and wanted and self.position is not None:
                self.sightings = (*self.sightings[-1:], (now, self.position, frozenset(wanted)))
            else:
                self.sightings = ()
            if (status=="completed" and reason=="search_leg_arrived" and wanted and number(x) and number(z)
                    and self.inflight.get("strategy") not in {"known_source","waypoint"}):
                self.probes.append((now,x,z,frozenset(wanted)))
                if "_gain" in self.inflight and self.world_id == self.graph.world_id:
                    trail = self.graph._search_trails.setdefault(self.actor, deque(maxlen=8))
                    if self.inflight["_gain"] <= 1:
                        trail.append((self.graph.clock(), cell_at(x,z)))
                    else:
                        trail.clear()
            elif reason=="resource_found" or not wanted or self.inflight.get("strategy") in {"known_source","waypoint"}:
                self.probes.clear()
                self.graph._search_trails.pop(self.actor, None)
            if status != "completed" or reason == "search_leg_timeout":
                self.paused[identity] = until
                while len(self.paused) > 256:
                    self.paused.pop(next(iter(self.paused)))
            elif reason == "search_leg_arrived" and self.inflight["origin_cell"] is not None:
                if self.inflight.get("_empty") and self.world_id == self.graph.world_id:
                    products, x, z, radius = self.inflight["_empty"]
                    if "_landing" in self.inflight:
                        scans = self.graph._landing_scans
                        cell = cell_at(x, z)
                        scans[cell] = (self.graph.clock(), self.inflight["_landing"])
                        scans.move_to_end(cell)
                        while len(scans) > EMPTY_AREA_LIMIT:
                            scans.popitem(last=False)
                    areas = self.graph._empty_search_areas
                    for product in products:
                        key = (product, cell_at(x, z))
                        stamp = self.graph.clock()
                        passes = self.graph._scan_passes
                        passes[key] = (*passes.get(key, ())[-3:], stamp)
                        areas[key] = (x, z, radius, stamp + EMPTY_AREA_TTL)
                        areas.move_to_end(key)
                    while len(areas) > EMPTY_AREA_LIMIT:
                        key, _ = areas.popitem(last=False)
                        self.graph._scan_passes.pop(key, None)
                origin = self.inflight["origin_cell"]
                edge = (origin, identity)
                self.recent_legs[edge] = until
                self.recent_legs.move_to_end(edge)
                # Also cool down the immediate reverse leg (B -> A) to prevent 2-point ping-pong.
                dx, dz = self.inflight.get("x"), self.inflight.get("z")
                if number(dx) and number(dz):
                    dest_cell = cell_at(dx, dz)
                    rev_id = f"{origin[0]}:{origin[1]}"
                    rev_edge = (dest_cell, rev_id)
                    self.recent_legs[rev_edge] = now + 18
                    self.recent_legs.move_to_end(rev_edge)
                while len(self.recent_legs) > 64:
                    self.recent_legs.popitem(last=False)
                # Break 3-point triangle oscillation: visiting the same point >=2 times within 30s pauses it.
                prev_cnt, prev_exp = self.recent_points.get(identity, (0, -math.inf))
                cnt = (prev_cnt + 1) if prev_exp > now else 1
                self.recent_points[identity] = (cnt, until)
                self.recent_points.move_to_end(identity)
                while len(self.recent_points) > 64:
                    self.recent_points.popitem(last=False)
                if cnt >= 2:
                    self.paused[identity] = now + 35
                    if len(self.paused) > 256:
                        self.paused.pop(next(iter(self.paused)))
        self.inflight = None

    def summary(self):
        # The planner sees only eight team marks. Avoid crowding a distant
        # ore patch out of that window with eight shrubs in the latest scan.
        now=self.graph.clock()
        fresh=[r for r in self.sources.values() if _fresh_source(r,now)]
        groups={}
        for r in reversed(fresh):
            p=r["product"]
            if p in ("berries","berries_juicy","carrot"):p="fruit"
            if p in ("meat","smallmeat","froglegs"):p="meat"
            groups.setdefault(p,r)
        marks=[]
        for name in ("goldnugget","flint","meat","fruit","rocks","log","cutgrass","twigs"):
            if name in groups:marks.append(groups.pop(name))
        marks.extend(list(groups.values())[:8-len(marks)])
        return {
            "observed_cells": len(self.cells),
            "plant_revisits": self.graph.regrowth.summary(self.position),
            "area_reservations": [
                dict(actor=r.actor, product=r.product, x=r.x, z=r.z, quantity=r.quantity,
                     expires_in=round(r.until-now, 1)) for r in self.graph.area_reservations.active()
            ],
            "remembered_sources": len(fresh),
            "paused_points": len(self.paused),
            **({"pursuit_landings": points[-3:]} if (points := [
                dict(x=x,z=z) for _,(x,z),_ in self.pursuit_zones()]) else {}),
            "sources": [
                {
                    "product": r["product"],
                    **({"prefab": r["prefab"]} if r.get("prefab") else {}),
                    "x": r["x"],
                    "z": r["z"],
                    "available_when_seen": r["available"],
                    **({"work":r["work"]} if r.get("work") else {}),
                    "age_seconds": round(now-r["seen_at"], 1),
                }
                for r in marks
            ],
        }
