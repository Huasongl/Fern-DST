"""Incremental observation-only topological world graph with two-level routing and persistence."""
from __future__ import annotations

from collections import OrderedDict, deque
import json
import math
from pathlib import Path
import re
import time

from common.task_timing import number
from executor.region_resources import room_resources
from executor.regrowth import Regrowth

CELL = 4
NEIGHBORS = ((1, 0), (-1, 0), (0, 1), (0, -1))
MAX_CELLS = 16384
MAX_SOURCES = 1024
MAX_POIS = 128
CLOCKWORK_SIGHTINGS = {"knight", "bishop", "rook"}
FIELD_SITES = {"pigking", "pighouse", "spiderden", "pighead", "resurrectionstone",
               "tallbirdnest", "blue_mushroom", "green_mushroom", "statueglommer"}
FIELD_CLUES = FIELD_SITES | {"beefalo", "beehive", "beebox"}
SAVE_INTERVAL_SECONDS = 15.0

POI_ROOM_KEYWORDS = {
    "pigking": ("PigKingdom", "Deciduous"),
    "pighouse": ("PigVillage", "PigKingdom", "PigTown", "Forest", "Deciduous"),
    "beefalo": ("Savanna", "BeefalowPlain", "Plain"),
    "walrus_camp": ("MacTusk", "Walrus", "Forest", "Clearing"),
    "pond": ("BGGrass", "Pond", "Frog"),
    "pond_mos": ("Marsh", "Swamp"),
    "mermhouse": ("Marsh", "Swamp", "Merm"),
    "spiderden": ("Spider", "Forest", "Rockyland", "Marsh"),
    "beehive": ("Bee", "BGGrass", "Flower"),
    "wasphive": ("KillerBee", "Bee"),
    "tallbirdnest": ("Tallbird", "Rockyland", "Rocky"),
    "catcoonden": ("Deciduous", "Birchnut"),
    "statueglommer": ("Deciduous", "PigKingdom"),
}


def cell_at(x: float, z: float) -> tuple[int, int]:
    return math.floor(x / CELL + 0.5), math.floor(z / CELL + 0.5)


