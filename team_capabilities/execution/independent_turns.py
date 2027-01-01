"""Do not hold an independent actor's next turn behind another CLI call."""
import asyncio
from dataclasses import dataclass
import threading
import time


@dataclass
class Turn:
    generation: tuple
    marker: tuple
    cancel: threading.Event
    future: asyncio.Task
    burn: tuple | None


def generation(row):
    o = row.get("observation") or {}
    return ((o.get("world") or {}).get("world_id"), o.get("token"),
            (o.get("buddy") or {}).get("guid"), row.get("intent_version"), row.get("version"))


class IndependentTurns:
    def __init__(self):
        self.active = {}
        self.retry = {}

    def stop(self):
        for turn in self.active.values():
            turn.cancel.set()
            if turn.future.done() and not turn.future.cancelled():
                turn.future.exception()
            else:
                turn.future.cancel()
        self.active.clear()
        self.retry.clear()

    async def dispatch(self, client, snapshot, requested):
        members = snapshot["members"]
        now = time.monotonic()
        # A fresh snapshot after applying a board matters for gifts, stock
        # reservations and player control. Commit at most one result per tick.
        for slot, turn in list(self.active.items()):
            row = members.get(slot) or {}
            if (generation(row) != turn.generation or not row.get("ready")
                    or (turn.burn and turn.burn != row.get("_burn_window"))
                    or not (row.get("interaction") or {}).get("enabled")
                    or ((row.get("observation") or {}).get("buddy") or {}).get("dead")):
                turn.cancel.set()
            if not turn.future.done():
                continue
            del self.active[slot]
            if turn.future.cancelled():
                continue
            if turn.cancel.is_set():
                turn.future.exception()
                continue
            try:
                _, _, plans = turn.future.result()
                if set(plans) != {slot}:
                    raise ValueError("wrong actor in single-actor response")
                client.versions = {slot: row["version"]}
                client.request_markers = {slot: turn.marker}
                await client._apply(members, plans)
            except Exception as exc:
                self.retry[slot] = (turn.generation, now + 5)
                if getattr(exc, "http_status", None) == 402:
                    client.finished[slot] = row["intent_version"]
                raise
            finally:
                client.versions = {}
                client.request_markers = {}
            return
        for slot in requested:
            if slot in self.active:
                continue
            row = members[slot]
            key = generation(row)
            last, until = self.retry.get(slot, (None, 0))
            if last == key and now < until:
                continue
            self.retry.pop(slot, None)
            client.blocked_until.pop(slot, None)
            marker = client.marker(row)
            cancel = threading.Event()
            if row.get("_burn_window"):
                client.burn_reviews[slot] = (row.get("intent_version"), row["_burn_window"][0])
            future = asyncio.create_task(asyncio.to_thread(client.plan, snapshot, [slot], cancel))
            self.active[slot] = Turn(key, marker, cancel, future, row.get("_burn_window"))
            client.review_after[slot] = (marker[0], now + 40)
            client.camp.goals.reviewed(slot)
