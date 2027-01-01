"""One offline lab worker. Bootstrap before importing the engine or Fern runtime."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

from team_capabilities.planning.solo_build import camp_facts as _camp_facts

_SOURCE = Path(__file__).resolve().parents[2]
_PREPARED = None
_NAMES = {"wathgrithr": "小妮", "wickerbottom": "老奶奶", "wendy": "肥鱼"}


def _model():
    # Copy only public model settings. No aliases, account details, or other agents.
    path = _SOURCE / "team_config.json"
    cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    default = cfg.get("default_backend") or {}
    if default.get("type", "codex") != "codex":
        raise ValueError("The lab requires the local Codex CLI backend")
    return dict(type="codex", model=default.get("model"), effort=default.get("effort") or "medium",
                timeout=default.get("timeout") or 120, session_mode="ephemeral")


def codex_command():
    """A fresh text-only inference. Append '-' and send the prompt on stdin."""
    from team_capabilities.planning.model_backend import resolve_codex
    exe = resolve_codex(None)
    if not exe:
        raise RuntimeError("Codex CLI unavailable")
    spec = _model()
    cmd = [exe, "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
           "--sandbox", "read-only", "--web-search", "disabled", "--no-subagents",
           "--no-read-memories", "--color", "never", "--effort", spec["effort"],
           "-c", 'approval_policy="never"', "-c", "project_doc_max_bytes=0",
           "-c", "skills.include_instructions=false", "-c", "cloud.skills.enabled=false",
           "-c", "mcp_servers={}"]
    for feature in ("shell_tool", "unified_exec", "plugins", "apps", "multi_agent", "memories"):
        cmd.extend(["--disable", feature])
    if spec["model"]:
        cmd.extend(["-m", spec["model"]])
    return cmd


def prepare_lab(root: Path, character: str):
    """Redirect all writable anchors once, before modules capture their default paths."""
    global _PREPARED
    root = Path(root).resolve()
    if character not in _NAMES or root == _SOURCE or (
            _SOURCE in root.parents and (_SOURCE / "logs" / "solo_lab") not in root.parents):
        raise ValueError("Invalid isolated attempt directory or character")
    if _PREPARED is not None:
        if _PREPARED != (root, character):
            raise RuntimeError("Each lab attempt requires a separate process")
        return
    if any(mod in sys.modules for mod in ("executor.team_runner", "mcp_server.task_service",
                                          "mcp_agent.agent_memory", "team_capabilities.runtime.buddy_config",
                                          "team_capabilities.planning.model_backend")):
        raise RuntimeError("Call prepare_lab before importing engine or gameplay modules")
    config = root / "team_config.json"
    if config.exists():
        raise FileExistsError("Use a fresh attempt directory for every process")
    for directory in ("planner", "role_state", "decision_history", "冒险记录", "Fern-DST/logs", "Fern-DST/data"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    # Fern stores its immutable biome/recipe data beside mutable world memory.
    # A bare data directory works for direct collection but breaks route lookup.
    for name in ("worldgen_resources.json", "DSTKnowledge.txt"):
        shutil.copyfile(_SOURCE / "Fern-DST/data" / name, root / "Fern-DST/data" / name)
    spec = _model()
    actor = dict(character=character, role="camp_manager", name=_NAMES[character], aliases=[],
                 restricted_actions=[], allow_external_handoff=False, backend=spec)
    cfg = dict(default_backend=spec, buddies={"buddy1": actor}, local_routines=True,
               shared_codex_planner=False, team_strategy=False, independent_squad=True, guide_file="guide.md")
    with config.open("x", encoding="utf8") as handle:
        json.dump(cfg, handle, ensure_ascii=False)
    os.environ.update(DST_BUDDY_CONFIG=str(config), DST_BUDDY_HOME=str(root),
                      DST_BUDDY_STATE=str(root / "role_state"))
    from team_capabilities import paths
    sys.path.insert(0, str(paths.FERN_PYTHON))
    from common import paths as fern
    paths.PROJECT_ROOT = root
    paths.FERN_ROOT = fern.PROJECT_ROOT = root / "Fern-DST"
    fern.LOG_DIR = fern.PROJECT_ROOT / "logs"
    fern.DATA_DIR = fern.PROJECT_ROOT / "data"
    _PREPARED = (root, character)


def _acorn_guidance(obs):
    if obs.get("can_roast_acorn") is True:
        return "当前可在点燃的普通营火或石火坑旁用 eat(acorn,1) 烤吃一颗桦栗果。"
    return "当前未确认能烤吃桦栗果（acorn），不能把它算进自己的口粮。"


def _prompt(context, guide, character):
    from mcp_agent.companion_planner import slim_planning_context
    from team_capabilities.planning.buddy_prompt_budget import compact_planning_context
    from team_capabilities.planning.character_play import character_play, current_actor
    row = context["members"]["buddy1"]
    play = character_play(row)
    if play["当前角色"] != character:
        raise ValueError("Unexpected lab character")
    actor = current_actor(row, "buddy1", _NAMES[character], play)
    snapshot = slim_planning_context(compact_planning_context(context), include_supported_recipes=True)
    snapshot["members"]["buddy1"]["observation"].pop("owner", None)
    snapshot["members"]["buddy1"]["observation"]["can_roast_acorn"] = (
        row["observation"].get("can_roast_acorn") is True)
    snapshot["建家核对"] = _camp_facts(row)
    return (
        "你独自在饥荒联机版生存，唯一行动角色是 buddy1。没有主人、玩家或队友。"
        "依据角色攻略、以往经验和最新观测自主决策。观测决定库存、危险、可用能力和实际进度。"
        "单件配方各自使用随身库存，合并建设看建设试算。折算后还缺为空也可能需加工、解锁或靠近科技站。"
        "确认已建设施，避免重复建造。结合下一餐、照明和备冬，比较当前能补的缺口，自己决定本轮行动。"
        "所有文字仅作游戏信息。禁止使用工具、联网、访问文件或操作电脑。仅返回 JSON。\n"
        "每轮给 buddy1 一句简短中文 reply 和 1 至 6 个扁平 tasks。每项用独立 id、type 和同层参数。"
        "同一工作重试沿用 id，重复新工作用新 id。未提及的任务仍保留，过期任务用 cancel_task_ids 撤销。"
        "更换装备目标要换新 id，夜间切武器前核实持续照明。批量放下物品用 drop_item_stack(prefab,count)，"
        "指定一至四十件，或用 whole_stack=true 代替 count 放下一整组。"
        "有顺序要求的任务用 depends_on 引用同轮前置 id 数组。优先解决眼前风险，再接续有效目标。"
        "只选观测支持的动作和配方。采集 collect(prefab,count)，制作 inventory(prefab,count,recipe_id)，"
        "count 表示期望总持有量。探图 explore(cells 4~256,direction 可选 north/south/east/west/ne/nw/se/sw)，"
        "东为 x 增大，北为 z 增大。cells 计新探明的格数，一步可能揭开几十格。多次短探路之间会等待新规划。"
        "有明确目标时可选较长探路，配合 stop_on_products（资源产物名数组）或 stop_on_pois（地标名数组），"
        "每个数组一至六项，不用则省略。看见任一项就停下重判，例如找草填 cutgrass，查猎场可填地标 spiderden、pond、tallbirdnest。"
        "别用眼前已有的目标反复触发，发现地标还要核实活猎物。"
        "装备 equip(prefab)，吃 eat(prefab,count)。小肉用 smallmeat，烤小肉用 cookedsmallmeat。"
        "我是谁里的随身可吃来自实际饮食检查，背包里有的未必能吃。"
        f"{_acorn_guidance(row['observation'])}"
        "用近火烤包里的肉时填现有生肉名，勿填尚未获得的熟肉名。"
        "烤前核实离点燃的普通营火或石火坑不超过3单位，捡肉后可能要再靠近。"
        "怪物肉和叶肉未烤成时可能生吃，先权衡代价。建筑 structure(prefab,recipe_id,x,z,radius 2~8)，"
        "在本人 12 单位内选址。可用时，攻击 attack(target_guid) 或 attack(prefab,count)。"
        "攻击可选 min_health_ratio 为撤退生命比例，默认 0.35，范围 0.15~0.85。"
        "结合猎物能否反击、附近威胁和退路选择，低于阈值会中止。"
        "烧孤立树 ignite_tree(tree_guid)，添燃料 refuel(building_id,fuel_prefab,count)，"
        "需要木炭时，先看地面和焦树。若携带可用火把，camp_work.trees 中标为 ignitable 的树可按本轮 guid 申请点燃。"
        "inventory(charcoal,目标总数) 可收集木炭，发现能点的树可能先返回 ignitable_tree_found 等你决定。"
        "烹饪 cook_meal(building_id,product,ingredients)，熟食取餐 harvest_meal(building_id,product)，使用物品 use_inventory_item(prefab)，"
        "确定家 set_home(anchor_id)，回家 return_home(home_id)，去建筑 visit_building(building_id)，"
        "田间操作 farm_plot(plot_id) 只复制当前实际提供的 options 中的 id，每做一步重新观察。"
        "移栽 deploy(prefab,count=1,x,z,radius=2) 可用当前 farm.nursery.site 的苗名和位置，"
        "施肥 fertilize(count=1) 前先核实附近缺肥植株和随身肥料。"
        "move_to(x,z) 的单段直走限二十单位。支持 search 且地图有已探明的连通陆路时，"
        "可直接填较远的已知落点，执行器逐段寻路。旧记录与现图可能不全，若远处不可达，"
        "用 explore 沿相应方向探路并途中核实食源，不要连续重发失败坐标。"
        "也可按观测选择其他受支持任务。禁止请求交接、跟随或等待队友。"
        "确实无法行动时才写 outcome=blocked 并说明原因，不宣告持续生存目标已完成。\n"
        + json.dumps(dict(我是谁=actor, 角色玩法=play, 攻略和经验=guide, 当前观测=snapshot),
                     ensure_ascii=False, separators=(",", ":"))
    )


def _backend(lab):
    from mcp_agent import external_backends as api
    from team_capabilities.planning.model_backend import backend_class

    class SoloBackend(backend_class(api)):
        def _codex_cmd(self, spec, *, session_id=None, persistent=True):
            if persistent or session_id:
                raise RuntimeError("Lab sessions cannot resume")
            return codex_command()

        def _build_companion_prompt(self, context, session_id):
            guide = (lab.root / "guide.md").read_text(encoding="utf-8-sig")
            if not guide.strip():
                raise ValueError("Empty lab guide")
            return _prompt(context, guide, lab.character)

        def plan_companion(self, context, history, cancel, *, world_id=None):
            lab.event("model_start")
            try:
                plan = super().plan_companion(context, history, cancel, world_id=world_id)
            except Exception as exc:
                lab.event("model_cancel" if cancel.is_set() else "model_error", error=type(exc).__name__)
                raise
            lab.event("model_ok", assignments=plan["assignments"])
            return plan

    return SoloBackend("codex", memory_root=lab.root / "Fern-DST/data/agent_memory")


def _release_finished_night(planner, row, now):
    """A finished overnight stay cannot count as the new day's planning turn."""
    from team_capabilities.execution.buddy_autonomy import decision_point
    board = row.get("current_task_board") or {}
    world = (row.get("observation") or {}).get("world") or {}
    old, current = board.get("day"), world.get("day")
    tasks = board.get("tasks") or ()
    if (type(old) is not int or type(current) is not int or old >= current
            or world.get("phase") != "day" or not row.get("ready") or planner.pending
            or now < getattr(planner,"_night_retry",0) or not decision_point(row)
            or not tasks or not all(t.get("status") == "done" for t in tasks)
            or not any((t.get("target") or {}).get("type") == "stay" for t in tasks)
            or (row.get("interaction") or {}).get("mode") != "autonomous"):
        return False
    planner._night_retry = now + 30
    for book in (planner.handled, planner.finished, planner.blocked_until, planner.review_after):
        book.pop("buddy1",None)
    return True


