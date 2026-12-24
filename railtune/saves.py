"""Var olan dunyalari salt okunur okur: kusbakisi harita ve secilen alanin icerigi."""
import gzip
import os
import re
import struct
import threading
import zlib

import numpy as np

MIN_Y = -64
UNKNOWN = -32768
_SIZE = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
AIRS = {"air", "cave_air", "void_air"}

# Top-down colours. The first matching word wins, so special cases come first.
COLOURS = [(w.split(), c) for w, c in (
    ("water kelp seagrass bubble", (58, 96, 186)), ("lava magma fire", (214, 96, 24)), ("snow powder_snow", (240, 246, 248)),
    ("ice", (150, 184, 240)), ("red_sand", (186, 100, 34)), ("soul_sand soul_soil", (84, 64, 52)), ("sand", (218, 206, 158)),
    ("cherry_leaves pink", (226, 166, 192)), ("azalea", (112, 140, 58)), ("spruce_leaves", (62, 92, 62)), ("birch_leaves", (112, 142, 82)),
    ("dark_oak_leaves", (52, 88, 30)), ("mangrove_leaves", (86, 122, 40)), ("jungle_leaves", (52, 122, 26)), ("pale_oak_leaves", (128, 134, 126)),
    ("leaves vine", (66, 108, 40)), ("mycelium", (112, 100, 108)), ("podzol", (92, 64, 26)), ("mud", (62, 58, 62)),
    ("grass_block", (110, 152, 72)), ("grass fern flower bush wheat carrots potatoes beetroots crop sugar_cane bamboo", (104, 150, 62)), ("moss", (92, 112, 46)),
    ("dirt_path", (150, 122, 66)), ("farmland dirt", (134, 96, 67)), ("deepslate blackstone basalt obsidian", (66, 66, 72)), ("gravel", (130, 126, 124)),
    ("clay", (160, 166, 178)), ("granite brick", (150, 104, 86)), ("diorite calcite quartz white", (212, 212, 208)), ("andesite tuff", (128, 130, 126)),
    ("sandstone", (214, 202, 150)), ("terracotta", (152, 94, 68)), ("dark_oak", (68, 44, 22)), ("spruce", (114, 84, 48)), ("birch", (190, 174, 122)),
    ("jungle", (160, 114, 80)), ("acacia", (168, 90, 50)), ("mangrove", (118, 54, 48)), ("cherry", (226, 178, 172)), ("crimson", (110, 44, 64)), ("warped", (44, 106, 104)),
    ("oak log wood planks chest barrel", (162, 130, 78)), ("copper", (190, 108, 80)), ("prismarine", (98, 158, 146)), ("gold hay yellow", (240, 206, 62)),
    ("iron", (216, 216, 216)), ("emerald lime", (72, 190, 84)), ("diamond", (98, 218, 210)), ("lapis blue", (54, 64, 160)), ("red", (162, 40, 34)), ("orange", (228, 108, 14)),
    ("purple magenta purpur", (134, 58, 156)), ("green cactus", (86, 116, 34)), ("cyan", (22, 138, 146)), ("brown", (112, 70, 40)), ("black", (26, 26, 30)), ("gray", (90, 94, 98)),
    ("glass", (190, 214, 220)), ("rail torch lantern", (176, 146, 90)))]
STORES = ("chest", "barrel", "shulker_box", "furnace", "smoker", "hopper", "dispenser", "dropper", "bed", "beacon", "enchanting_table",
          "brewing_stand", "spawner", "bee_nest", "beehive", "jukebox", "lectern", "decorated_pot", "crafter", "sign")


def colour(name):
    for words, rgb in COLOURS:
        if any(w in name for w in words):
            return rgb
    return (126, 126, 126)


# ---- a reader that skips everything it does not need ----
def _skip(b, tag, p):
    if tag in _SIZE:
        return p + _SIZE[tag]
    if tag == 8:
        return p + 2 + (b[p] << 8 | b[p + 1])
    if tag in (7, 11, 12):
        return p + 4 + int.from_bytes(b[p:p + 4], "big") * {7: 1, 11: 4, 12: 8}[tag]
    if tag == 9:
        kind, n = b[p], int.from_bytes(b[p + 1:p + 5], "big")
        p += 5
        if kind in _SIZE:
            return p + n * _SIZE[kind]
        for _ in range(n):
            p = _skip(b, kind, p)
        return p
    if tag != 10:
        raise ValueError("NBT")
    while b[p]:
        p = _skip(b, b[p], p + 3 + (b[p + 1] << 8 | b[p + 2]))
    return p + 1


