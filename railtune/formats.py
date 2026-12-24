"""Disa aktarma bicimleri: Note Block Studio (.nbs) ve WorldEdit schematic (.schem)."""
import gzip
import struct

from .instruments import AIR, INSTR, NBS_ORDER
from .nbt import ByteArray, Int, IntArray, Short, TList, T_COMPOUND, nbt_bytes


def _s(text):
    b = text.encode("utf-8")
    return struct.pack("<i", len(b)) + b


def write_nbs(path, arrangement, name="", author="Railtune"):
    """Aranjmani Note Block Studio v5 dosyasi olarak yazar (10 tick/sn)."""
    by_tick = {}
    layers_needed = 0
    for tick, hits in arrangement.steps:
        notes = []
        for h in hits:
            heard = h.voice or h.inst      # the mixer may borrow another block's slot
            if heard not in NBS_ORDER:
                # Copper trumpets and custom sounds have no vanilla NBS slot.
                inst = {"custom_clap": "snare", "custom_snap": "hat", "custom_pad": "harp"}.get(heard, "flute")
                if heard in ("custom_clap", "custom_snap"):
                    key = 45
                else:
                    key = h.pitch - 21
                    lo = INSTR[inst][0] - 21
                    while key < lo:
                        key += 12
                    while key > lo + 24:
                        key -= 12
            else:
                inst = heard
                key = 33 + h.note
            notes.extend([(NBS_ORDER.index(inst), key)] * h.count)
        by_tick[tick] = notes
        layers_needed = max(layers_needed, len(notes))
    length = max(by_tick) + 1 if by_tick else 0
    out = bytearray()
    out += struct.pack("<hBBhh", 0, 5, 16, length, layers_needed)
    out += _s(name) + _s(author) + _s("") + _s("Railtune ile aranjlandi")
    out += struct.pack("<h", 1000)            # 10.00 ticks per second
    out += struct.pack("<BBB", 0, 0, 4)       # auto-save, duration, time signature
    out += struct.pack("<iiiii", 0, 0, 0, 0, 0)
    out += _s("")
    out += struct.pack("<BBh", 0, 0, 0)       # loop off
    prev = -1
    for tick in sorted(by_tick):
        out += struct.pack("<h", tick - prev)
        prev = tick
        layer = -1
        for i, (inst, key) in enumerate(by_tick[tick]):
            out += struct.pack("<h", i - layer)
            layer = i
            out += struct.pack("<BBBBh", inst, key, 100, 100, 0)
        out += struct.pack("<h", 0)
    out += struct.pack("<h", 0)
    for i in range(layers_needed):
        out += _s("") + struct.pack("<BBB", 0, 100, 100)
    out += struct.pack("<B", 0)               # custom instruments
    with open(path, "wb") as f:
        f.write(out)
    return path


def _varint(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _state_string(state):
    name, props = state
    if not props:
        return name
    return name + "[" + ",".join("%s=%s" % kv for kv in props) + "]"


def write_schem(path, circuit, data_version):
    """Sponge Schematic v2 (WorldEdit / FAWE): yapiyi var olan dunyaya yapistirmak icin."""
    blocks = {p: s for p, s in circuit.blocks.items() if s != AIR}
    (x0, y0, z0), (x1, y1, z1) = circuit.bounds()
    w, h, l = x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1
    palette = {_state_string(AIR): 0}
    data = bytearray()
    for y in range(y0, y1 + 1):
        for z in range(z0, z1 + 1):
            for x in range(x0, x1 + 1):
                key = _state_string(blocks.get((x, y, z), AIR))
                if key not in palette:
                    palette[key] = len(palette)
                data += _varint(palette[key])
    bes = []
    for (x, y, z), sound in circuit.block_entities.items():
        bes.append({"Pos": IntArray([x - x0, y - y0, z - z0]), "Id": "minecraft:skull",
                    "note_block_sound": "railtune:" + sound})
    root = {
        "Version": Int(2), "DataVersion": Int(data_version),
        "Width": Short(w), "Height": Short(h), "Length": Short(l),
        "Offset": IntArray([0, 0, 0]),
        "PaletteMax": Int(len(palette)),
        "Palette": {k: Int(v) for k, v in palette.items()},
        "BlockData": ByteArray(bytes(data)),
        "BlockEntities": TList(T_COMPOUND, bes),
        "Metadata": {"WEOffsetX": Int(x0 - circuit.spawn[0]), "WEOffsetY": Int(y0 - circuit.spawn[1]),
                     "WEOffsetZ": Int(z0 - circuit.spawn[2])},
    }
    with gzip.open(path, "wb") as f:
        f.write(nbt_bytes(root, "Schematic"))
    return path
