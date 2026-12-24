"""Nota blogu enstrumanlari, GM program eslemesi ve register merdivenleri."""


def blk(name, **props):
    return ("minecraft:" + name, tuple(sorted((k, str(v)) for k, v in props.items())))


AIR = blk("air")
STONE = blk("stone")

# enstruman: (en dusuk MIDI notasi [nota=0 = F#], altina konacak blok)
INSTR = {
    "harp": (54, blk("dirt")),
    "bass": (30, blk("oak_planks")),
    "guitar": (42, blk("white_wool")),
    "flute": (66, blk("clay")),
    "bell": (78, blk("gold_block")),
    "chime": (78, blk("packed_ice")),
    "xylophone": (78, blk("bone_block", axis="y")),
    "iron_xylophone": (54, blk("iron_block")),
    "cow_bell": (66, blk("soul_sand")),
    "didgeridoo": (30, blk("pumpkin")),
    "bit": (54, blk("emerald_block")),
    "banjo": (54, blk("hay_block", axis="y")),
    "pling": (54, blk("glowstone")),
    # Java 26.1+ copper-family trumpets; oxidation lowers the range an octave.
    "trumpet": (54, blk("copper_block")),
    "trumpet_exposed": (54, blk("exposed_copper")),
    "trumpet_weathered": (42, blk("weathered_copper")),
    "trumpet_oxidized": (42, blk("oxidized_copper")),
    "basedrum": (None, blk("stone")),
    "snare": (None, blk("sand")),
    "hat": (None, blk("glass")),
    "custom_clap": (None, blk("dirt")),
    "custom_snap": (None, blk("dirt")),
    # soft pad for chords; plays through a spare note-block slot (see mix.py)
    "custom_pad": (54, blk("dirt")),
}
PERCUSSION = {"basedrum", "snare", "hat", "custom_clap", "custom_snap"}
CUSTOM = {"custom_clap": "clap", "custom_snap": "snap", "custom_pad": "pad"}

# Note Block Studio instrument ids (vanilla order).
NBS_ORDER = ["harp", "bass", "basedrum", "snare", "hat", "guitar", "flute", "bell", "chime",
             "xylophone", "iron_xylophone", "cow_bell", "didgeridoo", "bit", "banjo", "pling"]

# Minecraft sound file per instrument (for the audio preview).
SOUND_FILE = {
    "harp": "harp2", "bass": "bass", "basedrum": "bd", "snare": "snare", "hat": "hat",
    "guitar": "guitar", "flute": "flute", "bell": "bell", "chime": "icechime",
    "xylophone": "xylobone", "iron_xylophone": "iron_xylophone", "cow_bell": "cow_bell",
    "didgeridoo": "didgeridoo", "bit": "bit", "banjo": "banjo", "pling": "pling",
    "trumpet": "trumpet", "trumpet_exposed": "trumpet_exposed",
    "trumpet_weathered": "trumpet_weathered", "trumpet_oxidized": "trumpet_oxidized",
}


def in_range(inst, n):
    lo = INSTR[inst][0]
    return lo is not None and lo <= n <= lo + 24


def program_to_instrument(p):
    # GM electric pianos fit Minecraft's Pling timbre better than the
    # acoustic harp, while harpsichord/clavinet benefit from plucky voices.
    if p in (4, 5):
        return "pling"
    if p == 6:
        return "guitar"
    if p == 7:
        return "bit"
    if p <= 3:
        return "harp"
    if p in (8, 9, 10):
        return "bell"
    if p == 11:
        return "iron_xylophone"
    if p in (12, 13):
        return "xylophone"
    if p == 14:
        return "chime"
    if p == 15:
        return "harp"
    if 16 <= p <= 23:
        return "pling"
    if 24 <= p <= 31:
        return "guitar"
    if 32 <= p <= 39:
        return "bass"
    if p == 56:
        return "trumpet"
    if p in (57, 60, 61):
        return "trumpet_weathered" if p == 57 else "trumpet"
    if p == 58:
        return "trumpet_oxidized"
    if p == 59:
        return "trumpet_exposed"
    if p in (62, 63):
        return "bit"
    if 40 <= p <= 63:
        return "harp"
    if 64 <= p <= 79:
        return "flute"
    if 80 <= p <= 87:
        return "bit"
    if 88 <= p <= 95:
        return "pling"
    if p in (105, 106, 107):
        return "banjo"
    if p == 108:
        return "iron_xylophone"
    if p == 112:
        return "bell"
    if p == 113:
        return "cow_bell"
    if p == 114:
        return "iron_xylophone"
    return "harp"