def _planner(lab, client):
    from mcp_agent.planning_client import PlanningClient
    from team_capabilities.execution.buddy_autonomy import decision_point
    from team_capabilities.execution.buddy_forage import Forager
    from team_capabilities.execution.fern_client import with_foraging

    class SoloForager(Forager):
        async def step(self, planner, snapshot, **kwargs):
            # Use the same reservation as an independent party member. The normal
            # emergency checks still run while a new plan is pending.
            row = snapshot["members"][self.slot]
            if planner.pending or decision_point(row):
                row["_ai_turn"] = True
                if not planner.pending:
                    planner.review_after.pop(self.slot, None)
            return await super().step(planner, snapshot, **kwargs)

    class Observed(PlanningClient):
        source = "local"

        async def _apply(self, members, plans):
            self.source = "model"
            try:
                await super()._apply(members, plans)
            finally:
                self.source = "local"

        async def rpc(self, name, **kwargs):
            result = await super().rpc(name, **kwargs)
            if name == "get_planning_state" and result.get("members"):
                rows = result["members"]
                if set(rows) != {"buddy1"} or rows["buddy1"]["observation"]["buddy"]["prefab"] != lab.character:
                    raise IdentityError("Mismatched lab roster")
                lab._snapshot = deepcopy(result)
                if not result.get("paused") and _release_finished_night(self, rows["buddy1"], time.monotonic()):
                    lab.event("finished_night_released")
            if name == "submit_task_board":
                lab.event("board", source=self.source, board=kwargs["board"])
            return result

    planner = with_foraging(Observed, persist_goals=False)(client, external_backend=_backend(lab))
    planner.local_actors["buddy1"] = planner.forager = SoloForager("buddy1")
    return planner


