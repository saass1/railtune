"""Minecraft Java dunya yazici: bolgeler (.mca), varliklar, level.dat, kaynak paketi."""
import gzip
import io
import json
import os
import random
import struct
import sys
import time
import zipfile
import zlib
from collections import defaultdict

from . import imza
from .instruments import AIR, blk
from .nbt import (Byte, Double, Float, Int, IntArray, Long, LongArray, Short, TList,
                  T_COMPOUND, T_DOUBLE, T_FLOAT, T_STRING, nbt_bytes)

MIN_Y = -64
BEDROCK, DIRT, GRASS = blk("bedrock"), blk("dirt"), blk("grass_block")

# Worlds older than this DataVersion keep the pack at the save root
# (resources.zip). Current Minecraft moves that file into resourcepacks/ while
# upgrading the world and aborts if both copies exist - so exactly one copy is
# written, never both.
PACK_FOLDER_DATA_VERSION = 4700
DEFAULT_DATA_VERSION = 3337         # opens in this and every newer version
DEFAULT_VERSION_NAME = "1.19.4"


def _pack(indices, palette_len):
    bits = max(4, (palette_len - 1).bit_length())
    per_long = 64 // bits
    out = []
    for i in range(0, len(indices), per_long):
        v = 0
        for j, idx in enumerate(indices[i:i + per_long]):
            v |= idx << (j * bits)
        if v >= 1 << 63:
            v -= 1 << 64
        out.append(v)
    return LongArray(out)


def _section(sy, cblocks, ground):
    palette = [AIR]
    pindex = {AIR: 0}
    arr = [0] * 4096

    def put(lx, ly, lz, st):
        if st not in pindex:
            pindex[st] = len(palette)
            palette.append(st)
        arr[(ly * 16 + lz) * 16 + lx] = pindex[st]

    if ground:
        for lz in range(16):
            for lx in range(16):
                put(lx, 0, lz, BEDROCK)
                put(lx, 1, lz, DIRT)
                put(lx, 2, lz, DIRT)
                put(lx, 3, lz, GRASS)
    for (lx, ly, lz), st in cblocks.items():
        put(lx, ly, lz, st)
    pal_nbt = []
    for name, props in palette:
        e = {"Name": name}
        if props:
            e["Properties"] = {k: v for k, v in props}
        pal_nbt.append(e)
    bs = {"palette": TList(T_COMPOUND, pal_nbt)}
    if len(palette) > 1:
        bs["data"] = _pack(arr, len(palette))
    return {"Y": Byte(sy), "block_states": bs, "biomes": {"palette": TList(T_STRING, ["minecraft:plains"])}}


def make_chunk(cx, cz, by_section, data_version, block_entities=()):
    lowest = MIN_Y >> 4
    sections = [_section(lowest, by_section.get(lowest, {}), True)]
    for sy in sorted(s for s in by_section if s != lowest):
        sections.append(_section(sy, by_section[sy], False))
    chunk = {
        "DataVersion": Int(data_version),
        "xPos": Int(cx), "zPos": Int(cz), "yPos": Int(lowest),
        "Status": "minecraft:full",
        "LastUpdate": Long(0), "InhabitedTime": Long(0),
        "isLightOn": Byte(0),
        "sections": TList(T_COMPOUND, sections),
        "block_entities": TList(T_COMPOUND, list(block_entities)),
        "fluid_ticks": TList(T_COMPOUND, []),
        "block_ticks": TList(T_COMPOUND, []),
        "structures": {"References": {}, "starts": {}},
    }
    return nbt_bytes(chunk)


def write_region(path, payloads):
    header = bytearray(8192)
    body = bytearray()
    sector = 2
    now = int(time.time())
    for idx in sorted(payloads):
        comp = zlib.compress(payloads[idx])
        data = struct.pack(">IB", len(comp) + 1, 2) + comp
        nsec = (len(data) + 4095) // 4096
        data += b"\0" * (nsec * 4096 - len(data))
        header[idx * 4:idx * 4 + 4] = struct.pack(">I", (sector << 8) | nsec)
        header[4096 + idx * 4:4096 + idx * 4 + 4] = struct.pack(">I", now)
        body += data
        sector += nsec
    with open(path, "wb") as f:
        f.write(header)
        f.write(body)


