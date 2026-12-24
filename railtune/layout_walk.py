"""Yuruyerek dinleme yerlesimi: yilan gibi kivrilan redstone hatlari.

Her parca (melodi, eslik, bas, ritim) kendi hattini alir; hatlar yan yana
durur ve tek bir dugmeden ortak bir besleme hattiyla baslar. Besleme hattindaki
gecikme farklari her hattin kendi zamanlamasinda telafi edilir, boylece butun
hatlar ayni anda calar. Tek parca varsa eski duzen birebir korunur.
"""
import math

from .circuit import Circuit
from .instruments import CUSTOM, INSTR, STONE, blk

Y_INST, Y_BASE, Y_TOP = -60, -59, -58
ROW_PITCH = 4          # note blocks sit one block to either side of each dust lane
MIN_ROW_LENGTH = 20
LANE_GAP = 8


def _hit_tuple(h):
    if isinstance(h, tuple):
        return h[0], h[1], 1
    return h.inst, h.note, h.count


class Builder:
    def __init__(self, circuit, row_len, ox=0):
        self.c = circuit
        self.ox = ox
        self.X0, self.X1 = ox, ox + row_len
        self.dust = {}       # (x,z) -> redstone tick
        self.reps = {}       # (x,z) -> facing
        self.rep_delay = {}
        self.notes = {}
        self.row = 0
        self.x = ox
        self.t = 0
        self.run = 0
        self.max_run = 0
        self.rep_count = 0
        self.note_count = 0
        self.last_pos = None

    @property
    def z(self):
        return ROW_PITCH * self.row

    @property
    def sgn(self):
        return 1 if self.row % 2 == 0 else -1

    def _base(self, x, z):
        self.c.blocks[(x, Y_INST, z)] = STONE
        self.c.blocks[(x, Y_BASE, z)] = STONE

    def _dust(self, x, z):
        self._base(x, z)
        self.dust[(x, z)] = self.t
        self.last_pos = (x, z)
        self.run += 1
        self.max_run = max(self.max_run, self.run)

    def _in_row(self, x):
        return self.X0 <= x <= self.X1

    def turn(self, delay=1):
        old_s = self.sgn
        if self.last_pos is None:
            raise RuntimeError("Satir donusu icin onceki redstone blogu yok.")
        last_x, last_z = self.last_pos
        # Step sideways beyond the note lane, then use a repeater at the
        # corner; it also supplies this event's timing.
        start_x = last_x + old_s
        self._dust(start_x, last_z)
        z0 = self.z
        corner = (start_x, z0 + 1)
        self._base(*corner)
        self.reps[corner] = "north"  # facing points toward the input
        self.rep_delay[corner] = max(1, min(4, int(delay)))
        self.t += self.rep_delay[corner]
        self.rep_count += 1
        self.run = 0
        self.last_pos = corner
        for dz in range(2, ROW_PITCH + 1):
            self._dust(start_x, z0 + dz)
        self.row += 1
        self._dust(start_x + self.sgn, self.z)
        self.x = start_x + 2 * self.sgn

    def _fits(self, first, note_count):
        s = self.sgn
        k = max(1, math.ceil(note_count / 2))
        last = first + (k - 1) * 2 * s
        return (self.X0 + 1 <= first <= self.X1 - 1 and self.X0 + 1 <= last <= self.X1 - 1)

    def repeater(self, delay):
        if not self._in_row(self.x):
            self.turn(delay)
            return
        s = self.sgn
        self._base(self.x, self.z)
        self.reps[(self.x, self.z)] = "west" if s > 0 else "east"
        self.t += delay
        self.run = 0
        self.rep_delay[(self.x, self.z)] = delay
        self.rep_count += 1
        self.last_pos = (self.x, self.z)
        self.x += s

    def dust_group(self, notes, expected):
        k = max(1, math.ceil(len(notes) / 2))
        s = self.sgn
        pos = [self.x + i * 2 * s for i in range(k)]
        if not all(self.X0 + 1 <= p <= self.X1 - 1 for p in pos):
            raise RuntimeError("Nota grubu icin hazirlanan satir yetersiz.")
        z = self.z
        for step in range((k - 1) * 2 + 1):
            self._dust(self.x + step * s, z)
        for j, (inst, note) in enumerate(notes):
            px = pos[j // 2]
            nz = z + (1 if j % 2 == 0 else -1)
            self.c.add_note((px, Y_BASE, nz), inst, note, expected, CUSTOM.get(inst))
            self.notes[(px, nz)] = expected
            self.note_count += 1
        self.x = pos[-1] + self.sgn

    def play(self, steps, t_start, t_zero):
        """Lay out steps [(tick, notes)] so tick k plays at absolute t_zero + k."""
        self.t = t_start
        prev = t_start
        for tick, notes in steps:
            target = t_zero + tick
            gap = target - prev
            if gap < 1:
                raise RuntimeError("Hat zamanlamasi geriye gidiyor.")
            prev = target
            while gap > 4:
                self.repeater(4)
                gap -= 4
            if self._fits(self.x + self.sgn, len(notes)):
                self.repeater(gap)
            else:
                self.turn(gap)
                if not self._fits(self.x, len(notes)):
                    raise RuntimeError("Nota grubu satira sigmiyor; satir uzunlugunu artirin.")
            self.dust_group(notes, target)

    def commit(self):
        for (x, z), facing in self.reps.items():
            self.c.add_repeater((x, Y_TOP, z), facing, self.rep_delay[(x, z)], support=False)
        for (x, z) in self.dust:
            self.c.add_dust((x, Y_TOP, z), support=False)


def _expand(hits):
    out = []
    for h in hits:
        inst, note, count = _hit_tuple(h)
        out.extend([(inst, note)] * count)
    return out


def build_walk(steps, row_len=80, lanes=None):
    """steps: [(tick, [Hit or (inst, note)])]. lanes: ordered lane names or None."""
    row_len = max(MIN_ROW_LENGTH, int(row_len))
    c = Circuit()
    lane_names = lanes or [None]
    if len(lane_names) <= 1:
        b = Builder(c, row_len, 0)
        b._base(-2, 0)
        c.add_button((-2, Y_TOP, 0))
        b._dust(-1, 0)
        b.run = 0
        b.play([(t, _expand(h)) for t, h in steps], 0, 1)
        b.commit()
        builders = [b]
        c.spawn = (-4, Y_TOP + 1, 0)
    else:
        builders = []
        width = row_len + LANE_GAP
        starts = []
        # Feed bus along z = -3 from the button eastward; a repeater every 12
        # blocks keeps the signal strong. Each lane taps it two blocks south.
        bus_z = -3
        bx = -4
        c.blocks[(bx, Y_INST, bus_z)] = STONE
        c.blocks[(bx, Y_BASE, bus_z)] = STONE
        c.add_button((bx, Y_TOP, bus_z))
        taps = [i * width - 1 for i in range(len(lane_names))]
        t = 0
        run = 0
        arrival = {}
        x = bx + 1
        while x <= taps[-1]:
            if run >= 10 and x not in taps:
                c.blocks[(x, Y_INST, bus_z)] = STONE
                c.add_repeater((x, Y_TOP, bus_z), "west", 1)
                t += 1
                run = 0
            else:
                c.blocks[(x, Y_INST, bus_z)] = STONE
                c.add_dust((x, Y_TOP, bus_z))
                run += 1
            if x in taps:
                arrival[x] = t
                if run > 11:
                    raise RuntimeError("Besleme hatti zayif kaldi.")
            x += 1
        for i, name in enumerate(lane_names):
            tx = taps[i]
            for z in (bus_z + 1, bus_z + 2):
                c.blocks[(tx, Y_INST, z)] = STONE
                c.add_dust((tx, Y_TOP, z))
            starts.append(arrival[tx])
        t_zero = max(starts) + 1
        for i, name in enumerate(lane_names):
            b = Builder(c, row_len, i * width)
            b._dust(i * width - 1, 0)
            b.run = 0
            lane_steps = []
            for tick, hits in steps:
                mine = [h for h in hits if getattr(h, "lane", None) == name]
                if mine:
                    lane_steps.append((tick, _expand(mine)))
            b.play(lane_steps, starts[i], t_zero)
            b.commit()
            builders.append(b)
        c.spawn = (bx - 2, Y_TOP + 1, bus_z)
    c.stats["max_run"] = max(b.max_run for b in builders)
    c.stats["lanes"] = len(builders)
    return c.finalize()
