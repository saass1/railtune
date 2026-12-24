"""Redstone devresi modeli ve simulatoru.

Yerlesimler bloklari bu modele yazar; simulator dugmeye basildigi andan
itibaren sinyalin nasil yayildigini Java kurallarinin sadeleştirilmis haliyle
izler ve her nota blogunun tam beklenen tick'te, tek kez caldigini dogrular.
Modellenen kurallar:
- toz (dust) 15 seviyeden baslar, her blokta 1 azalir; merdiven seklinde bir
  ust/alt seviyeye baglanir (aradaki hucre bos olmali).
- tekrarlayici (repeater) yalnizca arkasindan girdi alir, gecikme 1-4 tick.
- guclu toz altindaki blogu ve isaret ettigi blogu zayif guclendirir; zayif
  guclu blok bitisigindeki nota blogunu caldirir.
- dugme bitisigindeki tozu ve bagli oldugu blogu guclendirir.
"""
import heapq
from collections import defaultdict

from .instruments import AIR, INSTR, STONE, blk

HORIZ = ((1, 0), (-1, 0), (0, 1), (0, -1))
DIR_NAME = {(1, 0): "east", (-1, 0): "west", (0, 1): "south", (0, -1): "north"}
FACING_VEC = {"east": (1, 0), "west": (-1, 0), "south": (0, 1), "north": (0, -1)}
NON_SOLID = ("minecraft:air", "minecraft:redstone_wire", "minecraft:repeater", "minecraft:stone_button",
             "minecraft:rail", "minecraft:powered_rail", "minecraft:player_head", "minecraft:oak_wall_sign", "minecraft:oak_sign")