def _uuid():
    vals = [random.getrandbits(32) for _ in range(4)]
    return IntArray([v - (1 << 32) if v >= 1 << 31 else v for v in vals])


def _entity_nbt(kind, pos):
    x, y, z = pos
    return {
        "id": "minecraft:" + kind,
        "Pos": TList(T_DOUBLE, [Double(x), Double(y), Double(z)]),
        "Motion": TList(T_DOUBLE, [Double(0), Double(0), Double(0)]),
        "Rotation": TList(T_FLOAT, [Float(-90.0), Float(0.0)]),
        "FallDistance": Float(0.0), "Fire": Short(-1), "Air": Short(300),
        "OnGround": Byte(0), "Invulnerable": Byte(0), "PortalCooldown": Int(0),
        "UUID": _uuid(),
    }


def write_world(folder, level_name, blocks, spawn, data_version=DEFAULT_DATA_VERSION,
                version_name=DEFAULT_VERSION_NAME, block_entities=None, entities=()):
    chunks = defaultdict(lambda: defaultdict(dict))
    for (x, y, z), st in blocks.items():
        if y < MIN_Y:
            raise ValueError("Dunyanin altina blok yazilamaz: %d" % y)
        if st == AIR:
            continue
        chunks[(x >> 4, z >> 4)][y >> 4][(x & 15, y & 15, z & 15)] = st
    be_chunks = defaultdict(list)
    for (x, y, z), event_name in (block_entities or {}).items():
        if isinstance(event_name, dict):            # ready-made, such as the signature
            be_chunks[(x >> 4, z >> 4)].append(dict(event_name, x=Int(x), y=Int(y), z=Int(z)))
            continue
        be_chunks[(x >> 4, z >> 4)].append({
            "id": "minecraft:skull", "x": Int(x), "y": Int(y), "z": Int(z),
            "note_block_sound": "railtune:" + event_name,
        })
    regions = defaultdict(dict)
    for (cx, cz), by_section in chunks.items():
        regions[(cx >> 5, cz >> 5)][(cx & 31) + (cz & 31) * 32] = make_chunk(
            cx, cz, by_section, data_version, be_chunks.get((cx, cz), ()))
    os.makedirs(os.path.join(folder, "region"), exist_ok=True)
    for (rx, rz), payloads in regions.items():
        write_region(os.path.join(folder, "region", "r.%d.%d.mca" % (rx, rz)), payloads)

    if entities:
        ent_chunks = defaultdict(list)
        for kind, pos in entities:
            ent_chunks[(int(pos[0]) >> 4, int(pos[2]) >> 4)].append(_entity_nbt(kind, pos))
        ent_regions = defaultdict(dict)
        for (cx, cz), ents in ent_chunks.items():
            ent_regions[(cx >> 5, cz >> 5)][(cx & 31) + (cz & 31) * 32] = nbt_bytes({
                "DataVersion": Int(data_version),
                "Position": IntArray([cx, cz]),
                "Entities": TList(T_COMPOUND, ents),
            })
        os.makedirs(os.path.join(folder, "entities"), exist_ok=True)
        for (rx, rz), payloads in ent_regions.items():
            write_region(os.path.join(folder, "entities", "r.%d.%d.mca" % (rx, rz)), payloads)

    flat = {
        "type": "minecraft:overworld",
        "generator": {
            "type": "minecraft:flat",
            "settings": {
                "biome": "minecraft:plains", "features": Byte(0), "lakes": Byte(0),
                "layers": TList(T_COMPOUND, [
                    {"block": "minecraft:bedrock", "height": Int(1)},
                    {"block": "minecraft:dirt", "height": Int(2)},
                    {"block": "minecraft:grass_block", "height": Int(1)},
                ]),
                "structure_overrides": TList(T_STRING, []),
            },
        },
    }
    nether = {"type": "minecraft:the_nether",
              "generator": {"type": "minecraft:noise", "settings": "minecraft:nether",
                            "biome_source": {"type": "minecraft:multi_noise", "preset": "minecraft:nether"}}}
    end = {"type": "minecraft:the_end",
           "generator": {"type": "minecraft:noise", "settings": "minecraft:end",
                         "biome_source": {"type": "minecraft:the_end"}}}
    rules = {"doDaylightCycle": "false", "doWeatherCycle": "false", "doMobSpawning": "false",
             "spawnRadius": "0", "keepInventory": "true"}
    data = {
        "version": Int(19133), "initialized": Byte(1), "LevelName": level_name,
        "GameType": Int(1), "Difficulty": Byte(0), "DifficultyLocked": Byte(0), "hardcore": Byte(0),
        "allowCommands": Byte(1), "DataVersion": Int(data_version),
        "Version": {"Id": Int(data_version), "Name": version_name, "Series": "main", "Snapshot": Byte(0)},
        "SpawnX": Int(spawn[0]), "SpawnY": Int(spawn[1]), "SpawnZ": Int(spawn[2]),
        "SpawnAngle": Float(-90.0),
        "Time": Long(0), "DayTime": Long(6000), "LastPlayed": Long(int(time.time() * 1000)),
        "raining": Byte(0), "rainTime": Int(0), "thundering": Byte(0), "thunderTime": Int(0),
        "clearWeatherTime": Int(0),
        "WorldGenSettings": {"bonus_chest": Byte(0), "seed": Long(0), "generate_features": Byte(0),
                             "dimensions": {"minecraft:overworld": flat, "minecraft:the_nether": nether,
                                            "minecraft:the_end": end}},
        "GameRules": rules,
        "DataPacks": {"Enabled": TList(T_STRING, ["vanilla"]), "Disabled": TList(T_STRING, [])},
        "WasModded": Byte(0),
        "ServerBrands": TList(T_STRING, ["vanilla"]),
    }
    with gzip.open(os.path.join(folder, "level.dat"), "wb") as f:
        f.write(nbt_bytes({"Data": data}))


