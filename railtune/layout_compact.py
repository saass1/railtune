"""Survival icin kucuk duzen: ust uste katlar halinde zikzak yapan tek hat.

Tek bir sinyal yolu bir kati satir satir dolasir, kat bitince toz merdivenle
ust kata cikar ve geri doner. Yukari dogru dar bir kule ya da ileri dogru
alcak ve uzun olabilir; kulede butun yapi nota bloklarinin duyulma mesafesine
(48 blok) sigar, uzun duzende dinleyici yaninda yurur.

Bir kat uc blok yuksektir: calgi blogu, nota blogu, redstone. Bir satir uc blok
genistir: ortada hat, iki yaninda notalar.
"""
import math

from .circuit import Circuit
from .instruments import CUSTOM, INSTR, blk

PITCH = 3              # blocks between rows
FLOOR = 3              # blocks between floors
MAX_RUN = 13           # redstone dust after a repeater
FORWARD = 96           # longest run of the low layout; farther chunks may not be loaded
MAX_NOTES = 10         # per moment
SUPPORT = blk("smooth_stone")
FALLING = {blk("sand")}


def _path(length, rows):
    """Endless walk through the floors: (x, floor-relative y, z, usable for notes)."""
    x_lo, x_hi = 0, length - 1
    y, z, heading, side = 0, 0, 1, 1
    yield -2, 0, 0, False
    yield -1, 0, 0, False
    while True:
        for row in range(rows):
            xs = range(x_lo, x_hi + 1) if heading > 0 else range(x_hi, x_lo - 1, -1)
            for x in xs:
                yield x, y, z, x_lo < x < x_hi
            edge = x_hi + 1 if heading > 0 else x_lo - 1
            yield edge, y, z, False
            if row < rows - 1:
                for step in range(1, PITCH + 1):
                    yield edge, y, z + side * step, False
                z += side * PITCH
            else:
                for step in range(1, FLOOR + 1):          # dust staircase
                    yield edge, y + step, z + side * step, False
                y += FLOOR
                z += side * PITCH
                side = -side
            heading = -heading


class _Walker:
    def __init__(self, length, rows):
        self.source = _path(length, rows)
        self.cells = []

    def __getitem__(self, i):
        while len(self.cells) <= i:
            self.cells.append(next(self.source))
        return self.cells[i]

    def straight(self, i):
        """A repeater needs its input and output in one level line."""
        a, b, c = self[i - 1], self[i], self[i + 1]
        return a[1] == b[1] == c[1] and (b[0] - a[0], b[2] - a[2]) == (c[0] - b[0], c[2] - b[2])


FACING = {(1, 0): "west", (-1, 0): "east", (0, 1): "north", (0, -1): "south"}


