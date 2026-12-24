"""Minecart ile dinleme yerlesimi: muzik rayin yaninda zaman cizgisi gibi akar.

Minecart tam guclu raylarda saniyede 8 blok (redstone tick'i basina 0.8 blok)
gider. Rayin iki yaninda redstone govdeleri vardir; govdedeki tekrarlayici
gecikmeleri sinyali minecart ile ayni hizda ilerletir. Her nota ani, sinyalin
o anda minecart'in yanindaki dokunma noktasindan disari uzanan bir dala
yerlesir; ayni dal araya tekrarlayicilar koyarak art arda birkac ani tasiyabilir.
Saga (guney) melodi/eslik, sola (kuzey) bas/ritim konur; Minecraft sesleri
konumsal oldugu icin bu gercek bir stereo etkisi verir. Sarkida soylenen bir
melodi (vokal) varsa o minecart'a en yakin sag govdeyi tek basina alir; melodi
ve eslik uzaktaki sag govdeye gecer. Ses uzakla azaldigi icin vokal miksin
onunde kalir.

Oyuncu minecart'a biner ve yanindaki dugmeye basar: dugme hem kalkis rayini
hem de butun govdeleri ayni anda baslatir.
"""
import math

from .circuit import Circuit
from .instruments import CUSTOM, STONE, blk

Y_INST, Y_BASE, Y_TOP = -60, -59, -58
Y_RAIL = Y_TOP + 3
CART_SPEED = 0.8          # blocks per redstone tick on fully powered rails
CART_LAG = 2.0            # redstone ticks lost while the cart accelerates
X_TRUNK = 4               # first trunk repeater
BRANCH_MAX = 12           # cells from trunk to branch end
MAX_DELAY = 16            # longest delay a branch may add before its first notes
MAX_BEHIND = 24           # ticks a note may play after its tap's signal passed
NEAR_BEHIND = 10          # preferred limit (8 blocks behind the rider)
NOTES_PER_EVENT = 12
NEAR_Z, FAR_Z = 2, 17
RIGHT_LANES = ("vokal", "melodi", "eslik")


def cart_x(t):
    return max(0.0, (t - CART_LAG) * CART_SPEED)


class Trunk:
    def __init__(self, z):
        self.z = z
        self.side = 1 if z > 0 else -1
        self.taps = []          # [(x, time)]
        self.last_branch_x = -999
        self.branches = []