# Register ladders: low -> high companions with a related timbre, used when a
# part is wider than one instrument's two octaves. The preferred instrument
# keeps as much of the part as it can; companions only cover the rest.
LADDERS = {
    "harp": ["bass", "harp", "bell"],
    "pling": ["bass", "pling", "bell"],
    "guitar": ["bass", "guitar", "harp", "bell"],
    "bass": ["didgeridoo", "bass", "guitar"],
    "bell": ["harp", "bell"],
    "chime": ["harp", "chime"],
    "xylophone": ["iron_xylophone", "xylophone"],
    "iron_xylophone": ["bass", "iron_xylophone", "xylophone"],
    "flute": ["guitar", "harp", "flute", "bell"],
    "bit": ["didgeridoo", "bit", "bell"],
    "banjo": ["bass", "banjo", "bell"],
    "cow_bell": ["harp", "cow_bell", "bell"],
    "didgeridoo": ["didgeridoo", "bass", "guitar"],
    "trumpet": ["trumpet_oxidized", "trumpet", "flute"],
    "trumpet_exposed": ["trumpet_oxidized", "trumpet_exposed", "flute"],
    "trumpet_weathered": ["trumpet_oxidized", "trumpet_weathered", "trumpet", "flute"],
    "trumpet_oxidized": ["trumpet_oxidized", "trumpet_weathered", "trumpet"],
}

INSTRUMENT_NAMES_TR = {
    "harp": "harp", "bass": "kontrbas", "guitar": "gitar", "flute": "flut", "bell": "can",
    "chime": "cam cani", "xylophone": "ksilofon", "iron_xylophone": "demir ksilofon",
    "cow_bell": "inek cani", "didgeridoo": "didgeridoo", "bit": "bit", "banjo": "banjo",
    "pling": "pling", "trumpet": "trompet", "trumpet_exposed": "trompet (eskimis)",
    "trumpet_weathered": "trombon", "trumpet_oxidized": "tuba", "basedrum": "bas davul",
    "snare": "trampet", "hat": "hi-hat", "custom_clap": "alkis", "custom_snap": "siklatma", "custom_pad": "yumusak pad",
}


def sustained_program(p):
    """Strings, organ, pads and winds: long notes may be re-struck (tremolo)."""
    return 16 <= p <= 23 or 40 <= p <= 79 or 88 <= p <= 95


DRUMS = {
    35: ("basedrum", 0), 36: ("basedrum", 0),
    38: ("snare", 12), 40: ("snare", 12), 39: ("snare", 18), 37: ("hat", 6),
    41: ("basedrum", 4), 43: ("basedrum", 7), 45: ("basedrum", 10), 47: ("basedrum", 13),
    48: ("basedrum", 16), 50: ("basedrum", 16),
    42: ("hat", 18), 44: ("hat", 18), 46: ("hat", 8),
    49: ("hat", 24), 57: ("hat", 24), 51: ("hat", 20), 59: ("hat", 20), 52: ("hat", 22), 55: ("hat", 22),
    53: ("hat", 16), 54: ("hat", 20), 56: ("snare", 20), 58: ("snare", 4),
    60: ("hat", 12), 61: ("hat", 10), 62: ("snare", 16), 63: ("snare", 14), 64: ("snare", 10),
    69: ("hat", 23), 70: ("hat", 21), 80: ("hat", 24), 81: ("hat", 24),
    75: ("custom_clap", 12), 76: ("custom_snap", 12),
}

# How loud each vanilla sample is compared with the harp (dB, A-weighted energy
# of the first 0.3 s). The mixer levels these out; otherwise a flute drowns a
# guitar by 12 dB for no musical reason.
LOUDNESS_DB = {
    "harp": 0.0, "bass": -4.7, "basedrum": -4.9, "snare": -0.6, "hat": -3.3, "guitar": -4.6,
    "flute": 7.2, "bell": 1.1, "chime": -1.3, "xylophone": -3.8, "iron_xylophone": 3.9,
    "cow_bell": 8.2, "didgeridoo": -2.1, "bit": -3.7, "banjo": 4.7, "pling": 6.0,
    "trumpet": 7.4, "trumpet_exposed": 8.5, "trumpet_weathered": 5.7, "trumpet_oxidized": 2.0,
}

# Layering: a second, quiet timbre under the tune makes one block sound fuller.
# instrument -> [(partner, semitones up)], first one whose range fits is used.
DOUBLES = {
    "harp": [("bell", 12), ("guitar", 0)],
    "flute": [("harp", -12)],          # the octave most voices really sing in
    "guitar": [("harp", 0), ("harp", 12)],
    "pling": [("bell", 12), ("harp", 0)],
    "bit": [("bell", 12), ("harp", 0)],
    "iron_xylophone": [("bell", 12), ("harp", 0)],
    "banjo": [("harp", 0)],
    "bell": [("harp", -12), ("flute", 0)],
    "chime": [("harp", -12), ("bell", 0)],
    "trumpet": [("flute", 0), ("harp", 0)],
}
