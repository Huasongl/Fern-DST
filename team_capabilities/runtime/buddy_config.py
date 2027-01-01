"""Portable configuration loader for DST-Buddy.

Reads team_config.json (or DST_BUDDY_CONFIG env var), falling back to built-in
defaults so existing installations keep working with zero extra setup.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import warnings

_LAST_GOOD = {}
_WARNED = set()

BASE = PROJECT_ROOT
CONFIG_ENV = "DST_BUDDY_CONFIG"
VALID_SLOTS = ("buddy1", "buddy2", "buddy3", "buddy4")
SUPPORTED_BACKENDS = ("codex", "claude", "agy", "dsh", "dsh-http", "deepseek", "openai", "mailbox")
PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

DEFAULT_FORAGER_BLOCKED = [
    "give_owner",
    "receive_item",
    "attack",
    "defend_owner",
    "withdraw",
    "deposit",
    "inspect_storage",
    "drop_item",
    "farm_plot",
]

DEFAULT_TRANSPLANTER_BLOCKED = [
    "give_owner",
    "receive_item",
    "withdraw",
    "deposit",
    "inspect_storage",
    "farm_plot",
]

DEFAULT_COMBAT_SCOUT_BLOCKED = [
    "give_owner",
    "receive_item",
    "withdraw",
    "deposit",
    "inspect_storage",
    "farm_plot",
]

DEFAULT_BUDDY3: dict = {
    "name": "阿吉",
    "aliases": ["小吉", "吉哥"],
    "character": "winona",
    "role": "transplanter",
    "backend": {"type": "codex", "model": "gpt-6.3-astra", "effort": "high"},
    "allow_external_handoff": True,
    "restricted_actions": list(DEFAULT_TRANSPLANTER_BLOCKED),
}

DEFAULT_BUDDY4: dict = {
    "name": "小妮",
    "aliases": ["米妮", "小米", "米尼"],
    "character": "wathgrithr",
    "role": "combat_scout",
    "backend": {"type": "agy", "model": "gemini-4-neon-high", "effort": "high"},
    "allow_external_handoff": True,
    "restricted_actions": list(DEFAULT_COMBAT_SCOUT_BLOCKED),
}

DEFAULT_CONFIG: dict = {
    "guide_file": "生存分工.txt",
    "port": 8766,
    "default_backend": {
        "type": "codex",
        "model": None,
        "effort": "high",
        "session_mode": "persistent",
        "command": None,
        "dsh_url": None,
        "api_url": None,
        "api_key_env": "DEEPSEEK_API_KEY",
        "timeout": 120,
    },
    "buddies": {
        "buddy1": {
            "name": "肥鱼",
            "aliases": ["大肥鱼"],
            "character": "wendy",
            "role": "forager",
            "backend": {"type": "agy", "model": "gemini-4-neon-high", "effort": "high"},
            "allow_external_handoff": True,
            "restricted_actions": list(DEFAULT_FORAGER_BLOCKED),
        },
        "buddy2": {
            "name": "小克",
            "aliases": ["小可", "小柯", "小科", "小客", "小课"],
            "character": "wilson",
            "role": "camp_manager",
            "backend": {"type": "codex", "model": "gpt-6.3-astra", "effort": "high"},
            "allow_external_handoff": True,
            "restricted_actions": [],
        },
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def config_path(base: Path | None = None) -> Path:
    env_path = os.environ.get(CONFIG_ENV)
    if env_path:
        return Path(env_path)
    root = Path(base) if base is not None else BASE
    return root / "team_config.json"


def load_config(path: Path | None = None) -> dict:
    target = Path(path) if path is not None else config_path()
    target = target.resolve()
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("expected configuration object")
        if "buddies" in raw and not isinstance(raw["buddies"], dict):
            raise ValueError("expected buddies object")
    except (OSError, ValueError) as exc:
        if target not in _LAST_GOOD:
            if not isinstance(exc, FileNotFoundError):
                raise ValueError(f"无法读取团队配置 {target.name}，已停止加载，未切换默认模型") from exc
            raw = {}
        else:
            if target not in _WARNED:
                warnings.warn(f"{target.name} 读取失败，继续使用上次有效的配置", RuntimeWarning)
                _WARNED.add(target)
            raw = deepcopy(_LAST_GOOD[target])
    else:
        _LAST_GOOD[target] = deepcopy(raw)
        _WARNED.discard(target)
    cfg = _merge(DEFAULT_CONFIG, {k: v for k, v in raw.items() if k != "buddies"})
    # Keep only valid buddy slots; if user explicitly specifies buddies, merge each slot cleanly.
    raw_buddies = raw.get("buddies")
    if isinstance(raw_buddies, dict) and raw_buddies:
        buddies = {}
        for slot, row in raw_buddies.items():
            if slot not in VALID_SLOTS or not isinstance(row, dict):
                continue
            default_row = DEFAULT_CONFIG["buddies"].get(
                slot,
                {
                    "name": slot,
                    "aliases": [],
                    "character": "wilson",
                    "role": "general",
                    "backend": {},
                    "allow_external_handoff": True,
                    "restricted_actions": [],
                },
            )
            entry = _merge(default_row, row)
            # Migrate only the former stock presets, never an operator's custom list.
            preset = {"buddy1": DEFAULT_FORAGER_BLOCKED, "buddy3": DEFAULT_TRANSPLANTER_BLOCKED,
                      "buddy4": DEFAULT_COMBAT_SCOUT_BLOCKED}.get(slot)
            restricted = entry.get("restricted_actions")
            if (preset and isinstance(restricted, list) and all(isinstance(x, str) for x in restricted)
                    and set(restricted) == {*preset, "ignite_tree"}):
                entry["restricted_actions"] = list(preset)
            buddies[slot] = entry
        if buddies:
            cfg["buddies"] = buddies
    return cfg


def _managed_host(row: dict, character: str) -> bool:
    """Require the mod flag and the actual player GUID, not just a matching name."""
    o = row.get("observation") or {}
    b = o.get("buddy") or {}
    return (o.get("host_manager") is True and not row.get("is_self")
            and not o.get("is_self") and b.get("prefab") == character and bool(b.get("guid"))
            and b["guid"] == (o.get("owner") or {}).get("guid"))


def is_wendy_host(row: dict, slot: str) -> bool:
    return slot == "buddy1" and _managed_host(row, "wendy")


def _wendy_capabilities(cfg):
    actor = dict(cfg["buddies"]["buddy1"])
    # Preserve explicit custom policies. Only remove the default forager limits.
    if set(actor.get("restricted_actions") or ()) == set(DEFAULT_FORAGER_BLOCKED):
        actor["restricted_actions"] = ["give_owner", "receive_item", "defend_owner", "farm_plot"]
    return actor


def _owned_peers(members, host_id, expected):
    host = members[host_id]["observation"]["buddy"]
    seen = {host["guid"]}
    for slot, prefab in expected.items():
        row = members[slot] or {}
        obs = row.get("observation") or {}
        actor = obs.get("buddy") or {}
        guid = actor.get("guid")
        if (row.get("is_self") or obs.get("is_self") or obs.get("host_manager")
                or actor.get("prefab") != prefab or not guid or guid in seen
                or (obs.get("owner") or {}).get("guid") != host["guid"]):
            return False
        seen.add(guid)
    return True


def _storage_capabilities(actor, blocked):
    if set(actor.get("restricted_actions") or ()) != set(blocked):
        return actor
    return {**actor, "restricted_actions": [
        action for action in blocked if action not in ("withdraw", "deposit", "inspect_storage")]}


def for_roster(cfg: dict, members: dict) -> dict:
    """Project the actual managed roster without changing other worlds' defaults."""
    if set(members or {}) == set(VALID_SLOTS) and set(VALID_SLOTS) <= set(cfg.get("buddies", {})):
        # Keep planners independent even while one peer is rebinding.
        cfg = {**cfg, "shared_codex_planner": False, "team_strategy": False,
               "local_routines": True, "independent_squad": True}
        if (is_wendy_host(members["buddy1"] or {}, "buddy1")
                or _managed_host(members["buddy2"] or {}, "wickerbottom")):
            roster = dict(cfg["buddies"])
            roster["buddy1"] = _wendy_capabilities(cfg)
            for slot, blocked in (("buddy3",DEFAULT_TRANSPLANTER_BLOCKED), ("buddy4",DEFAULT_COMBAT_SCOUT_BLOCKED)):
                roster[slot] = _storage_capabilities(roster[slot], blocked)
            peer = ((members["buddy2"] or {}).get("observation") or {}).get("buddy") or {}
            if peer.get("prefab") in ("wilson","wickerbottom"):
                roster["buddy2"] = {**roster["buddy2"], "character":peer["prefab"]}
            cfg["buddies"] = roster
        return cfg
    if (set(members or {}) == {"buddy1", "buddy2", "buddy4"}
            and set(members) <= set(cfg.get("buddies") or {})
            and _managed_host(members["buddy2"] or {}, "wickerbottom")
            and _owned_peers(members, "buddy2", {"buddy1": "wendy", "buddy4": "wathgrithr"})):
        # Keep the small-team meat handoff. Four-slot dispatch assumes a transplanter.
        roster = {"buddy1": {**_wendy_capabilities(cfg), "character": "wendy"},
                  "buddy2": {**cfg["buddies"]["buddy2"], "character": "wickerbottom"},
                  "buddy4": {**_storage_capabilities(cfg["buddies"]["buddy4"], DEFAULT_COMBAT_SCOUT_BLOCKED),
                             "character": "wathgrithr"}}
        return {**cfg, "buddies": roster, "shared_codex_planner": False,
                "team_strategy": False, "local_routines": True, "managed_trio": True}
    if set(members or {}) == {"buddy1", "buddy2"} and set(members) <= set(cfg.get("buddies") or {}):
        for host_id, character, peer_id, allowed in (
                ("buddy1", "wendy", "buddy2", ("wilson", "wickerbottom")),
                ("buddy2", "wickerbottom", "buddy1", ("wendy",))):
            if not _managed_host(members[host_id] or {}, character):
                continue
            host = members[host_id]["observation"]["buddy"]
            peer = members[peer_id] or {}
            obs = peer.get("observation") or {}
            actor = obs.get("buddy") or {}
            if (not peer.get("is_self") and not obs.get("is_self") and not obs.get("host_manager")
                    and actor.get("prefab") in allowed and actor.get("guid")
                    and actor["guid"] != host["guid"] and (obs.get("owner") or {}).get("guid") == host["guid"]):
                partner = members["buddy2"]["observation"]["buddy"]["prefab"]
                return {**cfg, "buddies": {
                            "buddy1": {**_wendy_capabilities(cfg), "character": "wendy"},
                            "buddy2": {**cfg["buddies"]["buddy2"], "character": partner}},
                        "shared_codex_planner": False, "team_strategy": False,
                        "duo_wendy": True, "duo_host": host_id}
    if (set(members or {}) != {"buddy1"} or "buddy1" not in cfg.get("buddies", {})
            or not is_wendy_host(members["buddy1"] or {}, "buddy1")):
        return cfg
    actor = _wendy_capabilities(cfg)
    if set(cfg["buddies"]["buddy1"].get("restricted_actions") or ()) == set(DEFAULT_FORAGER_BLOCKED):
        actor["restricted_actions"] = [op for op in actor["restricted_actions"] if op != "farm_plot"]
    actor["role"] = "camp_manager"
    return {**cfg, "buddies": {"buddy1": actor}, "solo_wendy": True}