class Branch:
    def __init__(self, trunk, x, tap_time):
        self.trunk = trunk
        self.x = x
        self.tap_time = tap_time
        self.cur = tap_time      # time of the signal at the branch's growing end
        self.u = 1               # next free cell index along the branch
        self.items = []          # ("rep", u, delay) / ("dust", u) / ("note", u, side, inst, note, t)

    def cost(self, t, n_notes):
        """Cells needed to append an event at time t with n notes (None = impossible)."""
        d = t - self.cur
        if d < 0 or (d == 0 and self.items):
            return None
        reps = math.ceil(d / 4.0) if d > 0 else 0
        pad = 1 if (not self.items and reps == 0) else 0   # keep notes off the trunk
        k = max(1, math.ceil(n_notes / 2.0))
        return reps + pad + (2 * k - 1)

    def append(self, t, notes):
        d = t - self.cur
        while d > 0:
            r = min(4, d)
            self.items.append(("rep", self.u, r))
            self.u += 1
            d -= r
        if not self.items:
            self.items.append(("dust", self.u))
            self.u += 1
        k = max(1, math.ceil(len(notes) / 2.0))
        for j in range(2 * k - 1):
            self.items.append(("dust", self.u + j))
        for j, (inst, note) in enumerate(notes):
            self.items.append(("note", self.u + 2 * (j // 2), 1 if j % 2 == 0 else -1, inst, note, t))
        self.u += 2 * k - 1
        self.cur = t


def _chunks(notes, size):
    return [notes[i:i + size] for i in range(0, len(notes), size)] or [[]]


def build_cart(steps):
    """steps: [(tick, [Hit])] from the arranger. Returns a simulated-ready Circuit."""
    c = Circuit()
    # ---- start station: stopper, launch rail, button, feed staircase ----
    c.blocks[(-1, Y_RAIL, 0)] = STONE                    # cart is pushed away from this
    c.blocks[(0, Y_RAIL - 1, 0)] = STONE
    c.blocks[(0, Y_RAIL, 0)] = blk("powered_rail", powered="false", shape="east_west", waterlogged="false")
    c.blocks[(1, Y_RAIL - 1, 0)] = STONE
    c.blocks[(1, Y_RAIL, 0)] = blk("rail", shape="east_west", waterlogged="false")
    c.blocks[(0, Y_RAIL, 1)] = STONE                     # button block, powers the launch rail
    c.blocks[(0, Y_RAIL + 1, 1)] = blk("stone_button", face="floor", facing="west", powered="false")
    c.button = (0, Y_RAIL + 1, 1)
    c.button_attached = (0, Y_RAIL, 1)
    for x in range(-3, 2):
        for z in (-1, -2):
            c.blocks[(x, Y_RAIL - 1, z)] = STONE          # boarding platform
    c.spawn = (0, Y_RAIL, -1)
    # staircase from the button block down to trunk level
    stair = [(0, Y_RAIL, 2), (0, Y_RAIL - 1, 3), (0, Y_RAIL - 2, 4), (0, Y_TOP, 5), (-1, Y_TOP, 5)]
    for p in stair:
        c.add_dust(p)
    # ---- feed bus along x = -2, from z = 5 toward both ends ----
    trunks = [Trunk(NEAR_Z), Trunk(-NEAR_Z), Trunk(FAR_Z), Trunk(-FAR_Z)]
    entry_time = {}
    c.add_dust((-2, Y_TOP, 5))
    level_at_junction = 15 - len(stair) - 1
    for direction in (1, -1):
        end = FAR_Z if direction > 0 else -FAR_Z
        t, run = 0, 15 - level_at_junction
        z = 5 + direction
        facing = "north" if direction > 0 else "south"
        targets = {tr.z for tr in trunks}
        while (z <= end) if direction > 0 else (z >= end):
            if run >= 8 and z not in targets and (z - direction) not in targets:
                c.add_repeater((-2, Y_TOP, z), facing, 1)
                t += 1
                run = 0
            else:
                c.add_dust((-2, Y_TOP, z))
                run += 1
                if z in targets:
                    entry_time[z] = t
            z += direction
    for tr in trunks:
        for x in range(-1, X_TRUNK):
            c.add_dust((x, Y_TOP, tr.z))
        # Trunk timing: repeater + dust pairs whose delays keep the signal
        # level with the minecart.
        t = entry_time[tr.z]
        tr.t0 = t
        tr.cells = []
    span_ticks = (steps[-1][0] if steps else 0) + 40
    t_zero = None

    def extend(tr, until_time):
        while not tr.taps or tr.taps[-1][1] < until_time:
            i = len(tr.taps)
            xr = X_TRUNK + 2 * i
            xd = xr + 1
            prev = tr.taps[-1][1] if tr.taps else tr.t0
            target = xd / CART_SPEED + CART_LAG
            d = max(1, min(4, int(round(target - prev))))
            tr.cells.append((xr, d))
            tr.taps.append((xd, prev + d))

    for tr in trunks:
        extend(tr, 0)
    t_zero = max(tr.taps[0][1] for tr in trunks[:2]) + 1

    # ---- schedule events onto branches ----
    has_lead = any(h.lane == "vokal" for _, hits in steps for h in hits)
    near_r, near_l, far_r, far_l = trunks
    order = {
        "lead": [near_r, far_r],
        "acc": [far_r, near_r] if has_lead else [near_r, far_r],
        "low": [near_l, far_l],
    }

    def group_of(lane):
        # With a singer, the tune (vocal, or the instruments when the voice
        # rests) rides beside the cart; chords go to the outer trunk.
        if lane == "vokal" or (has_lead and lane == "melodi"):
            return "lead"
        return "acc" if lane in RIGHT_LANES else "low"

    open_branches = {g: [] for g in order}
    dropped = 0
    lags = []
    for tick, hits in steps:
        tau = t_zero + tick
        by_group = {g: [] for g in order}
        for h in hits:
            by_group[group_of(h.lane)].extend([(h.inst, h.note)] * h.count)
        for group, notes in by_group.items():
            if not notes:
                continue
            for chunk in _chunks(notes, NOTES_PER_EVENT):
                placed = False
                side_trunks = order[group]

                def best_open(trunk, behind):
                    best = None
                    for b in open_branches[group]:
                        if (trunk is not None and b.trunk is not trunk) or tau - b.tap_time > behind:
                            continue
                        cost = b.cost(tau, len(chunk))
                        if cost is not None and b.u - 1 + cost <= BRANCH_MAX:
                            if best is None or b.tap_time > best.tap_time:
                                best = b
                    return best

                # Per trunk in preference order: a fresh branch beside the cart,
                # else an open branch a few blocks behind on the same trunk.
                # A note slightly behind the rider sounds closer than one on
                # the far trunk 17 blocks to the side.
                for tr in side_trunks:
                    extend(tr, tau)
                    tap = max((tp for tp in tr.taps if tp[1] <= tau), default=None, key=lambda tp: tp[1])
                    if tap and tau - tap[1] <= 3 and tap[0] >= tr.last_branch_x + 4:
                        b = Branch(tr, tap[0], tap[1])
                        if b.cost(tau, len(chunk)) <= BRANCH_MAX:
                            b.append(tau, chunk)
                            tr.branches.append(b)
                            tr.last_branch_x = tap[0]
                            open_branches[group].append(b)
                            lags.append(cart_x(tau) - tap[0])
                            placed = True
                            break
                    near_open = best_open(tr, NEAR_BEHIND)
                    if near_open:
                        near_open.append(tau, chunk)
                        lags.append(cart_x(tau) - near_open.x)
                        placed = True
                        break
                # Then any open branch of this group, further behind.
                if not placed:
                    best = best_open(None, MAX_BEHIND)
                    if best:
                        best.append(tau, chunk)
                        lags.append(cart_x(tau) - best.x)
                        placed = True
                # 3) any free tap within the delay window
                if not placed:
                    for tr in side_trunks:
                        for xt, ta in sorted(tr.taps, key=lambda tp: -tp[1]):
                            if ta > tau or tau - ta > MAX_DELAY or xt < tr.last_branch_x + 4:
                                continue
                            b = Branch(tr, xt, ta)
                            cost = b.cost(tau, len(chunk))
                            if cost is not None and cost <= BRANCH_MAX:
                                b.append(tau, chunk)
                                tr.branches.append(b)
                                tr.last_branch_x = xt
                                open_branches[group].append(b)
                                lags.append(cart_x(tau) - xt)
                                placed = True
                            break
                        if placed:
                            break
                if not placed:
                    dropped += len(chunk)
            open_branches[group] = [b for b in open_branches[group] if tau - b.tap_time <= MAX_BEHIND]

    # ---- write trunks and branches ----
    last_x = 8
    used_trunks = [tr for tr in trunks if tr.branches or abs(tr.z) == NEAR_Z]
    end_time = t_zero + span_ticks
    for tr in used_trunks:
        last_tap = max((b.x for b in tr.branches), default=X_TRUNK + 1)
        for i, (xr, d) in enumerate(tr.cells):
            if xr > last_tap:
                break
            c.add_repeater((xr, Y_TOP, tr.z), "west", d)
            c.add_dust((xr + 1, Y_TOP, tr.z))
        for b in tr.branches:
            s = tr.side
            for item in b.items:
                kind, u = item[0], item[1]
                pos = (b.x, Y_TOP, tr.z + s * u)
                if kind == "rep":
                    c.add_repeater(pos, "north" if s > 0 else "south", item[2])
                elif kind == "dust":
                    c.add_dust(pos)
                else:
                    _, u, dx, inst, note, t = item
                    c.add_note((b.x + dx, Y_BASE, tr.z + s * u), inst, note, t, CUSTOM.get(inst))
            last_x = max(last_x, b.x)
    for tr in trunks:
        if tr not in used_trunks:
            for x in range(-1, X_TRUNK):
                c.dust.discard((x, Y_TOP, tr.z))
                c.blocks.pop((x, Y_TOP, tr.z), None)
                c.blocks.pop((x, Y_TOP - 1, tr.z), None)
    _prune_bus(c, used_trunks)
    _paint(c, used_trunks, has_lead)

    # ---- track: powered rails on redstone blocks, coast and stop at the end ----
    x_end = last_x + 12
    for x in range(2, x_end):
        c.blocks[(x, Y_RAIL - 1, 0)] = blk("redstone_block")
        c.blocks[(x, Y_RAIL, 0)] = blk("powered_rail", powered="true", shape="east_west", waterlogged="false")
    for x in range(x_end, x_end + 4):
        c.blocks[(x, Y_RAIL - 1, 0)] = STONE
        c.blocks[(x, Y_RAIL, 0)] = blk("rail", shape="east_west", waterlogged="false")
    c.blocks[(x_end + 4, Y_RAIL, 0)] = STONE
    c.entities.append(("minecart", (0.5, float(Y_RAIL), 0.5)))
    c.stats["dropped"] = dropped
    c.stats["branches"] = sum(len(tr.branches) for tr in trunks)
    c.stats["trunks"] = len(used_trunks)
    c.stats["track_length"] = x_end + 4
    c.stats["lag_mean"] = sum(lags) / len(lags) if lags else 0.0
    c.stats["lag_max"] = max(lags) if lags else 0.0
    c.stats["t_zero"] = t_zero
    return c.finalize()


def _paint(c, used_trunks, has_lead):
    """Colour the ground under each trunk so the parts can be told apart from the cart.

    Concrete conducts exactly like the stone it replaces.
    """
    near, far = ("white", "light_blue") if has_lead else ("light_blue", "light_blue")
    colour = {NEAR_Z: near, FAR_Z: far, -NEAR_Z: "orange", -FAR_Z: "orange"}
    wires = c.dust | set(c.reps)
    for tr in used_trunks:
        block = blk(colour[tr.z] + "_concrete")
        lines = {(b.x, tr.z + tr.side * item[1]) for b in tr.branches for item in b.items if item[0] != "note"}
        for x, y, z in wires:
            if y == Y_TOP and x >= X_TRUNK and (z == tr.z or (x, z) in lines) and c.blocks.get((x, y - 1, z)) == STONE:
                c.blocks[(x, y - 1, z)] = block


def _prune_bus(c, used_trunks):
    """Drop bus cells beyond the outermost trunk actually in use."""
    zs = [tr.z for tr in used_trunks]
    hi, lo = max(zs + [5]), min(zs + [5])
    for pos in list(c.dust) + list(c.reps):
        x, y, z = pos
        if x == -2 and y == Y_TOP and (z > hi or z < lo):
            c.dust.discard(pos)
            c.reps.pop(pos, None)
            c.blocks.pop(pos, None)
            c.blocks.pop((x, y - 1, z), None)