class Circuit:
    def __init__(self):
        self.blocks = {}
        self.block_entities = {}     # (x,y,z) -> custom sound name for player heads
        self.entities = []           # minecart etc. (NBT dicts)
        self.dust = set()
        self.reps = {}               # (x,y,z) -> (facing toward input, delay)
        self.notes = {}              # (x,y,z) -> expected redstone tick
        self.note_meta = {}          # (x,y,z) -> (inst, note)
        self.sign = None             # (x,y,z) of the signature
        self.button = None           # (x,y,z) of the button block
        self.button_attached = None  # block the button sits on
        self.spawn = (0, -59, 0)
        self.stats = defaultdict(int)
        self.dense = False           # notes may touch each other (compact layout)

    # ---- building helpers ----
    def solid_at(self, pos, state=STONE):
        if pos not in self.blocks or self.blocks[pos] == AIR:
            self.blocks[pos] = state

    def add_dust(self, pos, support=True):
        x, y, z = pos
        if support:
            self.solid_at((x, y - 1, z))
        self.dust.add(pos)
        self.blocks[pos] = blk("redstone_wire")  # shape written in finalize()

    def add_repeater(self, pos, facing, delay, support=True):
        x, y, z = pos
        if support:
            self.solid_at((x, y - 1, z))
        delay = max(1, min(4, int(delay)))
        self.reps[pos] = (facing, delay)
        self.blocks[pos] = blk("repeater", delay=delay, facing=facing, locked="false", powered="false")
        self.stats["repeaters"] += 1

    def add_note(self, pos, inst, note, expected, custom_sound=None):
        """Note block at pos; instrument block below, stone foundation under that."""
        x, y, z = pos
        self.blocks[(x, y - 2, z)] = STONE
        self.blocks[(x, y - 1, z)] = INSTR[inst][1]
        if custom_sound:
            self.blocks[pos] = blk("note_block", instrument="custom_head", note=note, powered="false")
            self.blocks[(x, y + 1, z)] = blk("player_head", rotation=0)
            self.block_entities[(x, y + 1, z)] = custom_sound
        else:
            self.blocks[pos] = blk("note_block", instrument=inst, note=note, powered="false")
        self.notes[pos] = expected
        self.note_meta[pos] = (inst, note)
        self.stats["notes"] += 1

    def add_button(self, pos, facing="east"):
        x, y, z = pos
        self.solid_at((x, y - 1, z))
        self.blocks[pos] = blk("stone_button", face="floor", facing=facing, powered="false")
        self.button = pos
        self.button_attached = (x, y - 1, z)

    def is_solid(self, pos):
        st = self.blocks.get(pos)
        return st is not None and st[0] not in NON_SOLID

    # ---- connectivity ----
    def dust_links(self, pos):
        """Dust cells connected to pos (same level and staircase steps)."""
        x, y, z = pos
        out = []
        for dx, dz in HORIZ:
            n = (x + dx, y, z + dz)
            if n in self.dust:
                out.append(n)
            up = (x + dx, y + 1, z + dz)
            if up in self.dust and not self.is_solid((x, y + 1, z)):
                out.append(up)
            down = (x + dx, y - 1, z + dz)
            if down in self.dust and not self.is_solid(n):
                out.append(down)
        return out

    def _side_dirs(self, pos):
        """Horizontal directions this dust connects toward (for shape/pointing)."""
        x, y, z = pos
        dirs = []
        for d in HORIZ:
            dx, dz = d
            n = (x + dx, y, z + dz)
            if n in self.dust:
                dirs.append((d, "side"))
            elif n in self.reps and (dx != 0) == (self.reps[n][0] in ("east", "west")):
                dirs.append((d, "side"))
            elif (x + dx, y + 1, z + dz) in self.dust and not self.is_solid((x, y + 1, z)):
                dirs.append((d, "up"))
            elif (x + dx, y - 1, z + dz) in self.dust and not self.is_solid(n):
                dirs.append((d, "side"))
        return dirs

    def finalize(self):
        for pos in self.dust:
            conn = {name: "none" for name in DIR_NAME.values()}
            for d, kind in self._side_dirs(pos):
                conn[DIR_NAME[d]] = kind
            self.blocks[pos] = blk("redstone_wire", power="0", **conn)
        return self

    # ---- simulation ----
    def simulate(self, max_report=8):
        problems = []

        def problem(msg):
            problems.append(msg)

        level = {}
        conflicts = set()
        dust_time = {}
        rep_time = {}
        powered_blocks = defaultdict(set)   # block -> set of times it became powered
        heap = []
        seq = [0]

        def push(t, kind, data):
            seq[0] += 1
            heapq.heappush(heap, (t, seq[0], kind, data))

        def rep_inputs_from(cell):
            x, y, z = cell
            out = []
            for dx, dz in HORIZ:
                r = (x + dx, y, z + dz)
                if r in self.reps:
                    fx, fz = FACING_VEC[self.reps[r][0]]
                    if (r[0] + fx, r[2] + fz) == (x, z):
                        out.append(r)
            return out

        def power_block(b, t):
            if b in powered_blocks and t in powered_blocks[b]:
                return
            powered_blocks[b].add(t)
            for r in rep_inputs_from(b):
                if self.is_solid(b):
                    push(t + self.reps[r][1], "rep", r)

        def flood(sources, t):
            todo = [(15, s) for s in sources]
            while todo:
                lv, c = todo.pop()
                if lv <= 0:
                    continue
                if c in dust_time and dust_time[c] != t:
                    conflicts.add(c)   # two signal paths meet: notes could play twice
                if level.get(c, 0) >= lv:
                    continue
                first = c not in dust_time
                level[c] = lv
                if first:
                    dust_time[c] = t
                    x, y, z = c
                    below = (x, y - 1, z)
                    if self.is_solid(below):
                        power_block(below, t)
                    for r in rep_inputs_from(c):
                        push(t + self.reps[r][1], "rep", r)
                    dirs = [d for d, _ in self._side_dirs(c)]
                    axes = {d[0] != 0 for d in dirs}
                    if not dirs:
                        point = HORIZ
                    elif len(axes) == 1:
                        horiz = dirs[0][0] != 0
                        point = ((1, 0), (-1, 0)) if horiz else ((0, 1), (0, -1))
                    else:
                        point = dirs
                    for dx, dz in point:
                        n = (x + dx, y, z + dz)
                        if self.is_solid(n):
                            power_block(n, t)
                for n in self.dust_links(c):
                    todo.append((lv - 1, n))

        def strong(b, t):
            power_block(b, t)
            x, y, z = b
            near = [(x + dx, y, z + dz) for dx, dz in HORIZ] + [(x, y + 1, z), (x, y - 1, z)]
            flood([n for n in near if n in self.dust], t)

        if self.button is None:
            problem("Dugme yok.")
        else:
            bx, by, bz = self.button
            flood([(bx + dx, by, bz + dz) for dx, dz in HORIZ if (bx + dx, by, bz + dz) in self.dust], 0)
            for r in rep_inputs_from(self.button):
                push(self.reps[r][1], "rep", r)
            strong(self.button_attached, 0)

        while heap:
            t, _, kind, r = heapq.heappop(heap)
            if r in rep_time:
                if rep_time[r] != t:
                    self.stats["rep_retrigger"] += 1
                continue
            rep_time[r] = t
            fx, fz = FACING_VEC[self.reps[r][0]]
            out = (r[0] - fx, r[1], r[2] - fz)
            if out in self.dust:
                flood([out], t)
            elif out in self.reps:
                if self.reps[out][0] == self.reps[r][0]:
                    push(t + self.reps[out][1], "rep", out)
            elif self.is_solid(out):
                strong(out, t)

        # Note triggering
        note_times = {}
        for pos, expected in self.notes.items():
            x, y, z = pos
            times = set()
            for n in [(x + dx, y, z + dz) for dx, dz in HORIZ] + [(x, y - 1, z), (x, y + 1, z)]:
                if n in powered_blocks:
                    times |= powered_blocks[n]
            if pos in powered_blocks:
                times |= powered_blocks[pos]
            if (x, y + 1, z) in dust_time:
                times.add(dust_time[(x, y + 1, z)])
            note_times[pos] = times
            if times != {expected}:
                problem("Nota (%d,%d,%d): beklenen %s, bulunan %s" % (x, y, z, expected, sorted(times)))
            above = self.blocks.get((x, y + 1, z), AIR)
            if above != AIR and above[0] != "minecraft:player_head":
                problem("Nota (%d,%d,%d) ustu bos degil, ses cikmaz." % (x, y, z))
            inst = self.note_meta[pos][0]
            if self.blocks.get((x, y - 1, z)) != INSTR[inst][1]:
                problem("Nota (%d,%d,%d) enstruman blogu yanlis." % (x, y, z))
        notes = set(self.notes)
        for (x, y, z) in notes:
            for dx, dz in ((1, 0), (0, 1)):
                if (x + dx, y, z + dz) in notes and not self.dense:
                    problem("Bitisik nota bloklari (%d,%d,%d)." % (x, y, z))
            if (x, y + 1, z) in notes or (x, y - 1, z) in notes:
                problem("Ust uste nota bloklari (%d,%d,%d)." % (x, y, z))
        if conflicts:
            problem("%d toz blogunda iki ayri sinyal yolu birlesiyor." % len(conflicts))
        dead = [d for d in self.dust if d not in dust_time]
        if dead:
            problem("Hic guc almayan %d toz blogu var." % len(dead))
        dead_reps = [r for r in self.reps if r not in rep_time]
        if dead_reps:
            problem("Hic tetiklenmeyen %d tekrarlayici var." % len(dead_reps))
        if self.stats["rep_retrigger"]:
            problem("Tekrarlayicilara farkli zamanlarda %d ek giris geldi." % self.stats["rep_retrigger"])
        self.last_note_times = note_times
        self.last_dust_time = dust_time
        return problems

    def bounds(self):
        xs = [p[0] for p in self.blocks]
        ys = [p[1] for p in self.blocks]
        zs = [p[2] for p in self.blocks]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