def buddy_slots(cfg: dict | None = None) -> tuple[str, ...]:
    data = cfg or load_config()
    return tuple(s for s in VALID_SLOTS if s in (data.get("buddies") or {})) or ("buddy1", "buddy2")


def buddy_entry(slot: str, cfg: dict | None = None) -> dict:
    data = cfg or load_config()
    return dict((data.get("buddies") or {}).get(slot) or {})


def buddy_names(cfg: dict | None = None, members: dict | None = None) -> dict[str, str]:
    """Return slot -> display name, preferring live observation.buddy_name when available."""
    data = cfg or load_config()
    out: dict[str, str] = {}
    for slot in buddy_slots(data):
        name = str(buddy_entry(slot, data).get("name") or slot)
        if isinstance(members, dict) and slot in members:
            obs = (members[slot] or {}).get("observation") or {}
            live_name = obs.get("buddy_name") or (obs.get("buddy") or {}).get("name")
            if isinstance(live_name, str) and live_name.strip():
                name = live_name.strip()
        out[slot] = name
    return out


def buddy_name(slot: str, cfg: dict | None = None, members: dict | None = None) -> str:
    return buddy_names(cfg, members).get(slot, slot)


def buddy_aliases(slot: str, cfg: dict | None = None) -> list[str]:
    entry = buddy_entry(slot, cfg)
    names = [str(entry.get("name") or slot)]
    for item in entry.get("aliases") or []:
        if isinstance(item, str) and item.strip() and item.strip() not in names:
            names.append(item.strip())
    return names


