"""Pure, deterministic prompt budget packer & observation delta compactor for DST-Buddy.

Zero I/O, zero input mutation. Designed for persistent dual-model sessions
(``agy`` + ``codex``) so unchanged observation blobs are omitted while critical
safety alerts, active threats, and manual commands are never dropped or truncated.
"""
from __future__ import annotations

from copy import deepcopy
import json
import math
import re
import threading
from typing import Any

DEFAULT_PROMPT_MAX_CHARS = 4500
DEFAULT_VITAL_THRESHOLD = 3.0
DEFAULT_POSITION_MOVE_THRESHOLD = 8.0

# Prompt section priority tiers.
TIER_CRITICAL = 0
TIER_HIGH = 1
TIER_MEDIUM = 2
TIER_LOW = 3

_TIER_ALIASES: dict[str, int] = {
    "0": TIER_CRITICAL,
    "critical": TIER_CRITICAL,
    "1": TIER_HIGH,
    "high": TIER_HIGH,
    "2": TIER_MEDIUM,
    "medium": TIER_MEDIUM,
    "3": TIER_LOW,
    "low": TIER_LOW,
}

# Critical safety thresholds for observation delta compaction.
CRITICAL_HEALTH_PCT = 45.0
CRITICAL_HUNGER_PCT = 50.0
CRITICAL_SANITY_PCT = 35.0
CRITICAL_TEMP_LOW = 12.0
CRITICAL_TEMP_HIGH = 58.0

_WORLD_FIELDS = ("phase", "season", "day", "remaining_days_in_season")
_NUMERIC_VITAL_FIELDS = ("health", "hunger", "sanity", "temperature", "moisture", "wetness")
_PCT_VITAL_THRESHOLDS: dict[str, tuple[str, float]] = {
    "health": ("health_max", CRITICAL_HEALTH_PCT),
    "hunger": ("hunger_max", CRITICAL_HUNGER_PCT),
    "sanity": ("sanity_max", CRITICAL_SANITY_PCT),
}
_BOOL_CRITICAL_VITALS = ("dead", "freezing", "overheating", "in_light")

# Minimum characters needed to make a trimmed section meaningful (prefix + marker).
_MIN_TRIM_CHARS_HIGH = 18
_MIN_TRIM_CHARS_MEDIUM = 28