def _plan(steps, length, rows):
    """Assign path cells: [(index, kind, value)]; None if the shape cannot carry the song."""
    path = _Walker(length, rows)
    out = [(0, "button", None), (1, "dust", None)]
    i, run, now, taken = 2, 1, -1, set()
    for tick, notes in steps:
        gap = tick - now
        now = tick
        need = max(1, math.ceil(len(notes) / 2))
        delays = [4] * ((gap - 1) // 4) + [(gap - 1) % 4 + 1]
        for d in delays:
            while not path.straight(i):
                out.append((i, "dust", None))
                run += 1
                i += 1
            if run > MAX_RUN:
                return None
            out.append((i, "rep", d))
            i += 1
            run = 0
        # A repeater must drive dust, and the whole group has to fit in one row.
        while True:
            if all(path[i + k][3] for k in range(need)):
                placed = _place(notes, [path[i + k] for k in range(need)], taken)
                if placed is not None:
                    break
            out.append((i, "dust", None))
            run += 1
            i += 1
            if run + need > MAX_RUN:
                return None
        for k in range(need):
            out.append((i, "dust", placed[k]))
            i += 1
        run += need
        if run > MAX_RUN:
            return None
    return path, out


def _place(notes, cells, taken):
    """Seat the notes beside the wire: [[(side, note)]] per cell.

    Sand falls, so a snare needs a block under it, and that spot must not be the
    air above a note of the floor below.
    """
    seats = [(k, side) for k in range(len(cells)) for side in (1, -1)]
    out = [[] for _ in cells]
    for n in sorted(notes, key=lambda n: INSTR[n[0]][1] not in FALLING):
        falls = INSTR[n[0]][1] in FALLING
        seat = next((s for s in seats if not falls or
                     (cells[s[0]][0], cells[s[0]][1] - FLOOR, cells[s[0]][2] + s[1]) not in taken), None)
        if seat is None:
            return None
        seats.remove(seat)
        out[seat[0]].append((seat[1], n))
    for k, row in enumerate(out):
        for side, _ in row:
            taken.add((cells[k][0], cells[k][1], cells[k][2] + side))
    return out


def _notes(hits):
    out = []
    for h in hits:
        out.extend([(h.inst, h.note)] * h.count)
    # Leave the outer voices when a moment is too full.
    return out if len(out) <= MAX_NOTES else out[:MAX_NOTES]


def _shapes(cells, max_height, direction):
    """Candidate (length, rows, floors allowed), best first."""
    found = []
    if direction == "forward":
        # As few floors as possible; each floor runs on for at most FORWARD blocks.
        most = FORWARD // PITCH
        for floors in range(1, max(1, (max_height - 1) // FLOOR) + 1):
            for length in range(14, 47, 4):
                rows = most if floors == 1 else math.ceil(cells * 1.12 / floors / (length + 1 + PITCH))
                for r in (rows, rows + 1, rows + 2):
                    if r <= most:
                        found.append((length, r, floors))
        return found
    for length in range(10, 47, 4):
        for rows in range(1, 14):
            per_floor = rows * (length + 1) + (rows - 1) * PITCH + FLOOR
            floors = math.ceil(cells * 1.12 / per_floor)
            depth, width = (rows + (floors > 1)) * PITCH, length + 4
            if floors * FLOOR + 1 <= max_height and max(width, depth) <= 48:
                # A small footprint, but not a thin wall.
                found.append((width * depth + (width - depth) ** 2 // 4, length, rows, (max_height - 1) // FLOOR))
    return [f[1:] for f in sorted(found)]


class TooLong(RuntimeError):
    """The song does not fit in the given height."""


def build_compact(steps, max_height=24, direction="up", turn=0):
    """steps: [(tick, [Hit])]. direction: "up" (a tower) or "forward" (low and long).

    turn: which way forward is; 0 south, 1 west, 2 north, 3 east.
    """
    if not steps:
        raise RuntimeError("Calinacak nota yok.")
    first = steps[0][0]
    events = [(t - first, _notes(h)) for t, h in steps]
    dropped = sum(sum(h.count for h in hs) for _, hs in steps) - sum(len(n) for _, n in events)
    gaps = [b[0] - a[0] for a, b in zip(events, events[1:])]
    cells = sum(max(1, math.ceil(len(n) / 2)) for _, n in events) + sum((g + 3) // 4 for g in gaps) + 4
    built = None
    for length, rows, floors in _shapes(cells, max_height, direction)[:60]:
        built = _plan(events, length, rows)
        if built and max(built[0][i][1] for i, _, _ in built[1]) // FLOOR < floors:
            break
        built = None
    if built is None:
        raise TooLong("Sarki bu yukseklige sigmiyor; daha kisa bir bolum sec.")
    path, plan = built

    c = Circuit()
    c.dense = True                      # neighbouring notes are intended here
    t = 0
    for i, kind, value in plan:
        x, y, z, _ = path[i]
        pos = (x, y + 2, z)
        if kind == "button":
            c.solid_at((x, y + 1, z), SUPPORT)
            c.add_button(pos)
            continue
        c.solid_at((x, y + 1, z), SUPPORT)
        if kind == "rep":
            px, _, pz, _ = path[i - 1]
            t += value
            c.add_repeater(pos, FACING[(x - px, z - pz)], value, support=False)
            continue
        c.add_dust(pos, support=False)
        for side, (inst, note) in value or ():
            where = (x, y + 1, z + side)
            below = c.blocks.get((x, y - 1, z + side))
            c.add_note(where, inst, note, t, CUSTOM.get(inst))
            # add_note lays a foundation; here only falling blocks need one.
            if below is not None:
                c.blocks[(x, y - 1, z + side)] = below
            elif INSTR[inst][1] in FALLING:
                c.blocks[(x, y - 1, z + side)] = SUPPORT
            else:
                del c.blocks[(x, y - 1, z + side)]
    # The signature, beside the button.
    c.sign = (-2, 1, 1)
    c.solid_at((-1, 1, 1), SUPPORT)
    c.blocks[c.sign] = blk("oak_wall_sign", facing="west", waterlogged="false")
    c.spawn = (-4, 2, 0)
    c.stats["dropped"] = dropped
    c.stats["t_zero"] = 1
    c.stats["floors"] = max(path[i][1] for i, _, _ in plan) // FLOOR + 1
    return _turned(c, turn % 4).finalize()


def _turned(c, turn):
    """The same machine turned clockwise by quarter turns (seen from above)."""
    compass = ("south", "west", "north", "east")
    way = lambda name: compass[(compass.index(name) + turn) % 4]

    def at(p):
        x, y, z = p
        for _ in range(turn):
            x, z = -z, x
        return x, y, z
    if turn:
        c.blocks = {at(p): (n, tuple((k, way(v) if k == "facing" else v) for k, v in props)) for p, (n, props) in c.blocks.items()}
        c.dust = {at(p) for p in c.dust}
        c.reps = {at(p): (way(f), d) for p, (f, d) in c.reps.items()}
        c.notes = {at(p): t for p, t in c.notes.items()}
        c.note_meta = {at(p): m for p, m in c.note_meta.items()}
        c.block_entities = {at(p): e for p, e in c.block_entities.items()}
        c.button, c.button_attached, c.sign, c.spawn = at(c.button), at(c.button_attached), at(c.sign), at(c.spawn)
    return c