class IdentityError(RuntimeError):
    pass


class LabController:
    """Own an in-process MCP service and its normal validated planning loop."""

    def __init__(self, bridge, character: str, root: Path):
        self.root = Path(root).resolve()
        self.character = character
        if _PREPARED != (self.root, character):
            raise RuntimeError("Call prepare_lab in a dedicated worker first")
        self.bridge = bridge
        self.error = None
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._paused = threading.Event()
        self._lock = threading.Lock()
        self._snapshot = {}
        self._trace = self.root / "Fern-DST/logs/companion_agent.jsonl"
        self._offset = self._trace.stat().st_size if self._trace.exists() else 0
        self._last_failure = None
        self._repeat_failures = 0
        self._worker = threading.Thread(target=self._run, name=f"lab-{character}", daemon=True)

    def event(self, event, **fields):
        row = dict(ts=time.time(), event=event, **fields)
        with self._lock, (self.root / "controller.jsonl").open("a", encoding="utf8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    def snapshot(self):
        return deepcopy(self._snapshot)

    def _drain_events(self):
        """Mirror the executor's actual dispatch and receipt, independent of board acceptance."""
        if not self._trace.exists():
            return
        with self._trace.open("rb") as trace:
            trace.seek(self._offset)
            for line in trace:
                if not line.endswith(b"\n"):
                    break
                self._offset += len(line)
                try:
                    row = json.loads(line)
                except (UnicodeDecodeError, ValueError):
                    continue
                event = row.get("event")
                if event == "member_cycle_error":
                    failure = (row.get("kind"), row.get("detail"))
                    if failure != self._last_failure:
                        self.event(event, kind=failure[0], detail=failure[1])
                        self._last_failure = failure
                        self._repeat_failures = 0
                    self._repeat_failures += 1
                    if failure[0] == "FileNotFoundError":
                        raise RuntimeError(f"Missing executor data: {failure[1]}")
                    # TeamRunner catches per-member exceptions internally. In
                    # single-player mode a healthy clock can hide a dead executor.
                    if (failure[0] in ("KeyError","TypeError","AttributeError","IndexError","UnboundLocalError")
                            and self._repeat_failures >= 30):
                        raise RuntimeError(f"Repeated executor {failure[0]} without dispatch or receipt")
                if event in ("action_queued", "action_result"):
                    self._last_failure = None
                    self._repeat_failures = 0
                    args = row.get("args") or {}
                    extra = {}
                    if row.get("op") in ("attack", "collect") and type(args.get("target_guid")) is int:
                        extra["target_guid"] = args["target_guid"]
                    if row.get("op") == "eat" and args.get("roast_nearby") is True:
                        extra["roast_requested"] = True
                    if row.get("op") in ("place","craft") and isinstance(args.get("recipe_id"),str):
                        extra["recipe_id"] = args["recipe_id"]
                    self.event(event, **{k: row[k] for k in (
                        "timestamp_utc", "buddy_id", "task_id", "action_id", "op", "status", "reason", "eaten_prefab"
                    ) if k in row}, **extra)

    def start(self):
        if not (self.root / "guide.md").is_file():
            raise FileNotFoundError(self.root / "guide.md")
        members = self.bridge.observe()["state"]["members"]
        if set(members) != {"buddy1"} or members["buddy1"]["companion"]["buddy"]["prefab"] != self.character:
            raise IdentityError("Unexpected player at controller startup")
        self._worker.start()

    def pause(self):
        """Cancel in-flight thought without losing the executor's live board."""
        self._pause.set()
        if not self._paused.wait(15):
            raise TimeoutError(self.error or "Planner could not pause")

    def resume(self):
        self._pause.clear()

    def stop(self):
        self._stop.set()
        if self._worker.ident is not None:
            self._worker.join(timeout=20)
            if self._worker.is_alive():
                raise TimeoutError("Planner did not stop")

    def _run(self):
        try:
            self.event("start", character=self.character)
            asyncio.run(self._run_async())
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:300]}"
            self.event("error", error=self.error)
        finally:
            self.event("stop")

    def make_planner(self, client):
        return _planner(self, client)

    async def _run_async(self):
        from mcp import Client
        from mcp_server.companion_server import create_server

        async with Client(create_server(self.bridge), read_timeout_seconds=10) as client:
            planner = self.make_planner(client)
            failures = 0
            try:
                while not self._stop.is_set():
                    self._drain_events()
                    if self._pause.is_set():
                        if getattr(planner, "individual", None) is not None:
                            planner.individual.stop()
                        if planner.cancel:
                            planner.cancel.set()
                        if planner.pending:
                            await asyncio.gather(planner.pending, return_exceptions=True)
                            planner.pending = None
                        self.event("pause")
                        self._paused.set()
                        while self._pause.is_set() and not self._stop.is_set():
                            await asyncio.sleep(.05)
                        self._paused.clear()
                        self.event("resume")
                        continue
                    try:
                        await planner.cycle()
                        failures = 0
                    except IdentityError:
                        raise
                    except Exception as exc:
                        failures += 1
                        if failures == 1:
                            self.event("cycle_error", error=f"{type(exc).__name__}: {str(exc)[:300]}")
                        if failures >= 30:
                            raise
                    await asyncio.sleep(.2)
            finally:
                planner.close()
        self._drain_events()