# Defensive secret patterns scrubbed by strip_sensitive_lines().
_SECRET_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{10,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{10,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}\b"),
    re.compile(
        r"(?i)(?:^|[\s\"'{\[,;])"
        r"(?:[A-Z0-9_]*api[_-]?key|[A-Z0-9_]*secret[_-]?key|"
        r"[A-Z0-9_]*access[_-]?token|[A-Z0-9_]*refresh[_-]?token|"
        r"[A-Z0-9_]*auth[_-]?token|token)"
        r"[\"']?\s*[:=]\s*[\"']?[^\s\"',}\]]+"
    ),
    re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+\S+"),
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows(records):
    """Keep every marker, including uncommon flags, without repeating keys."""
    if not isinstance(records, list) or len(records) < 3 or not all(isinstance(r, dict) for r in records):
        return records
    keys = list(dict.fromkeys(k for row in records for k in row))
    return {"columns": keys, "rows": [[row.get(k) for k in keys] for row in records]}


def _uniform_rows(rows):
    """Only collapse repeated keys when every record has the exact same fields."""
    if not isinstance(rows, list) or len(rows) < 3 or not isinstance(rows[0], dict):
        return rows
    keys = rows[0].keys()
    return _rows(rows) if all(isinstance(r, dict) and r.keys() == keys for r in rows) else rows


def pack_project_recipes(facts):
    """Keep live costs and feasibility on every turn. Only the wire representation changes."""
    projects = facts.get("单件配方")
    if not isinstance(projects, dict) or len(projects) < 3:
        return facts
    table = _rows([dict(prefab=name, **entry) for name, entry in projects.items()])
    return {**facts, "单件配方": table}


def _recipe_index(recipes):
    supported = {k: r for k, r in recipes.items() if _as_dict(r).get("supported")}
    return {
        "supported": list(supported),
        "ready": [k for k, r in supported.items() if r.get("ready")],
        "placement": [k for k, r in supported.items() if r.get("placement")],
        "product_if_different": {k: r["product"] for k, r in supported.items()
                                 if r.get("product") and r["product"] != k},
    }


def compact_planning_context(context: dict) -> dict:
    """Read-only projection for Fern's prompt builder. Never pass this to validators.

    Fern shares the first world map across the team. Prefer a requested actor's
    map and retain each actor's own location and remembered resource sources.
    """
    members = context["members"]
    requested = context["request_ids"] or list(members)
    out = dict(context, members={})
    household = members[requested[0]].get("household") if requested else None
    shared = bool(household) and all(members[k].get("household") == household for k in requested)
    if shared:
        out["shared_household"] = household
    known_sources = set()
    for slot in dict.fromkeys([*requested, *members]):
        actor = members[slot]
        obs = _as_dict(actor.get("observation"))
        board = _as_dict(actor.get("current_task_board"))
        world_map = _as_dict(board.get("world_map"))
        if slot in requested:
            row = {k: v for k, v in actor.items() if k not in ("version", "intent_version")}
            if shared:
                row.pop("household")
            view = {k: v for k, v in obs.items() if k not in ("token", "sampled_at", "revision")}
            buddy = obs.get("buddy")
            if isinstance(buddy, dict) and "items" in buddy:
                view["buddy"] = dict(buddy, items=_uniform_rows(buddy["items"]))
            if isinstance(actor.get("supported_capabilities"), list):
                view.pop("capabilities", None)
            if isinstance(obs.get("recipes"), dict):
                view["recipes_summary"] = _recipe_index(view.pop("recipes"))
            if isinstance(obs.get("owner"), dict):
                view["owner"] = {k: v for k, v in obs["owner"].items() if k != "userid"}
            if isinstance(obs.get("camp_work"), dict):
                camp = view["camp_work"] = dict(obs["camp_work"])
                if "trees" in camp:
                    camp["trees"] = _rows(camp["trees"])
            for key in ("nearby", "work_targets", "transfer_receipts"):
                if key in view:
                    view[key] = _rows(view[key])
            jobs = dict(board)
            if "tasks" in board:
                jobs["tasks"] = _uniform_rows(board["tasks"])
            if isinstance(actor.get("role_history"), list):
                row["role_history"] = [
                    dict(r, tasks=_uniform_rows(r["tasks"])) if isinstance(r, dict) and "tasks" in r else r
                    for r in actor["role_history"]
                ]
        else:
            # Peers are context only. Keep handoff, danger and map information,
            # never private orders, history, catalogs or action transcripts.
            row = {"interaction": {}, "active_task_id": actor.get("active_task_id")}
            view = {k: obs[k] for k in ("buddy_name", "enemies", "places", "resource_marks") if k in obs}
            view["buddy"] = {k: v for k, v in _as_dict(obs.get("buddy")).items() if k != "items"}
            view["perception"] = {k: v for k, v in _as_dict(obs.get("perception")).items()
                                  if k in ("hazards", "pois")}
            jobs = {"tasks": [{k: t[k] for k in ("target", "status", "blocked_reason") if k in t}
                              for t in board.get("tasks") or [] if isinstance(t, dict)]}
        # Fern normally drops all but the first actor's search memory. Keep
        # requested actors' memories and any distinct markers from their peers.
        if isinstance(board.get("search_memory"), dict):
            memory = dict(board["search_memory"])
            jobs.pop("search_memory", None)
            sources = []
            for source in memory.get("sources") or []:
                mark = _as_dict(source)
                key = tuple(str(mark.get(k)) for k in ("product", "prefab", "x", "z", "available_when_seen"))
                if slot in requested or key not in known_sources:
                    sources.append(source)
                known_sources.add(key)
            if slot in requested:
                if "sources" in memory:
                    memory["sources"] = _rows(sources)
                jobs["local_search_memory"] = memory
            elif sources:
                jobs["remembered_sources"] = _rows(sources)
        if world_map:
            wm = jobs["world_map"] = dict(world_map)
            for key in ("regions", "pois"):
                if key in wm:
                    wm[key] = _rows(wm[key])
            for key in ("current_node", "current_room_type"):
                if key in wm:
                    jobs[key] = wm[key]
        row["observation"] = view
        if board:
            row["current_task_board"] = jobs
        out["members"][slot] = row
    return out


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _as_int(value: Any) -> int | None:
    f = _as_float(value)
    if f is None:
        return None
    return int(round(f))


def _safe_deepcopy(value: Any) -> Any:
    try:
        return deepcopy(value)
    except Exception:
        return None


def _extract_world_id(obs: Any) -> str | None:
    d = _as_dict(obs)
    if not d:
        return None
    top = d.get("world_id")
    if isinstance(top, str) and top.strip():
        return top.strip()
    world = _as_dict(d.get("world"))
    nested = world.get("world_id")
    if isinstance(nested, str) and nested.strip():
        return nested.strip()
    return None


def _extract_world(obs: dict[str, Any]) -> dict[str, Any]:
    world = _as_dict(obs.get("world"))
    out: dict[str, Any] = {}
    for field in _WORLD_FIELDS:
        if field in world:
            out[field] = world[field]
        elif field in obs:
            out[field] = obs[field]
    return out


def _extract_vitals(obs: dict[str, Any]) -> dict[str, Any]:
    """Extract vital metrics from buddy/vitals/top-level sections without mutation."""
    buddy = _as_dict(obs.get("buddy"))
    vitals_section = _as_dict(obs.get("vitals"))
    keys = (
        _NUMERIC_VITAL_FIELDS
        + ("health_max", "hunger_max", "sanity_max", "health_pct", "hunger_pct", "sanity_pct")
        + _BOOL_CRITICAL_VITALS
    )
    out: dict[str, Any] = {}
    for source in (obs, buddy, vitals_section):
        for k in keys:
            if k in source and source[k] is not None:
                out[k] = source[k]
    return out


def _vital_pct(vitals: dict[str, Any], name: str) -> float | None:
    pct_key = f"{name}_pct"
    explicit_pct = _as_float(vitals.get(pct_key))
    if explicit_pct is not None:
        return explicit_pct
    val = _as_float(vitals.get(name))
    if val is None:
        return None
    max_key, _ = _PCT_VITAL_THRESHOLDS[name]
    max_val = _as_float(vitals.get(max_key))
    if max_val is not None and max_val > 0.0:
        return (val / max_val) * 100.0
    # When *_max is absent, treat raw value directly as a 0-100 percentage.
    return val


def _is_numeric_vital_critical(vitals: dict[str, Any], name: str) -> bool:
    if name in _PCT_VITAL_THRESHOLDS:
        pct = _vital_pct(vitals, name)
        if pct is None:
            return False
        _, threshold = _PCT_VITAL_THRESHOLDS[name]
        return pct <= threshold
    if name == "temperature":
        temp = _as_float(vitals.get("temperature"))
        if temp is None:
            return False
        return temp <= CRITICAL_TEMP_LOW or temp >= CRITICAL_TEMP_HIGH
    return False


def _extract_inventory(obs: dict[str, Any]) -> dict[str, int]:
    """Normalize inventory into {prefab: positive_count}."""
    raw = obs.get("inventory")
    if raw is None:
        raw = _as_dict(obs.get("buddy")).get("inventory")
    counts: dict[str, int] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if not isinstance(k, str) or not k:
                continue
            n = _as_int(v)
            if n is not None and n > 0:
                counts[k] = counts.get(k, 0) + n
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            prefab = item.get("prefab") or item.get("name") or item.get("item")
            if not isinstance(prefab, str) or not prefab:
                continue
            n = _as_int(item.get("count", 1))
            if n is not None and n > 0:
                counts[prefab] = counts.get(prefab, 0) + n
    return counts


def _canonical_task_id(task: dict[str, Any], index: int) -> str:
    for key in ("id", "task_id", "uid"):
        val = task.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip()
    try:
        return json.dumps(task, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        return f"task_{index}"


def _extract_tasks(obs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = obs.get("tasks")
    if raw is None:
        raw = obs.get("active_tasks")
    if raw is None:
        raw = _as_dict(obs.get("task_board")).get("tasks")

    tasks: dict[str, dict[str, Any]] = {}
    if isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                tid = _canonical_task_id(item, idx)
                tasks[tid] = item
    elif isinstance(raw, dict):
        for k, item in raw.items():
            if isinstance(item, dict):
                tid = str(k)
                tasks[tid] = item
    return tasks


def _extract_enemies_and_escape(obs: dict[str, Any]) -> tuple[list[Any], bool]:
    raw_enemies = obs.get("enemies")
    if raw_enemies is None:
        raw_enemies = _as_dict(obs.get("perception")).get("enemies")

    enemies: list[Any] = []
    if isinstance(raw_enemies, list):
        for item in raw_enemies:
            if isinstance(item, dict):
                if item.get("hostile") is False:
                    continue
                enemies.append(item)
            elif item is not None:
                enemies.append(item)

    buddy = _as_dict(obs.get("buddy"))
    escape = bool(obs.get("escape") or buddy.get("escape"))
    return enemies, escape


def _extract_position(obs: dict[str, Any]) -> tuple[float, float] | None:
    buddy = _as_dict(obs.get("buddy"))
    candidates = (
        buddy.get("position"),
        buddy.get("pos"),
        obs.get("position"),
        obs.get("pos"),
    )
    for pos in candidates:
        if isinstance(pos, dict):
            x = _as_float(pos.get("x"))
            z = _as_float(pos.get("z") if "z" in pos else pos.get("y"))
            if x is not None and z is not None:
                return (x, z)
        elif isinstance(pos, (list, tuple)) and len(pos) >= 2:
            x = _as_float(pos[0])
            z = _as_float(pos[1])
            if x is not None and z is not None:
                return (x, z)
    return None


def compute_obs_delta(
    prev_obs: dict[str, Any] | None,
    curr_obs: dict[str, Any] | None,
    *,
    vital_threshold: float = DEFAULT_VITAL_THRESHOLD,
    position_threshold: float = DEFAULT_POSITION_MOVE_THRESHOLD,
) -> dict[str, Any]:
    """Compute a minimal, safety-preserving observation delta between two ticks.

    Guarantees:
    - Never mutates ``prev_obs`` or ``curr_obs``.
    - Emits ``mode="full"`` when ``prev_obs`` is None/malformed or ``world_id`` changes.
    - Always preserves active hostile enemies or ``escape=True`` verbatim.
    - Always captures vitals that cross critical safety thresholds even when
      numeric delta is smaller than ``vital_threshold``.
    """
    curr_is_dict = isinstance(curr_obs, dict)
    curr = curr_obs if curr_is_dict else {}
    curr_wid = _extract_world_id(curr)

    if prev_obs is None or not isinstance(prev_obs, dict):
        snapshot = _safe_deepcopy(curr) if curr_is_dict else {}
        return {
            "mode": "full",
            "world_changed": False,
            "world_id": curr_wid,
            "snapshot": snapshot if isinstance(snapshot, dict) else {},
            "is_noop": not bool(curr),
        }

    prev_wid = _extract_world_id(prev_obs)
    if (prev_wid is not None or curr_wid is not None) and prev_wid != curr_wid:
        snapshot = _safe_deepcopy(curr) if curr_is_dict else {}
        return {
            "mode": "full",
            "world_changed": True,
            "world_id": curr_wid,
            "prev_world_id": prev_wid,
            "snapshot": snapshot if isinstance(snapshot, dict) else {},
            "is_noop": False,
        }

    vt_val = _as_float(vital_threshold)
    threshold = max(0.0, vt_val if vt_val is not None else DEFAULT_VITAL_THRESHOLD)
    pt_val = _as_float(position_threshold)
    pos_threshold = max(0.0, pt_val if pt_val is not None else DEFAULT_POSITION_MOVE_THRESHOLD)

    delta: dict[str, Any] = {
        "mode": "delta",
        "world_changed": False,
        "world_id": curr_wid,
    }
    unchanged_fields: list[str] = []

    # 1. World fields (phase, season, day, remaining_days_in_season)
    prev_world = _extract_world(prev_obs)
    curr_world = _extract_world(curr)
    world_diff: dict[str, Any] = {}
    for field in _WORLD_FIELDS:
        if field in curr_world or field in prev_world:
            if curr_world.get(field) != prev_world.get(field):
                world_diff[field] = _safe_deepcopy(curr_world.get(field))
    if world_diff:
        delta["world"] = world_diff
    else:
        unchanged_fields.append("world")

    # 2. Vitals (significant change >= threshold OR critical safety crossing/flag)
    prev_vitals = _extract_vitals(prev_obs)
    curr_vitals = _extract_vitals(curr)
    vitals_diff: dict[str, Any] = {}

    for metric in _NUMERIC_VITAL_FIELDS:
        if metric not in curr_vitals and metric not in prev_vitals:
            continue
        prev_raw = prev_vitals.get(metric)
        curr_raw = curr_vitals.get(metric)
        if curr_raw == prev_raw:
            continue
        p_num = _as_float(prev_raw)
        c_num = _as_float(curr_raw)
        if p_num is None or c_num is None:
            vitals_diff[metric] = _safe_deepcopy(curr_raw)
            continue

        significant = abs(c_num - p_num) >= threshold
        if not significant and metric in _PCT_VITAL_THRESHOLDS:
            p_pct = _vital_pct(prev_vitals, metric)
            c_pct = _vital_pct(curr_vitals, metric)
            if p_pct is not None and c_pct is not None and abs(c_pct - p_pct) >= threshold:
                significant = True

        prev_crit = _is_numeric_vital_critical(prev_vitals, metric)
        curr_crit = _is_numeric_vital_critical(curr_vitals, metric)
        crossed_or_in_critical = (prev_crit != curr_crit) or curr_crit

        if significant or crossed_or_in_critical:
            vitals_diff[metric] = curr_raw

    for flag in _BOOL_CRITICAL_VITALS:
        if flag not in curr_vitals and flag not in prev_vitals:
            continue
        if curr_vitals.get(flag) != prev_vitals.get(flag):
            vitals_diff[flag] = curr_vitals.get(flag)

    if vitals_diff:
        delta["vitals"] = vitals_diff
    else:
        unchanged_fields.append("vitals")

    # 3. Inventory delta: {"added": {k: +n}, "removed": {k: -n}}
    prev_inv = _extract_inventory(prev_obs)
    curr_inv = _extract_inventory(curr)
    added: dict[str, int] = {}
    removed: dict[str, int] = {}
    for prefab in sorted(set(prev_inv) | set(curr_inv)):
        diff = curr_inv.get(prefab, 0) - prev_inv.get(prefab, 0)
        if diff > 0:
            added[prefab] = diff
        elif diff < 0:
            removed[prefab] = diff
    if added or removed:
        delta["inventory_delta"] = {"added": added, "removed": removed}
    else:
        unchanged_fields.append("inventory")

    # 4. Tasks changed (added / updated / removed)
    prev_tasks = _extract_tasks(prev_obs)
    curr_tasks = _extract_tasks(curr)
    tasks_added: list[dict[str, Any]] = []
    tasks_updated: list[dict[str, Any]] = []
    tasks_removed: list[dict[str, Any]] = []

    for tid, t_curr in curr_tasks.items():
        if tid not in prev_tasks:
            tasks_added.append(_safe_deepcopy(t_curr))
        elif prev_tasks[tid] != t_curr:
            t_prev = prev_tasks[tid]
            tasks_updated.append(
                {
                    "id": tid,
                    "prev_status": t_prev.get("status", t_prev.get("state")),
                    "curr_status": t_curr.get("status", t_curr.get("state")),
                    "task": _safe_deepcopy(t_curr),
                }
            )
    for tid, t_prev in prev_tasks.items():
        if tid not in curr_tasks:
            tasks_removed.append(_safe_deepcopy(t_prev))

    if tasks_added or tasks_updated or tasks_removed:
        delta["tasks_changed"] = {
            "added": tasks_added,
            "updated": tasks_updated,
            "removed": tasks_removed,
        }
    else:
        unchanged_fields.append("tasks")

    # 5. Enemies & escape (NEVER hide active enemies or escape=True)
    prev_enemies, prev_escape = _extract_enemies_and_escape(prev_obs)
    curr_enemies, curr_escape = _extract_enemies_and_escape(curr)
    has_active_threat = bool(curr_enemies) or curr_escape
    threat_changed = (curr_enemies != prev_enemies) or (curr_escape != prev_escape)
    if has_active_threat or threat_changed:
        delta["enemies_changed"] = {
            "active": has_active_threat,
            "escape": curr_escape,
            "enemies": _safe_deepcopy(curr_enemies),
        }
    else:
        unchanged_fields.append("enemies")

    # 6. Position movement (>= position_threshold units)
    prev_pos = _extract_position(prev_obs)
    curr_pos = _extract_position(curr)
    if prev_pos is not None and curr_pos is not None:
        dist = math.hypot(curr_pos[0] - prev_pos[0], curr_pos[1] - prev_pos[1])
        if dist >= pos_threshold:
            delta["position_moved"] = {
                "from": {"x": prev_pos[0], "z": prev_pos[1]},
                "to": {"x": curr_pos[0], "z": curr_pos[1]},
                "distance": round(dist, 2),
            }
        else:
            unchanged_fields.append("position")
    elif prev_pos != curr_pos:
        delta["position_moved"] = {
            "from": {"x": prev_pos[0], "z": prev_pos[1]} if prev_pos is not None else None,
            "to": {"x": curr_pos[0], "z": curr_pos[1]} if curr_pos is not None else None,
            "distance": None,
        }
    else:
        unchanged_fields.append("position")

    delta["unchanged_fields"] = unchanged_fields
    has_meaningful_change = any(
        k in delta
        for k in (
            "world",
            "vitals",
            "inventory_delta",
            "tasks_changed",
            "enemies_changed",
            "position_moved",
        )
    )
    delta["is_noop"] = (not has_meaningful_change) and (not has_active_threat)
    return delta


def strip_sensitive_lines(text: Any) -> str:
    """Remove lines containing accidental API keys, tokens, or credentials.

    Returns the original string verbatim when no sensitive line is detected so
    normal Chinese/English gameplay prompts are never altered.
    """
    if text is None:
        return ""
    raw = text if isinstance(text, str) else str(text)
    if not raw:
        return ""

    lines = raw.splitlines()
    found_secret = False
    clean_lines: list[str] = []
    for line in lines:
        if any(pat.search(line) for pat in _SECRET_LINE_PATTERNS):
            found_secret = True
            continue
        clean_lines.append(line)

    if not found_secret:
        return raw
    return "\n".join(clean_lines)


def _normalize_tier(raw_tier: Any) -> int:
    if isinstance(raw_tier, bool):
        return TIER_LOW
    if isinstance(raw_tier, int):
        if raw_tier <= TIER_CRITICAL:
            return TIER_CRITICAL
        if raw_tier >= TIER_LOW:
            return TIER_LOW
        return raw_tier
    if isinstance(raw_tier, str):
        key = raw_tier.strip().lower()
        if key in _TIER_ALIASES:
            return _TIER_ALIASES[key]
    return TIER_LOW


def _head_trim(text: str, max_len: int) -> str | None:
    """Keep the leading portion of ``text`` and append ``...[已省略N字]`` within ``max_len``."""
    if len(text) <= max_len:
        return text
    min_marker_len = len("...[已省略1字]")
    if max_len <= min_marker_len:
        return None

    keep = max_len - min_marker_len
    best_keep = 0
    while keep > 0:
        omitted = len(text) - keep
        marker = f"...[已省略{omitted}字]"
        total = keep + len(marker)
        if total <= max_len:
            best_keep = keep
            break
        keep -= total - max_len

    if best_keep <= 0:
        return None

    prefix = text[:best_keep]
    omitted = len(text) - len(prefix)
    result = f"{prefix}...[已省略{omitted}字]"
    if len(result) > max_len:
        overflow = len(result) - max_len
        prefix = text[: max(0, len(prefix) - overflow)]
        if not prefix:
            return None
        omitted = len(text) - len(prefix)
        result = f"{prefix}...[已省略{omitted}字]"
    return result if len(result) <= max_len else None


def _water_fill_budgets(lengths: list[int], total_budget: int) -> list[int]:
    """Distribute ``total_budget`` fairly across sections without wasting space."""
    n = len(lengths)
    alloc = [0] * n
    remaining_indices = sorted(range(n), key=lambda i: (lengths[i], i))
    pool = max(0, total_budget)

    while remaining_indices and pool > 0:
        count = len(remaining_indices)
        share = pool // count
        progressed = False
        next_indices: list[int] = []
        for idx in remaining_indices:
            if lengths[idx] <= share:
                alloc[idx] = lengths[idx]
                pool -= lengths[idx]
                progressed = True
            else:
                next_indices.append(idx)
        if not progressed:
            # All remaining items exceed equal share; split evenly with remainder to earlier order.
            ordered = sorted(remaining_indices)
            base = pool // len(ordered)
            rem = pool % len(ordered)
            for pos, idx in enumerate(ordered):
                alloc[idx] = base + (1 if pos < rem else 0)
            pool = 0
            break
        remaining_indices = next_indices
    return alloc


def pack_prompt_sections(
    sections: list[dict[str, Any]] | None,
    *,
    max_chars: int = DEFAULT_PROMPT_MAX_CHARS,
    separator: str = "\n\n",
    scrub_secrets: bool = True,
) -> dict[str, Any]:
    """Pack tiered prompt sections within ``max_chars`` while protecting Tier 0.

    Tier policy:
    - Tier 0 (CRITICAL) and ``required=True`` sections: NEVER dropped or truncated.
      If they alone exceed ``max_chars``, ``budget_exceeded_by_critical=True``.
    - Tier 1 (HIGH): kept before Tier 2/3; head-trimmed with ``...[已省略N字]`` only if needed.
    - Tier 2 (MEDIUM): kept if budget allows; head-trimmed or dropped cleanly when tight.
    - Tier 3 (LOW): dropped first when budget is tight.
    """
    budget = max(0, _as_int(max_chars) if _as_int(max_chars) is not None else DEFAULT_PROMPT_MAX_CHARS)
    sep = separator if isinstance(separator, str) else "\n\n"
    sep_len = len(sep)

    items: list[dict[str, Any]] = []
    if isinstance(sections, (list, tuple)):
        for idx, sec in enumerate(sections):
            if not isinstance(sec, dict):
                continue
            name = str(sec.get("name") or f"section_{idx}")
            raw_text = "" if sec.get("text") is None else str(sec.get("text"))
            text = strip_sensitive_lines(raw_text) if scrub_secrets else raw_text
            if not text:
                continue
            tier = _normalize_tier(sec.get("tier", TIER_LOW))
            required = bool(sec.get("required", False))
            items.append(
                {
                    "index": idx,
                    "name": name,
                    "tier": tier,
                    "protected": tier == TIER_CRITICAL or required,
                    "text": text,
                }
            )

    raw_prompt = sep.join(item["text"] for item in items)
    raw_chars = len(raw_prompt)

    if not items:
        return {
            "prompt": "",
            "raw_chars": 0,
            "packed_chars": 0,
            "max_chars": budget,
            "saved_chars": 0,
            "saved_pct": 0.0,
            "kept_sections": [],
            "trimmed_sections": [],
            "dropped_sections": [],
            "budget_exceeded_by_critical": False,
        }

    # Fast path: everything fits verbatim.
    if raw_chars <= budget:
        return {
            "prompt": raw_prompt,
            "raw_chars": raw_chars,
            "packed_chars": raw_chars,
            "max_chars": budget,
            "saved_chars": 0,
            "saved_pct": 0.0,
            "kept_sections": [item["name"] for item in items],
            "trimmed_sections": [],
            "dropped_sections": [],
            "budget_exceeded_by_critical": False,
        }

    selected_text: dict[int, str] = {}
    trimmed_indices: set[int] = set()

    def _current_chars() -> int:
        if not selected_text:
            return 0
        return sum(len(t) for t in selected_text.values()) + sep_len * (len(selected_text) - 1)

    def _sep_cost_for(add_count: int) -> int:
        if add_count <= 0:
            return 0
        if not selected_text:
            return sep_len * (add_count - 1)
        return sep_len * add_count

    # Step 1: Always preserve Tier 0 / required sections verbatim.
    protected = [item for item in items if item["protected"]]
    for item in protected:
        selected_text[item["index"]] = item["text"]

    critical_chars = _current_chars()
    budget_exceeded_by_critical = critical_chars > budget

    # Step 2: Fill remaining budget by tier priority (1 -> 2 -> 3).
    if not budget_exceeded_by_critical:
        stop_lower_tiers = False
        for tier in (TIER_HIGH, TIER_MEDIUM, TIER_LOW):
            if stop_lower_tiers:
                break
            tier_items = [item for item in items if (not item["protected"]) and item["tier"] == tier]
            if not tier_items:
                continue

            remaining = budget - _current_chars()
            if remaining <= 0:
                break

            full_need = sum(len(it["text"]) for it in tier_items) + _sep_cost_for(len(tier_items))
            if full_need <= remaining:
                for it in tier_items:
                    selected_text[it["index"]] = it["text"]
                continue

            # This tier does not fully fit verbatim; lower tiers must be dropped.
            stop_lower_tiers = True

            if tier == TIER_LOW:
                # Tier 3 is dropped first when tight; only keep whole items that fit.
                for it in tier_items:
                    rem = budget - _current_chars()
                    need = len(it["text"]) + _sep_cost_for(1)
                    if need <= rem:
                        selected_text[it["index"]] = it["text"]
                continue

            # Tier 1 or Tier 2: fit as many sections as can get at least min useful length,
            # using water-filling so compact sections stay verbatim while large ones trim.
            min_trim = _MIN_TRIM_CHARS_HIGH if tier == TIER_HIGH else _MIN_TRIM_CHARS_MEDIUM
            chosen: list[dict[str, Any]] = []
            for count in range(len(tier_items), 0, -1):
                candidate = tier_items[:count]
                text_pool = remaining - _sep_cost_for(count)
                min_needed = sum(min(len(it["text"]), min_trim) for it in candidate)
                if text_pool >= min_needed and text_pool > 0:
                    chosen = candidate
                    break

            if not chosen:
                continue

            text_pool = remaining - _sep_cost_for(len(chosen))
            allocs = _water_fill_budgets([len(it["text"]) for it in chosen], text_pool)
            for it, limit in zip(chosen, allocs):
                if len(it["text"]) <= limit:
                    selected_text[it["index"]] = it["text"]
                else:
                    trimmed = _head_trim(it["text"], limit)
                    if trimmed is not None:
                        selected_text[it["index"]] = trimmed
                        trimmed_indices.add(it["index"])

    # Reassemble in original section order.
    kept_texts: list[str] = []
    kept_sections: list[str] = []
    trimmed_sections: list[str] = []
    dropped_sections: list[str] = []

    for item in items:
        idx = item["index"]
        if idx in selected_text:
            kept_texts.append(selected_text[idx])
            kept_sections.append(item["name"])
            if idx in trimmed_indices:
                trimmed_sections.append(item["name"])
        else:
            dropped_sections.append(item["name"])

    prompt = sep.join(kept_texts)
    packed_chars = len(prompt)
    saved_chars = max(0, raw_chars - packed_chars)
    saved_pct = round((saved_chars / raw_chars) * 100.0, 2) if raw_chars > 0 else 0.0

    return {
        "prompt": prompt,
        "raw_chars": raw_chars,
        "packed_chars": packed_chars,
        "max_chars": budget,
        "saved_chars": saved_chars,
        "saved_pct": saved_pct,
        "kept_sections": kept_sections,
        "trimmed_sections": trimmed_sections,
        "dropped_sections": dropped_sections,
        "budget_exceeded_by_critical": budget_exceeded_by_critical,
    }


class SlotDeltaTracker:
    """Thread-safe per-slot observation delta tracker for persistent CLI sessions.

    Tracks the last sent observation per ``(world_id, slot)`` and automatically
    resets on ``world_id`` change or explicit ``invalidate(slot)``.
    """

    def __init__(
        self,
        *,
        vital_threshold: float = DEFAULT_VITAL_THRESHOLD,
        position_threshold: float = DEFAULT_POSITION_MOVE_THRESHOLD,
    ) -> None:
        self._lock = threading.Lock()
        self._vital_threshold = vital_threshold
        self._position_threshold = position_threshold
        # slot -> (world_id, last_obs_deepcopy)
        self._state: dict[str, tuple[str | None, dict[str, Any]]] = {}

    def invalidate(self, slot: str | None = None) -> None:
        """Clear cached observation state for one slot (or all slots if None)."""
        with self._lock:
            if slot is None:
                self._state.clear()
            else:
                self._state.pop(slot, None)

    def invalidate_all(self) -> None:
        """Clear cached observation state for all slots."""
        with self._lock:
            self._state.clear()

    def tracked_slots(self) -> dict[str, str | None]:
        """Return a read-only mapping of currently tracked slot -> world_id."""
        with self._lock:
            return {slot: wid for slot, (wid, _) in self._state.items()}

    def next_obs_payload(
        self,
        world_id: str | None,
        slot: str,
        curr_obs: dict[str, Any] | None,
        *,
        force_full: bool = False,
    ) -> dict[str, Any]:
        """Return the next full or delta observation payload for ``slot``."""
        curr_dict = curr_obs if isinstance(curr_obs, dict) else {}
        curr_copy = _safe_deepcopy(curr_dict)
        if not isinstance(curr_copy, dict):
            curr_copy = {}

        effective_wid = (
            world_id.strip()
            if isinstance(world_id, str) and world_id.strip()
            else _extract_world_id(curr_copy)
        )

        with self._lock:
            prev_entry = self._state.get(slot)
            prev_wid: str | None = prev_entry[0] if prev_entry is not None else None
            prev_obs: dict[str, Any] | None = prev_entry[1] if prev_entry is not None else None

            world_changed = (
                prev_entry is not None
                and (prev_wid is not None or effective_wid is not None)
                and prev_wid != effective_wid
            )

            if prev_entry is None or world_changed or force_full:
                self._state[slot] = (effective_wid, _safe_deepcopy(curr_copy))
                payload: dict[str, Any] = {
                    "mode": "full",
                    "world_changed": world_changed,
                    "world_id": effective_wid,
                    "slot": slot,
                    "snapshot": _safe_deepcopy(curr_copy),
                    "is_noop": (not bool(curr_copy)) and (not world_changed),
                }
                if world_changed:
                    payload["prev_world_id"] = prev_wid
                return payload

            delta = compute_obs_delta(
                prev_obs,
                curr_copy,
                vital_threshold=self._vital_threshold,
                position_threshold=self._position_threshold,
            )
            delta["slot"] = slot
            if effective_wid is not None:
                delta["world_id"] = effective_wid
            self._state[slot] = (effective_wid, _safe_deepcopy(curr_copy))
            return delta


__all__ = [
    "CRITICAL_HEALTH_PCT",
    "CRITICAL_HUNGER_PCT",
    "CRITICAL_SANITY_PCT",
    "CRITICAL_TEMP_HIGH",
    "CRITICAL_TEMP_LOW",
    "DEFAULT_POSITION_MOVE_THRESHOLD",
    "DEFAULT_PROMPT_MAX_CHARS",
    "DEFAULT_VITAL_THRESHOLD",
    "SlotDeltaTracker",
    "TIER_CRITICAL",
    "TIER_HIGH",
    "TIER_LOW",
    "TIER_MEDIUM",
    "compact_planning_context",
    "compute_obs_delta",
    "pack_prompt_sections",
    "strip_sensitive_lines",
]