def role_of(slot: str, cfg: dict | None = None) -> str:
    default_role = {"buddy2": "camp_manager", "buddy3": "transplanter", "buddy4": "combat_scout"}.get(slot, "forager")
    return str(buddy_entry(slot, cfg).get("role") or default_role)


def camp_manager_slots(cfg: dict | None = None) -> tuple[str, ...]:
    data = cfg or load_config()
    return tuple(s for s in buddy_slots(data) if role_of(s, data) == "camp_manager")


def forager_slots(cfg: dict | None = None) -> tuple[str, ...]:
    data = cfg or load_config()
    return tuple(s for s in buddy_slots(data) if role_of(s, data) == "forager")


def transplanter_slots(cfg: dict | None = None) -> tuple[str, ...]:
    data = cfg or load_config()
    return tuple(s for s in buddy_slots(data) if role_of(s, data) == "transplanter")


def combat_scout_slots(cfg: dict | None = None) -> tuple[str, ...]:
    data = cfg or load_config()
    return tuple(s for s in buddy_slots(data) if role_of(s, data) == "combat_scout")


def backend_for(slot: str, cfg: dict | None = None) -> dict:
    data = cfg or load_config()
    base = dict(data.get("default_backend") or DEFAULT_CONFIG["default_backend"])
    override = buddy_entry(slot, data).get("backend")
    if isinstance(override, str):
        base["type"] = override.strip().lower()
    elif isinstance(override, dict):
        base.update({k: v for k, v in override.items() if v is not None or k in override})
    btype = str(base.get("type") or "codex").strip().lower()
    if btype not in SUPPORTED_BACKENDS:
        raise ValueError(f"Unsupported backend type for {slot}: {btype!r} (supported: {', '.join(SUPPORTED_BACKENDS)})")
    base["type"] = btype
    smode = str(base.get("session_mode") or "persistent").strip().lower()
    if smode not in {"persistent", "ephemeral"}:
        raise ValueError(f"Unsupported session_mode for {slot}: {smode!r} (use persistent or ephemeral)")
    base["session_mode"] = smode
    return base


def backend_signature(spec: dict) -> tuple:
    return (
        spec.get("type"),
        spec.get("model"),
        spec.get("effort"),
        spec.get("session_mode", "persistent"),
        spec.get("command"),
        spec.get("dsh_url"),
        spec.get("api_url"),
        spec.get("api_key_env"),
        spec.get("timeout"),
    )


def guide_path(cfg: dict | None = None, base: Path | None = None) -> Path:
    data = cfg or load_config()
    root = Path(base) if base is not None else BASE
    rel = str(data.get("guide_file") or "生存分工.txt")
    path = Path(rel)
    if not path.is_absolute():
        path = root / path
    return path


def is_valid_provider(name: object) -> bool:
    return isinstance(name, str) and bool(PROVIDER_RE.fullmatch(name.strip().lower()))


def restricted_actions_for(slot: str, cfg: dict | None = None) -> set[str]:
    entry = buddy_entry(slot, cfg)
    raw = entry.get("restricted_actions")
    if isinstance(raw, list):
        return {str(x) for x in raw if isinstance(x, str)}
    return set(DEFAULT_FORAGER_BLOCKED) if role_of(slot, cfg) == "forager" else set()