def _fields(b, p):
    """{name: (tag, start of the value)} of the compound at p, and where it ends."""
    out = {}
    while b[p]:
        n = b[p + 1] << 8 | b[p + 2]
        at = p + 3 + n
        out[b[p + 3:at]] = (b[p], at)
        p = _skip(b, b[p], at)
    return out, p + 1


def _longs(b, p):
    n = int.from_bytes(b[p:p + 4], "big")
    return np.frombuffer(b, ">u8", n, p + 4).astype("u8")


def _unpack(longs, bits, count):
    per = 64 // bits
    shifts = np.arange(per, dtype="u8") * np.uint64(bits)
    return ((longs[:, None] >> shifts) & np.uint64((1 << bits) - 1)).reshape(-1)[:count].astype("i4")


def _name(b, p):
    """Block name of one palette entry (a compound with Name, or a plain string)."""
    f, _ = _fields(b, p)
    at = next(f[k][1] for k in (b"Name", b"id", b"") if k in f)      # 26.x mixes two spellings and plain text
    return b[at + 2:at + 2 + (b[at] << 8 | b[at + 1])].decode("utf-8", "replace").split(":")[-1]


class Chunk:
    def __init__(self, raw):
        self.b, self.sections, self.heights = raw, {}, None
        root, _ = _fields(raw, 3 + (raw[1] << 8 | raw[2]))
        if b"Heightmaps" in root:
            maps, _ = _fields(raw, root[b"Heightmaps"][1])
            if b"WORLD_SURFACE" in maps:
                self.heights = _unpack(_longs(raw, maps[b"WORLD_SURFACE"][1]), 9, 256).reshape(16, 16) + MIN_Y - 1
        tag, p = root.get(b"sections", (0, 0))
        if tag == 9 and raw[p] == 10:
            n, p = int.from_bytes(raw[p + 1:p + 5], "big"), p + 5
            for _ in range(n):
                f, p = _fields(raw, p)
                if b"block_states" in f and b"Y" in f:
                    y = raw[f[b"Y"][1]]
                    self.sections[y - 256 if y > 127 else y] = f[b"block_states"][1]
        self._open = {}

    def section(self, sy):
        """(names, 16x16x16 indices in y, z, x order or None when uniform)."""
        if sy not in self._open:
            if sy not in self.sections:
                self._open[sy] = (["air"], None)
            else:
                f, _ = _fields(self.b, self.sections[sy])
                p = f[b"palette"][1]
                n, kind, q, names = int.from_bytes(self.b[p + 1:p + 5], "big"), self.b[p], p + 5, []
                for _ in range(n):
                    if kind == 8:
                        end = _skip(self.b, 8, q)
                        names.append(self.b[q + 2:end].decode("utf-8", "replace").split(":")[-1])
                    else:
                        names.append(_name(self.b, q))
                        end = _skip(self.b, 10, q)
                    q = end
                cells = None
                if b"data" in f and n > 1:
                    cells = _unpack(_longs(self.b, f[b"data"][1]), max(4, (n - 1).bit_length()), 4096).reshape(16, 16, 16)
                self._open[sy] = (names, cells)
        return self._open[sy]


def read_chunk(data, index):
    where = int.from_bytes(data[index * 4:index * 4 + 3], "big") * 4096
    if not where or where + 5 > len(data):
        return None
    size, kind = struct.unpack(">IB", data[where:where + 5])
    body = data[where + 5:where + 4 + size]
    try:
        raw = zlib.decompress(body) if kind == 2 else gzip.decompress(body) if kind == 1 else body if kind == 3 else None
        return Chunk(raw) if raw else None
    except (zlib.error, OSError, ValueError, KeyError, IndexError):
        return None


def _png(rgba):
    h, w = rgba.shape[:2]
    lines = np.concatenate([np.zeros((h, 1), "u1"), rgba.reshape(h, w * 4)], axis=1).tobytes()
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + part(b"IDAT", zlib.compress(lines, 3)) + part(b"IEND", b"")


