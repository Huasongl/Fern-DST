"""Read-only per-world acceptance report generator for DST-Buddy (P2).

Reads local decision_history/decisions.sqlite3 (SQLite mode=ro) and team_config.json
without modifying any runtime state, blocking the game loop, or exposing secrets.
"""
from __future__ import annotations
from team_capabilities.paths import PROJECT_ROOT

import argparse
from datetime import datetime
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

from team_capabilities.runtime.buddy_config import VALID_SLOTS, backend_for, buddy_name, buddy_slots, load_config

HERE = PROJECT_ROOT
DEFAULT_RUNTIME = Path(
    os.environ.get("DST_BUDDY_HOME")
    or (Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Fern-DST-Team")
)

# Known permanent place recipes in jev_companion_actions.lua. A successful
# campfire/coldfire, or an unrecognised recipe, cannot establish this milestone.
PERMANENT = frozenset({
    "firepit", "coldfirepit", "treasurechest", "dragonflychest", "cookpot",
    "researchlab", "researchlab2", "researchlab3", "researchlab4", "meatrack",
    "lightning_rod", "firesuppressor", "icebox", "tent", "siestahut",
})


def _code(value: Any) -> str:
    """Keep protocol codes, never arbitrary messages or exception text."""
    if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}(?::[a-z][a-z0-9_]{0,63})?", value):
        return value
    return "unknown"


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        return {}


def _open_ro(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=1)


