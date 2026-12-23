"""Short-lived, per-world reservations. No file I/O or planner calls."""
import math
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Lease:
    actor: str
    product: str
    x: float
    z: float
    quantity: int
    until: float
    guid: int | None = None

    def covers(self, x, z):
        # A pond is a single point, whereas a patch can contain many pickups.
        return math.hypot(x - self.x, z - self.z) <= (2 if self.product == "pond" else 12)


class AreaReservations:
    """One destination per actor/product. Use the shared clock even during replans."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.world_id = None
        self._leases = {}

    def reset(self, world_id):
        if world_id != self.world_id:
            self.world_id = world_id
            self._leases.clear()

    def active(self):
        now = self.clock()
        for k, lease in list(self._leases.items()):
            if lease.until <= now:
                del self._leases[k]
        return tuple(self._leases.values())

    def reserved(self, product, x, z, *, exclude=None):
        return sum(r.quantity for r in self.active()
                   if r.actor != exclude and r.product == product and r.covers(x, z))

    def available(self, actor, product, x, z, *, capacity=1):
        return max(0, capacity - self.reserved(product, x, z, exclude=actor))

    def reserve(self, actor, product, x, z, *, quantity=1, capacity=1, ttl=15.0, guid=None):
        if (not self.world_id or not actor or not product or type(quantity) is not int
                or quantity < 1 or type(capacity) is not int
                or not all(type(n) in (float, int) and math.isfinite(n) for n in (x, z, ttl))
                or ttl <= 0 or self.available(actor, product, x, z, capacity=capacity) < quantity):
            return False
        # Rocks can yield several products. Do not reserve a single live GUID
        # twice, even for different products or across a region boundary.
        if guid is not None and any(r.actor != actor and r.guid == guid for r in self.active()):
            return False
        self._leases[actor, product] = Lease(actor, product, x, z, quantity, self.clock() + ttl, guid)
        return True

    def release(self, actor, product=None):
        for key in list(self._leases):
            if key[0] == actor and (product is None or key[1] == product):
                del self._leases[key]