def _level(folder):
    """The few facts we need from level.dat."""
    with gzip.open(os.path.join(folder, "level.dat")) as f:
        b = f.read()
    root, _ = _fields(b, 3 + (b[1] << 8 | b[2]))
    d, _ = _fields(b, root[b"Data"][1])
    text = lambda at: b[at + 2:at + 2 + (b[at] << 8 | b[at + 1])].decode("utf-8", "replace")
    num = lambda at: int.from_bytes(b[at:at + 4], "big", signed=True)
    out = {"name": text(d[b"LevelName"][1]) if b"LevelName" in d else os.path.basename(folder),
           "data": num(d[b"DataVersion"][1]) if b"DataVersion" in d else 0, "version": "", "spawn": [0, 0]}
    if b"Version" in d:
        v, _ = _fields(b, d[b"Version"][1])
        out["version"] = text(v[b"Name"][1]) if b"Name" in v else ""
    if b"SpawnX" in d and b"SpawnZ" in d:
        out["spawn"] = [num(d[b"SpawnX"][1]), num(d[b"SpawnZ"][1])]
    elif b"spawn" in d and d[b"spawn"][0] == 10:
        s, _ = _fields(b, d[b"spawn"][1])
        if b"pos" in s and s[b"pos"][0] == 11:
            at = s[b"pos"][1]
            out["spawn"] = [num(at + 4), num(at + 12)]
    return out