def _safe_world_dir(root: Path, world_id: str) -> Path | None:
    if not isinstance(world_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", world_id):
        return None
    return root / "worlds" / world_id


class WorldGraph:
    """Shared per-world incremental region graph built solely from observed 4x4 cells."""

    def __init__(self, *, persist_root: Path | None = None, clock=time.monotonic):
        self.persist_root = Path(persist_root) if persist_root is not None else None
        self.clock = clock
        self.world_id: str | None = None
        self.cells: OrderedDict[tuple[int, int], dict] = OrderedDict()
        self.sources: OrderedDict = OrderedDict()
        self.regrowth = Regrowth()
        self.pois: OrderedDict[str, dict] = OrderedDict()
        # Moving targets are clues, never stationary POIs or proof of a live enemy.
        self.sightings = OrderedDict()
        # node_id -> {room_type, cells(set), frontier(set), sum_x, sum_z, products(set), pois(set), roads(int)}
        self.nodes: dict[str, dict] = {}
        # node_id -> {neighbor_node_id: {x, z, gx, gz}}
        self.edges: dict[str, dict[str, dict]] = {}
        self._dirty = False
        self._last_save = -math.inf

    def reset(self, world_id: str | None = None) -> None:
        self.world_id = world_id
        self.cells.clear()
        self.sources.clear()
        self.regrowth = Regrowth()
        self.pois.clear()
        self.sightings.clear()
        self.nodes.clear()
        self.edges.clear()
        self._dirty = False
        if world_id and self.persist_root is not None:
            self._load(world_id)

    def _ensure_world(self, observed: dict) -> None:
        wid = (observed.get("world") or {}).get("world_id")
        if isinstance(wid, str) and wid and wid != self.world_id:
            if self.world_id and self._dirty:
                self.save(force=True)
            self.reset(wid)

    def _ensure_node(self, node_id: str, room_type: str | None) -> dict:
        node = self.nodes.get(node_id)
        if node is None:
            node = {
                "room_type": room_type or (node_id.rsplit(":", 1)[-1] if ":" in node_id else node_id),
                "cells": set(),
                "frontier": set(),
                "sum_x": 0.0,
                "sum_z": 0.0,
                "products": set(),
                "pois": set(),
                "roads": 0,
            }
            self.nodes[node_id] = node
            self.edges.setdefault(node_id, {})
        elif room_type and not node.get("room_type"):
            node["room_type"] = room_type
        return node

    def _update_frontier_for(self, key: tuple[int, int]) -> None:
        cell = self.cells.get(key)
        if not cell or not cell.get("land"):
            return
        node_id = cell.get("node_id")
        if not node_id or node_id not in self.nodes:
            return
        gx, gz = key
        has_unseen = any((gx + dx, gz + dz) not in self.cells for dx, dz in NEIGHBORS)
        frontier = self.nodes[node_id]["frontier"]
        if has_unseen:
            frontier.add(key)
        else:
            frontier.discard(key)

    def _add_cell(self, row: dict) -> bool:
        gx, gz, land = row.get("gx"), row.get("gz"), row.get("land")
        if type(gx) is not int or type(gz) is not int or type(land) is not bool:
            return False
        key = (gx, gz)
        existing = self.cells.get(key)
        clean = {"gx": gx, "gz": gz, "land": land}
        if row.get("room_type"):
            clean["room_type"] = row["room_type"]
        if row.get("node_id"):
            clean["node_id"] = row["node_id"]
        elif existing and existing.get("node_id"):
            clean["node_id"] = existing["node_id"]
        if row.get("road") or (existing and existing.get("road")):
            clean["road"] = True
            kind = row.get("road_kind") or (existing or {}).get("road_kind")
            if kind in ("cobblestone", "trail"):
                clean["road_kind"] = kind
                if kind != (existing or {}).get("road_kind"):
                    self._dirty = True
        if row.get("tile") is not None:
            clean["tile"] = row["tile"]

        is_new = existing is None
        self.cells[key] = clean
        self.cells.move_to_end(key)
        while len(self.cells) > MAX_CELLS:
            evicted_key, evicted = self.cells.popitem(last=False)
            enid = evicted.get("node_id")
            if enid and enid in self.nodes:
                self.nodes[enid]["frontier"].discard(evicted_key)

        node_id = clean.get("node_id")
        if land and node_id:
            node = self._ensure_node(node_id, clean.get("room_type"))
            if key not in node["cells"]:
                node["cells"].add(key)
                node["sum_x"] += gx * CELL
                node["sum_z"] += gz * CELL
                if clean.get("road"):
                    node["roads"] += 1
                self._dirty = True
            for dx, dz in NEIGHBORS:
                nkey = (gx + dx, gz + dz)
                ncell = self.cells.get(nkey)
                if ncell and ncell.get("land"):
                    nnid = ncell.get("node_id")
                    if nnid and nnid != node_id:
                        self._ensure_node(nnid, ncell.get("room_type"))
                        if nnid not in self.edges[node_id]:
                            portal = {"x": (gx + nkey[0]) * CELL * 0.5, "z": (gz + nkey[1]) * CELL * 0.5, "gx": gx, "gz": gz}
                            self.edges[node_id][nnid] = portal
                            self.edges[nnid][node_id] = {**portal, "gx": nkey[0], "gz": nkey[1]}
                            self._dirty = True

        self._update_frontier_for(key)
        for dx, dz in NEIGHBORS:
            self._update_frontier_for((gx + dx, gz + dz))
        return is_new

    def observe(self, observed: dict) -> None:
        self._ensure_world(observed)
        perception = observed.get("perception") or {}
        if perception.get("cell_size") != CELL:
            return
        for row in perception.get("cells", []):
            self._add_cell(row)
        for row in perception.get("map_edge") or ():
            if isinstance(row, dict) and (row.get("gx"), row.get("gz")) not in self.cells:
                self._add_cell(row)
        if self.world_id and self.regrowth.observe(observed, self.sources):
            self._dirty = True
        # Record observed resource products on their containing region node.
        for row in observed.get("nearby", []):
            if number(row.get("x")) and number(row.get("z")) and row.get("product"):
                nid = (self.cells.get(cell_at(row["x"], row["z"])) or {}).get("node_id")
                if nid and nid in self.nodes and row["product"] not in self.nodes[nid]["products"]:
                    self.nodes[nid]["products"].add(row["product"])
                    self._dirty = True
        for row in observed.get("work_targets") or []:
            if number(row.get("x")) and number(row.get("z")):
                nid = (self.cells.get(cell_at(row["x"], row["z"])) or {}).get("node_id")
                if nid and nid in self.nodes:
                    for product in row.get("products", []):
                        if product not in self.nodes[nid]["products"]:
                            self.nodes[nid]["products"].add(product)
                            self._dirty = True
        world = observed.get("world") or {}
        day, fraction = world.get("day"), world.get("time")
        now = day + fraction if number(day) and number(fraction) and 0 <= fraction <= 1 else None
        if now is not None:
            for poi in self.pois.values():
                if poi.get("fish_seen", now) > now + .02:
                    for field in ("fish_seen", "fish_left", "fish_due"):
                        poi.pop(field, None)
                    self._dirty = True
        for row in perception.get("pois") or []:
            if isinstance(row, dict) and row.get("prefab") == "pond" and now is not None and number(row.get("fish_left")):
                seconds = row.get("fish_seconds")
                duration = sum(t for t in (world.get("phase_duration_seconds") or {}).values() if number(t) and t > 0) or 480
                # An empty pond with an unhooked catch has no timer yet. Scout later.
                delay = max(1, seconds) if number(seconds) else 30
                row = dict(row, fish_seen=round(now, 5), fish_due=round(now + delay / duration, 5))
            if isinstance(row, dict) and row.get("prefab") in FIELD_CLUES and number(day):
                row = dict(row, seen_day=day)
            self._add_poi(row)
        if number(day):
            for key, note in list(self.sightings.items()):
                if not 0 <= day - note["seen_day"] <= 3:
                    del self.sightings[key]
                    self._dirty = True
            for enemy in observed.get("enemies") or ():
                self._sighting(dict(enemy, seen_day=day))
        if self._dirty and self.persist_root is not None and self.clock() - self._last_save >= SAVE_INTERVAL_SECONDS:
            self.save()

    def _sighting(self, row):
        if not isinstance(row, dict) or row.get("prefab") not in CLOCKWORK_SIGHTINGS:
            return
        if not all(number(row.get(k)) for k in ("seen_day","x","z")):
            return
        # Reloads recycle GUIDs. Keep a bounded history of approximate locations.
        key = (row["prefab"], round(row["x"]/12), round(row["z"]/12))
        item = dict(prefab=row["prefab"], x=round(row["x"]), z=round(row["z"]),
                    seen_day=row["seen_day"], mobile=True)
        if self.sightings.get(key) != item:
            self.sightings[key] = item
            self.sightings.move_to_end(key)
            if len(self.sightings) > 24:
                self.sightings.popitem(last=False)
            self._dirty = True

    def _add_poi(self, row: dict) -> None:
        if not isinstance(row, dict):
            return
        prefab = row.get("prefab")
        if not isinstance(prefab, str) or not prefab or not (number(row.get("x")) and number(row.get("z"))):
            return
        x, z = round(float(row["x"]), 1), round(float(row["z"]), 1)
        guid = row.get("guid")
        if prefab == "pond":
            # GUIDs change across reloads. Nearby ponds can have different stocks.
            key = f"pond:{x}:{z}"
        elif prefab in FIELD_SITES:
            key = f"{prefab}:{x}:{z}"
        elif prefab == "beefalo":
            # Cluster roaming herd sightings by coarse 24-unit cell so one herd does not spam POIs.
            key = f"beefalo:{int(math.floor(x / 24 + 0.5))}:{int(math.floor(z / 24 + 0.5))}"
        elif isinstance(guid, int) and guid > 0:
            key = f"poi:{guid}"
        else:
            key = f"{prefab}:{int(round(x))}:{int(round(z))}"
        nid = row.get("node_id") or self.node_at(x, z)
        entry = {
            "id": key,
            "prefab": prefab,
            "kind": row.get("kind") or "landmark",
            "x": x,
            "z": z,
            **({"node_id": nid} if nid else {}),
        }
        prev = self.pois.get(key)
        if prefab in FIELD_CLUES and number(row.get("seen_day")):
            entry["seen_day"] = row["seen_day"]
        if prefab in {"blue_mushroom", "green_mushroom"}:
            entry["open_phase"] = "night" if prefab == "blue_mushroom" else "dusk"
            if row.get("depleted") is True:
                entry["depleted"] = True
        if prefab == "pond":
            seen, count, due = (row.get(k) for k in ("fish_seen", "fish_left", "fish_due"))
            if number(seen) and number(count) and number(due) and 0 <= count and seen <= due:
                if prev and prev.get("fish_seen", seen) > seen:
                    return
                if (prev and prev.get("fish_left") == count and seen - prev.get("fish_seen", seen) < .01
                        and abs(due - prev.get("fish_due", due)) < .01):
                    return
                entry.update(fish_seen=seen, fish_left=int(count), fish_due=due)
            elif prev and "fish_seen" in prev:
                entry.update({k:prev[k] for k in ("fish_seen", "fish_left", "fish_due")})
        if prev != entry:
            self.pois[key] = entry
            self.pois.move_to_end(key)
            self._dirty = True
        while len(self.pois) > MAX_POIS:
            self.pois.popitem(last=False)
        if nid and nid in self.nodes and prefab not in self.nodes[nid]["pois"]:
            self.nodes[nid]["pois"].add(prefab)
            self._dirty = True

    @staticmethod
    def room_matches_poi(room_type: str | None, poi_prefabs: set[str] | None) -> bool:
        if not room_type or not poi_prefabs:
            return False
        rt_lower = room_type.lower()
        for prefab in poi_prefabs:
            for kw in POI_ROOM_KEYWORDS.get(prefab, ()):
                if kw.lower() in rt_lower:
                    return True
        return False

    def node_at(self, x: float, z: float) -> str | None:
        cell = self.cells.get(cell_at(x, z))
        if cell and cell.get("node_id"):
            return cell["node_id"]
        # Fallback to immediate 4-neighbors in case actor stands on a cell edge.
        gx, gz = cell_at(x, z)
        for dx, dz in NEIGHBORS:
            ncell = self.cells.get((gx + dx, gz + dz))
            if ncell and ncell.get("node_id"):
                return ncell["node_id"]
        return None

    def nearest_node_to(self, x: float, z: float) -> str | None:
        direct = self.node_at(x, z)
        if direct:
            return direct
        best_nid, best_d = None, math.inf
        for nid, node in self.nodes.items():
            cnt = len(node["cells"])
            if cnt <= 0:
                continue
            cx, cz = node["sum_x"] / cnt, node["sum_z"] / cnt
            d = math.hypot(cx - x, cz - z)
            if d < best_d:
                best_nid, best_d = nid, d
        return best_nid

    def route_nodes(self, start_node: str, target_nodes: set[str]) -> list[str] | None:
        """Shortest hop path in the observed region graph from start_node to any node in target_nodes."""
        if not start_node or start_node not in self.edges or not target_nodes:
            return None
        if start_node in target_nodes:
            return [start_node]
        queue = deque([(start_node, [start_node])])
        visited = {start_node}
        while queue:
            current, path = queue.popleft()
            for neighbor in self.edges.get(current, ()):
                if neighbor in visited:
                    continue
                next_path = path + [neighbor]
                if neighbor in target_nodes:
                    return next_path
                visited.add(neighbor)
                queue.append((neighbor, next_path))
        return None

    def next_portal_toward(self, start_node: str, target_nodes: set[str]) -> tuple[dict, str, int] | None:
        """Return (portal_dict, destination_node_id, hops) for the first hop toward target_nodes."""
        path = self.route_nodes(start_node, target_nodes)
        if not path or len(path) < 2:
            return None
        portal = self.edges[path[0]].get(path[1])
        if not portal:
            return None
        return portal, path[-1], len(path) - 1

    def frontier_nodes(self, *, sources: set[str] | None = None, poi_prefabs: set[str] | None = None,
                       exclude: set[str] | None = None) -> tuple[set[str], set[str]]:
        """Return (prior_matching_frontier_nodes, any_frontier_nodes)."""
        priors = room_resources()
        prior_nodes, any_nodes = set(), set()
        for nid, node in self.nodes.items():
            if exclude and nid in exclude:
                continue
            if not node["frontier"]:
                continue
            any_nodes.add(nid)
            rt = node.get("room_type")
            if (sources and sources.intersection(priors.get(rt, ()))) or self.room_matches_poi(rt, poi_prefabs):
                prior_nodes.add(nid)
        return prior_nodes, any_nodes

    def product_nodes(self, product: str, *, exclude: set[str] | None = None) -> set[str]:
        return {
            nid for nid, node in self.nodes.items()
            if product in node["products"] and (not exclude or nid not in exclude)
        }

    def summary(self, current_node: str | None = None, *, limit: int = 12) -> dict:
        hops_map: dict[str, int] = {}
        if current_node and current_node in self.edges:
            hops_map[current_node] = 0
            q = deque([current_node])
            while q:
                cur = q.popleft()
                for nb in self.edges.get(cur, ()):
                    if nb not in hops_map:
                        hops_map[nb] = hops_map[cur] + 1
                        q.append(nb)
        rows = []
        for nid, node in self.nodes.items():
            cnt = len(node["cells"])
            if cnt <= 0:
                continue
            rows.append({
                "node_id": nid,
                "room_type": node["room_type"],
                "hops": hops_map.get(nid),
                "cells": cnt,
                "has_frontier": bool(node["frontier"]),
                "roads": node["roads"],
                "products": sorted(node["products"])[:6],
                **({"pois": sorted(node["pois"])[:4]} if node["pois"] else {}),
                "center": [round(node["sum_x"] / cnt, 1), round(node["sum_z"] / cnt, 1)],
            })
        rows.sort(key=lambda r: (r["hops"] if r["hops"] is not None else 999, -r["cells"], r["node_id"]))
        poi_rows = []
        for entry in self.pois.values():
            pnid = entry.get("node_id")
            poi_rows.append({
                "prefab": entry["prefab"],
                "kind": entry["kind"],
                "x": entry["x"],
                "z": entry["z"],
                **({"node_id": pnid, "hops": hops_map.get(pnid)} if pnid else {}),
            })
        poi_rows.sort(key=lambda r: (r.get("hops") if r.get("hops") is not None else 999, r["prefab"]))
        sites = [p for p in reversed(self.pois.values()) if p["prefab"] in FIELD_CLUES]
        notes = []
        for kind in sorted(FIELD_CLUES):
            for p in [s for s in sites if s["prefab"] == kind][:3]:
                note = {k:p[k] for k in ("prefab","x","z","seen_day","open_phase","depleted") if k in p}
                if kind == "tallbirdnest":
                    # Historical resources in this room, never a claim that an egg is in the nest.
                    products = (self.nodes.get(p.get("node_id")) or {}).get("products") or ()
                    resources = sorted({"ice", "tallbirdegg"}.intersection(products))
                    if resources:
                        note["resources"] = resources
                notes.append(note)
        notes.extend(dict(p) for p in list(reversed(self.sightings.values()))[:5])
        return {
            **({"field_notes": notes} if notes else {}),
            "current_node": current_node,
            "current_room_type": (self.nodes.get(current_node) or {}).get("room_type") if current_node else None,
            "total_nodes": len(self.nodes),
            "total_cells": len(self.cells),
            "regions": rows[:limit],
            **({"pois": poi_rows[:12]} if poi_rows else {}),
        }

    def save(self, *, force: bool = False) -> bool:
        if self.persist_root is None or not self.world_id:
            return False
        if not force and not self._dirty:
            return False
        wdir = _safe_world_dir(self.persist_root, self.world_id)
        if wdir is None:
            return False
        wdir.mkdir(parents=True, exist_ok=True)
        path = wdir / "world_graph.json"
        payload = {
            "version": 1,
            "world_id": self.world_id,
            "cells": [
                {k: v for k, v in cell.items() if k in ("gx", "gz", "land", "node_id", "room_type", "road", "road_kind")}
                for cell in self.cells.values()
            ],
            "products": {nid: sorted(node["products"]) for nid, node in self.nodes.items() if node["products"]},
            "pois": list(self.pois.values()),
            "sightings": list(self.sightings.values()),
            "regrowth": self.regrowth.dump(),
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
        self._dirty = False
        self._last_save = self.clock()
        return True

    def _load(self, world_id: str) -> bool:
        if self.persist_root is None:
            return False
        wdir = _safe_world_dir(self.persist_root, world_id)
        if wdir is None:
            return False
        path = wdir / "world_graph.json"
        if not path.is_file():
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if data.get("version") != 1 or data.get("world_id") != world_id:
            return False
        for row in data.get("cells") or []:
            if isinstance(row, dict):
                self._add_cell(row)
        for nid, prods in (data.get("products") or {}).items():
            if nid in self.nodes and isinstance(prods, list):
                self.nodes[nid]["products"].update(p for p in prods if isinstance(p, str))
        self.regrowth.load(data.get("regrowth"))
        for row in data.get("sightings") or ():
            self._sighting(row)
        for poi in data.get("pois") or []:
            if isinstance(poi, dict):
                self._add_poi(poi)
        self._dirty = False
        return True