def list_worlds(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = _open_ro(db_path)
    try:
        rows = conn.execute(
            """
            SELECT world, COUNT(*) AS cnt, MIN(utc) AS first_utc, MAX(utc) AS last_utc
            FROM events
            WHERE world IS NOT NULL AND world != '' AND world != 'unassigned'
            GROUP BY world
            ORDER BY MAX(id) DESC
            """
        ).fetchall()
        return [
            {"world": w, "events": int(cnt), "first_utc": first_u, "last_utc": last_u}
            for w, cnt, first_u, last_u in rows
            if isinstance(w, str) and re.fullmatch("[0-9a-f]{16}", w)
        ]
    finally:
        conn.close()


def _receipt(row_id: int, utc: str, actor: str, task: str | None, op: str | None, reason: str | None) -> dict[str, Any]:
    return {
        "event_id": row_id,
        "utc": utc,
        "actor": actor,
        "task": task if task and _code(task) != "unknown" else None,
        "op": op,
        "reason": reason,
    }


def build_report(
    db_path: Path,
    *,
    world: str | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a structured per-world acceptance report from decisions.sqlite3."""
    conf = cfg if cfg is not None else load_config()
    slots = buddy_slots(conf)
    if not db_path.is_file():
        raise FileNotFoundError("Decision history database not found")

    worlds = list_worlds(db_path)
    if world is None:
        if not worlds:
            raise ValueError("No world records found in decision history database")
        world = worlds[0]["world"]
    if not re.fullmatch("[0-9a-f]{16}", world):
        raise ValueError("Expected a 16-hex world hash")

    conn = _open_ro(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, utc, actor, kind, task, action, detail
            FROM events
            WHERE world = ?
            ORDER BY julianday(utc), id
            """,
            (world,),
        ).fetchall()
    finally:
        conn.close()

    # Backfill op names from action_queued for action_result rows lacking op.
    queued_ops: dict[tuple[str, str], dict[str, Any]] = {}
    seen_results: set[tuple[str, str, str]] = set()

    milestones: dict[str, dict[str, Any] | None] = {
        "first_meal": None,
        "first_structure": None,
        "first_pot_started": None,
        "first_pot_harvested": None,
        "first_farm_harvest": None,
        "first_farm_resow": None,
    }
    first_meal_by_actor: dict[str, dict[str, Any] | None] = {s: None for s in slots}
    first_home_by_actor = dict.fromkeys(slots)
    first_pot_load = None
    anchors, pot_ids, inventory = {}, [], {}
    meal_check = None
    meal_in_inventory = None

    def object_id(args, field):
        value = args.get(field)
        return value if isinstance(value,str) and re.fullmatch(r"building:[0-9]{1,20}",value) else None

    def within(t1,t2):
        try:
            return 0 <= (datetime.fromisoformat(t2)-datetime.fromisoformat(t1)).total_seconds() <= 12
        except (ValueError,TypeError):
            return False
    harvested_by = set()
    observed_dead = False
    per_actor: dict[str, dict[str, Any]] = {}

    def _actor_bucket(slot: str) -> dict[str, Any]:
        b = per_actor.get(slot)
        if b is None:
            b = per_actor[slot] = {
                "name": buddy_name(slot, conf),
                "backend": {
                    k: v
                    for k, v in (backend_for(slot, conf) if slot in slots else {"type": "unknown"}).items()
                    if k in ("type", "model", "effort")
                },
                "deaths": 0,
                "revives": 0,
                "longest_empty_search": 0,
                "_cur_empty_search": 0,
                "_prev_dead": None,
                "_prev_inv": None,
                "op_counts": {},
                "deferred_reasons": Counter(),
                "failure_reasons": Counter(),
                "last_completed": None,
                "latest_vitals": None,
                "latest_inventory": {},
            }
        return b

    first_utc = rows[0][1] if rows else None
    last_utc = rows[-1][1] if rows else None

    for row_id, utc, actor, kind, task, action_id, raw_detail in rows:
        if actor not in VALID_SLOTS:
            continue
        detail = _loads(raw_detail)
        bucket = _actor_bucket(actor)

        if kind == "observed_board":
            dead = detail.get("dead")
            prev_dead = bucket["_prev_dead"]
            if prev_dead is False and dead is True:
                bucket["deaths"] += 1
            elif prev_dead is True and dead is False:
                bucket["revives"] += 1
            if isinstance(dead, bool):
                bucket["_prev_dead"] = dead
                observed_dead |= dead

            inv = detail.get("inventory")
            if inv == []:
                inv = {}
            if isinstance(inv, dict):
                inv = {k: v for k, v in inv.items() if _code(k) != "unknown" and type(v) is int}
                if meal_check and meal_check[0]==actor:
                    _,product,previous,when=meal_check
                    if within(when,utc) and not dead and inv.get(product,0)>previous:
                        meal_in_inventory=True
                    meal_check=None
                inventory[actor]=(utc,inv)
                prev_inv = bucket["_prev_inv"]
                if isinstance(prev_inv, dict):
                    gained = any(int(v) > int(prev_inv.get(k, 0)) for k, v in inv.items() if isinstance(v, int))
                    if gained:
                        bucket["_cur_empty_search"] = 0
                bucket["_prev_inv"] = dict(inv)
                bucket["latest_inventory"] = dict(inv)

            vitals = {
                k: detail[k]
                for k in ("health", "health_max", "hunger", "hunger_max", "sanity", "sanity_max", "temperature", "dead")
                if isinstance(detail.get(k), (bool, int, float))
            }
            if vitals:
                bucket["latest_vitals"] = vitals
            continue

        if kind == "action_queued":
            if meal_check and (actor==meal_check[0] or detail.get("op")=="give_buddy"):
                meal_check=None
            if action_id:
                queued_ops[(actor, action_id)] = {
                    "op": detail.get("op"),
                    "args": detail.get("args") if isinstance(detail.get("args"), dict) else {},
                    "utc": utc,
                    "before": inventory.get(actor) if detail.get("op")=="harvest_meal" else None,
                    "task": task,
                }
            continue

        if kind == "task_deferred":
            reason = _code(detail.get("reason") or "deferred")
            bucket["deferred_reasons"][reason] += 1
            continue

        if kind == "action_result":
            status = str(detail.get("status") or "unknown")
            dedupe_key = (actor, str(action_id or row_id), status)
            if action_id and dedupe_key in seen_results:
                continue
            seen_results.add(dedupe_key)

            qinfo = queued_ops.get((actor, action_id), {}) if action_id else {}
            op = _code(detail.get("op") or qinfo.get("op"))
            reason = _code(detail.get("reason"))
            args = qinfo.get("args", {})

            op_stat = bucket["op_counts"].setdefault(op, {"completed": 0, "failed": 0, "interrupted": 0})
            if status in op_stat:
                op_stat[status] += 1

            if status == "failed":
                bucket["failure_reasons"][f"{op}:{reason or 'failed'}"] += 1

            # Track empty search streaks conservatively.
            if op == "search":
                if ((status == "failed" and reason in {"not_found", "frontier_exhausted", "no_safe_frontier"})
                        or (status == "completed" and reason in {"search_leg_arrived", "search_leg_timeout"}
                            and args.get("products"))):
                    bucket["_cur_empty_search"] += 1
                    bucket["longest_empty_search"] = max(
                        bucket["longest_empty_search"], bucket["_cur_empty_search"]
                    )
                elif status == "completed" and reason == "resource_found":
                    bucket["_cur_empty_search"] = 0
            elif op in {"collect", "work", "eat", "farm_plot"} and status == "completed":
                bucket["_cur_empty_search"] = 0

            if status == "completed":
                rec = _receipt(row_id, utc, actor, task, op, reason)
                bucket["last_completed"] = rec

                # team_runner results carry no op. Require the matching queued
                # action and a native success reason, never the planned target.
                if op != qinfo.get("op") or (task and qinfo.get("task") and task != qinfo["task"]):
                    continue
                if op == "eat" and reason == "food_eaten":
                    if milestones["first_meal"] is None:
                        milestones["first_meal"] = rec
                    if actor in first_meal_by_actor and first_meal_by_actor[actor] is None:
                        first_meal_by_actor[actor] = rec
                if op == "place" and reason == "new_structure_observed":
                    recipe = args.get("recipe_id")
                    if milestones["first_structure"] is None and _code(recipe) in PERMANENT:
                        milestones["first_structure"] = {**rec, "recipe_id": recipe}
                if op == "set_home" and reason == "home_set" and not first_home_by_actor.get(actor):
                    first_home_by_actor[actor] = rec
                    anchors[actor]=object_id(args,"anchor_id")
                if op == "cook_load" and reason == "one_item_transferred" and first_pot_load is None:
                    first_pot_load = rec
                    pot_ids.append(("load",object_id(args,"building_id")))
                if op == "start_meal" and reason == "pot_started":
                    if milestones["first_pot_started"] is None:
                        milestones["first_pot_started"] = rec
                        pot_ids.append(("start",object_id(args,"building_id")))
                # Harvest(a) succeeded, but Lua does not check the inventory
                # delta. Support both old bare and current :product receipts.
                if op == "harvest_meal" and reason.partition(":")[0] == "meal_harvested":
                    if milestones["first_pot_harvested"] is None:
                        milestones["first_pot_harvested"] = rec
                        pot_ids.append(("harvest",object_id(args,"building_id")))
                        product=args.get("product")
                        before=qinfo.get("before")
                        if (before and isinstance(product,str) and re.fullmatch(r"[a-z0-9_]{1,48}",product)
                                and reason in ("meal_harvested","meal_harvested:"+product)
                                and within(before[0],qinfo.get("utc")) and within(qinfo.get("utc"),utc)):
                            meal_check=(actor,product,before[1].get(product,0),utc)
                if op == "farm_plot" and reason == "produce_in_inventory":
                    harvested_by.add(actor)
                    if milestones["first_farm_harvest"] is None:
                        milestones["first_farm_harvest"] = rec
                if (
                    actor in harvested_by
                    and op == "farm_plot" and reason == "sown"
                    and milestones["first_farm_resow"] is None
                ):
                    milestones["first_farm_resow"] = rec

    total_deaths = sum(b["deaths"] for b in per_actor.values())
    total_revives = sum(b["revives"] for b in per_actor.values())
    longest_empty = max((b["longest_empty_search"] for b in per_actor.values()), default=0)
    classification = "unknown"
    if observed_dead:
        classification = "recovery_verification"
    elif any(b["_prev_dead"] is False for b in per_actor.values()):
        classification = "zero_death_candidate"

    # Strip private working keys and convert Counters.
    clean_actors: dict[str, dict[str, Any]] = {}
    for slot, b in sorted(per_actor.items()):
        clean_actors[slot] = {
            "name": b["name"],
            "backend": b["backend"],
            "deaths": b["deaths"],
            "revives": b["revives"],
            "longest_empty_search": b["longest_empty_search"],
            "op_counts": b["op_counts"],
            "top_failures": b["failure_reasons"].most_common(5),
            "top_deferred": b["deferred_reasons"].most_common(5),
            "last_completed": b["last_completed"],
            "latest_vitals": b["latest_vitals"],
            "latest_inventory": b["latest_inventory"],
        }

    unmet_milestones = [k for k, v in milestones.items() if v is None]
    return {
        "world": world,
        "event_count": len(rows),
        "first_utc": first_utc,
        "last_utc": last_utc,
        "classification": classification,
        "total_deaths": total_deaths,
        "total_revives": total_revives,
        "longest_empty_search": longest_empty,
        "milestones": milestones,
        "first_meal_by_actor": first_meal_by_actor,
        "first_home_by_actor": first_home_by_actor,
        "first_pot_load": first_pot_load,
        "same_pot": (len({uid for _,uid in pot_ids})==1 if
                     [op for op,_ in pot_ids]==["load","start","harvest"] and all(uid for _,uid in pot_ids) else None),
        "same_home_anchor": (len({anchors[s] for s in slots})==1 if len(slots)>=2 and all(anchors.get(s) for s in slots) else None),
        "meal_in_inventory": meal_in_inventory,
        "same_plot": None,
        "unmet_milestones": unmet_milestones,
        "actors": clean_actors,
    }


def format_markdown(report: dict[str, Any]) -> str:
    cls_label = {
        "recovery_verification": "恢复验证（曾观测到死亡状态，不计入零死亡通过）",
        "zero_death_candidate": "零死亡候选（本局未观测到阵亡/复活）",
    }.get(report["classification"], "未知（缺少生死状态观测）")
    lines = [
        f"# 每局验收报告 · 世界 `{report['world']}`",
        "",
        f"- **统计窗口 (UTC)**：{report['first_utc'] or '未知'} ～ {report['last_utc'] or '未知'}（共 {report['event_count']} 条事件）",
        f"- **验收归类**：{cls_label}",
        f"- **阵亡 / 复活总计**：{report['total_deaths']} / {report['total_revives']}",
        f"- **最长连续空搜**：{report['longest_empty_search']} 次",
        "",
        "## 关键里程碑",
        "",
        "| 里程碑 | 状态 | 触发角色 | 证据回执 (UTC / op / reason) |",
        "|---|---|---|---|",
    ]
    labels = {
        "first_meal": "首餐入肚",
        "first_structure": "首个常驻建筑",
        "first_pot_started": "第一锅开煮",
        "first_pot_harvested": "首次成功取餐",
        "first_farm_harvest": "首次农田收获入包",
        "first_farm_resow": "收获后首次复种",
    }
    evidence = [("首次向锅中装入食材", report.get("first_pot_load"))]
    evidence.extend((title, report["milestones"].get(key)) for key, title in labels.items())
    for slot, meal in report["first_meal_by_actor"].items():
        evidence.append((f"{slot} 首餐", meal))
        evidence.append((f"{slot} 设家", report.get("first_home_by_actor", {}).get(slot)))
    for title, rec in evidence:
        if rec:
            if rec.get("recipe_id"):
                title += f" ({rec['recipe_id']})"
            lines.append(
                f"| {title} | 已达成 | `{rec['actor']}` | {rec['utc']} / `{rec['op']}` / `{rec['reason'] or '-'}` |"
            )
        else:
            lines.append(f"| {title} | 未知 | - | 缺少可核实的回执 |")

    verdict={None:"未知",True:"是",False:"否"}
    lines.extend(["", f"首次装料、开煮和取餐是否同锅为{verdict[report.get('same_pot')]}。"
                  f"取餐后是否观测到同名成品增加为{verdict[report.get('meal_in_inventory')]}。"
                  f"两人首次设家是否同一锚点为{verdict[report.get('same_home_anchor')]}。",
                  "复种只表示同一伙伴收获后再次播种。是否同一地块、作物是否自然成熟均未知。"])

    lines.extend(["", "## 各伙伴状态与回执统计", ""])
    for slot, a in report["actors"].items():
        be = a["backend"]
        be_str = f"{be.get('type')} ({be.get('model') or 'default'} / {be.get('effort') or 'default'})"
        lines.append(f"### {a['name']} (`{slot}`) · {be_str}")
        lines.append(
            f"- 阵亡/复活：{a['deaths']} / {a['revives']} · 最长连续空搜：{a['longest_empty_search']}"
        )
        if a["latest_vitals"]:
            v = a["latest_vitals"]
            lines.append(
                f"- 最新三值：血 {v.get('health')}/{v.get('health_max')} · "
                f"饱食 {v.get('hunger')}/{v.get('hunger_max')} · "
                f"理智 {v.get('sanity')}/{v.get('sanity_max')} · "
                f"体温 {v.get('temperature')}"
            )
        if a["latest_inventory"]:
            inv_str = ", ".join(f"{k}×{v}" for k, v in sorted(a["latest_inventory"].items()))
            lines.append(f"- 最新背包：{inv_str}")
        if a["last_completed"]:
            lc = a["last_completed"]
            lines.append(
                f"- 最后一次成功回执：{lc['utc']} · `{lc['op']}` (`{lc['task'] or '-'}` / `{lc['reason'] or '-'}`)"
            )
        else:
            lines.append("- 最后一次成功回执：无")
        if a["top_failures"]:
            fail_str = "；".join(f"`{k}` ×{v}" for k, v in a["top_failures"])
            lines.append(f"- 主要失败卡点：{fail_str}")
        if a["top_deferred"]:
            def_str = "；".join(f"`{k}` ×{v}" for k, v in a["top_deferred"])
            lines.append(f"- 暂缓原因：{def_str}")
        if a["op_counts"]:
            lines.extend(["", "| 动作 | 完成 | 失败 | 中断 |", "|---|---:|---:|---:|"])
            for op, st in sorted(a["op_counts"].items()):
                lines.append(f"| `{op}` | {st['completed']} | {st['failed']} | {st['interrupted']} |")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_RUNTIME / "decision_history" / "decisions.sqlite3",
        help="Path to read-only decisions.sqlite3",
    )
    p.add_argument("--world", help="Specific 16-hex world hash (default: latest)")
    p.add_argument("--list-worlds", action="store_true", help="List recorded worlds and exit")
    p.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    args = p.parse_args(argv)

    if args.list_worlds:
        print(json.dumps(list_worlds(args.db), ensure_ascii=False, indent=2))
        return 0
    rep = build_report(args.db, world=args.world)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