def _player(folder):
    """Where the most recently saved player stands in the overworld, if known."""
    files = []
    for sub in ("playerdata", os.path.join("players", "data")):
        root = os.path.join(folder, sub)
        if os.path.isdir(root):
            files += [os.path.join(root, f) for f in os.listdir(root) if f.endswith(".dat")]
    for path in sorted(files, key=os.path.getmtime, reverse=True)[:1]:
        try:
            with gzip.open(path) as f:
                b = f.read()
            d, _ = _fields(b, 3 + (b[1] << 8 | b[2]))
            at = d[b"Dimension"][1]
            if d[b"Dimension"][0] == 8 and b"overworld" not in b[at + 2:at + 2 + (b[at] << 8 | b[at + 1])]:
                return None
            x, _, z = struct.unpack(">3d", b[d[b"Pos"][1] + 5:d[b"Pos"][1] + 29])
            return [int(x // 1), int(z // 1)]
        except (OSError, KeyError, ValueError, IndexError, struct.error, EOFError):
            return None
    return None


def worlds(saves):
    out = []
    for name in os.listdir(saves) if os.path.isdir(saves) else ():
        folder = os.path.join(saves, name)
        level = os.path.join(folder, "level.dat")
        if os.path.isfile(level):
            try:
                out.append(dict(_level(folder), id=name, time=os.path.getmtime(level)))
            except (OSError, KeyError, ValueError, IndexError, EOFError):
                continue
    return sorted(out, key=lambda w: -w["time"])


def is_open(folder):
    """True while Minecraft holds the world's lock."""
    try:
        with open(os.path.join(folder, "session.lock"), "rb") as f:
            f.read(1)
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


class World:
    """One save. Regions are kept in memory until their file changes."""

    def __init__(self, folder):
        self.folder, self.lock, self.tiles = folder, threading.Lock(), {}
        new = os.path.join(folder, "dimensions", "minecraft", "overworld", "region")
        self.region = new if os.path.isdir(new) else os.path.join(folder, "region")

    def info(self):
        found = []
        for f in os.listdir(self.region) if os.path.isdir(self.region) else ():
            m = re.fullmatch(r"r\.(-?\d+)\.(-?\d+)\.mca", f)
            st = os.stat(os.path.join(self.region, f))
            if m and st.st_size > 8192:
                found.append([int(m[1]), int(m[2]), int(st.st_mtime * 1000)])
        return dict(_level(self.folder), regions=found, player=_player(self.folder), open=is_open(self.folder))

    def _read(self, rx, rz):
        try:
            with open(os.path.join(self.region, "r.%d.%d.mca" % (rx, rz)), "rb") as f:
                return f.read()
        except OSError:
            return b""

    def tile(self, rx, rz):
        """512 x 512 PNG, one pixel per block; unexplored ground is transparent."""
        path = os.path.join(self.region, "r.%d.%d.mca" % (rx, rz))
        stamp = os.path.getmtime(path) if os.path.isfile(path) else 0
        with self.lock:
            if self.tiles.get((rx, rz), (None,))[0] != stamp:
                if len(self.tiles) > 200:
                    self.tiles.pop(next(iter(self.tiles)))
                self.tiles[rx, rz] = (stamp, self._draw(self._read(rx, rz)))
            return self.tiles[rx, rz][1]

    def _draw(self, data):
        rgba = np.zeros((512, 512, 4), "u1")
        tall = np.full((512, 512), UNKNOWN, "i4")
        zz, xx = np.mgrid[0:16, 0:16]
        for i in range(1024 if len(data) > 8192 else 0):
            c = read_chunk(data, i)
            if c is None or c.heights is None or c.heights.max() < MIN_Y:
                continue
            ox, oz = i % 32 * 16, i // 32 * 16
            y = np.maximum(c.heights, MIN_Y)
            pixels = np.zeros((16, 16, 4), "u1")
            for sy in np.unique(y >> 4):
                names, cells = c.section(int(sy))
                table = np.array([(*colour(n), 255) for n in names], "u1")
                here = (y >> 4) == sy
                pixels[here] = table[cells[(y & 15)[here], zz[here], xx[here]]] if cells is not None else table[0]
            rgba[oz:oz + 16, ox:ox + 16] = pixels
            tall[oz:oz + 16, ox:ox + 16] = y
        # Light from the north-west, like the game's own maps.
        slope = np.zeros((512, 512), "i4")
        slope[1:] = tall[1:] - tall[:-1]
        slope[np.abs(slope) > 400] = 0
        light = 1 + np.clip(slope, -3, 3) * 0.06
        rgba[..., :3] = np.clip(rgba[..., :3] * light[..., None], 0, 255)
        return _png(rgba)

    def look(self, lo, hi):
        """What is inside a box: surface heights, blocks to dig, things worth saving."""
        chunks, data = {}, {}
        surface, missing = [], 0
        for cx in range(lo[0] >> 4, (hi[0] >> 4) + 1):
            for cz in range(lo[2] >> 4, (hi[2] >> 4) + 1):
                r = (cx >> 5, cz >> 5)
                if r not in data:
                    data[r] = self._read(*r)
                c = read_chunk(data[r], (cx & 31) + (cz & 31) * 32) if len(data[r]) > 8192 else None
                if c is None or c.heights is None:
                    missing += 1
                    continue
                chunks[cx, cz] = c
                xs = slice(max(lo[0], cx * 16) - cx * 16, min(hi[0], cx * 16 + 15) - cx * 16 + 1)
                zs = slice(max(lo[2], cz * 16) - cz * 16, min(hi[2], cz * 16 + 15) - cz * 16 + 1)
                surface.append(c.heights[zs, xs].reshape(-1))
        out = {"missing": missing, "ground": None, "low": None, "dig": 0, "liquid": 0, "stores": []}
        if surface:
            flat = np.concatenate(surface)
            out["ground"], out["low"] = int(np.median(flat)), int(flat.min())
        if lo[1] is None:
            return out
        stores = {}
        for (cx, cz), c in chunks.items():
            for sy in range(lo[1] >> 4, (hi[1] >> 4) + 1):
                names, cells = c.section(sy)
                a = [max(l, o * 16) - o * 16 for l, o in zip(lo, (cx, sy, cz))]
                b = [min(h, o * 16 + 15) - o * 16 + 1 for h, o in zip(hi, (cx, sy, cz))]
                if cells is None:
                    counts = [(b[0] - a[0]) * (b[1] - a[1]) * (b[2] - a[2])]
                else:
                    counts = np.bincount(cells[a[1]:b[1], a[2]:b[2], a[0]:b[0]].reshape(-1), minlength=len(names)).tolist()
                for name, n in zip(names, counts):
                    if not n or name in AIRS:
                        continue
                    out["dig"] += n
                    if name in ("water", "lava"):
                        out["liquid"] += n
                    kind = next((s for s in STORES if name == s or name.endswith("_" + s)), None)
                    if kind:
                        stores[kind] = stores.get(kind, 0) + n
        out["stores"] = sorted(stores.items())
        return out