def _asset_root():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_resource_pack(quiet_minecart=False, mix=None):
    """Return resources.zip bytes, or None when the world needs no pack."""
    mix_events = {}
    if mix is not None:
        from . import mix as mix_mod
        mix_events = mix_mod.sound_events(mix)
    if not quiet_minecart and not mix_events:
        return None
    parts = []
    if mix_events:
        parts.append("ses seviyeleri")
    if quiet_minecart:
        parts.append("sessiz minecart")
    # Three spellings of the same wide range: old, 1.20.2+ and 1.21.9+.
    pack_meta = {"pack": {"pack_format": 15, "supported_formats": {"min_inclusive": 15, "max_inclusive": 9999},
                          "min_format": 15, "max_format": 9999,
                          "description": "Railtune - " + ", ".join(parts)}}
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("pack.mcmeta", json.dumps(pack_meta, ensure_ascii=False, indent=2))
        defs = dict(mix_events)
        if quiet_minecart:
            # Replacing a vanilla sound event with an empty list silences it.
            silent = {"replace": True, "sounds": []}
            defs.update({ev: silent for ev in ("entity.minecart.riding", "entity.minecart.inside",
                                               "entity.minecart.inside.underwater")})
        if defs:
            archive.writestr("assets/minecraft/sounds.json", json.dumps(defs, indent=2))
        if mix is not None:
            from . import sounds
            for name in mix.custom_files():
                archive.writestr("assets/railtune/sounds/custom/%s.ogg" % name, sounds.ogg_bytes(name))
    return packed.getvalue()


def write_resource_pack(world_folder, data, data_version=DEFAULT_DATA_VERSION, log=print):
    if data_version >= PACK_FOLDER_DATA_VERSION:
        pack_dir = os.path.join(world_folder, "resourcepacks")
        os.makedirs(pack_dir, exist_ok=True)
        path = os.path.join(pack_dir, "resources.zip")
    else:
        path = os.path.join(world_folder, "resources.zip")
    with open(path, "wb") as target:
        target.write(data)
    log("Dunya kaynak paketi eklendi (otomatik yuklenir): " + path)
    return path
