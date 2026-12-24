"""Mikser: nota bloklarina ses seviyesi vermek.

Nota blogunun kendi ses ayari yoktur, ama dunyanin kaynak paketi her nota
blogu enstrumaninin sesini (sound event) yeniden tanimlayabilir: hangi dosyayi,
hangi seviyede calacagini. Minecart sesini kapatan yontemin aynisi.

* Her parcanin (vokal, melodi, eslik, bas, davul) bir hedef seviyesi vardir.
* Ayni tini iki parcada farkli seviyede gerekiyorsa (or. melodide ve eslikte
  harp) sarkida kullanilmayan bir enstruman yuvasi (inek cani, banjo, bit...)
  o tininin kisik kopyasi yapilir. Ozel sesler (pad, alkis) de bu bos yuvalardan
  calar; boylece oyuncu kafasi gerekmez.

Minecraft'ta bir nota blogu sesi 3.0 siddetle calar; paketteki volume v ile
siddet 3v olur (1'de kirpilir) ve ses attenuation_distance blokta dogrusal
azalir. 48 blok mesafeyi koruyup duyulan seviye min(1, 3v) * (1 - d/48) olur.
"""
from dataclasses import dataclass, field

from . import sounds
from .instruments import CUSTOM, LOUDNESS_DB, PERCUSSION

RANGE = 48.0
# Wanted loudness per part, on a scale where 1.0 is a harp block right beside you.
# Each timbre's own loudness is taken out first (LOUDNESS_DB), so these numbers
# mean the same thing for a flute and for a guitar.
TARGET = {"vokal": 0.74, "melodi": 0.64, "eslik": 0.30, "bas": 0.44}
# Behind a singer the band steps back further, or the words drown in it.
BEHIND_SINGER = {"eslik": 0.17, "bas": 0.27}
DRUM_TARGET = {"basedrum": 0.40, "snare": 0.27, "hat": 0.13, "custom_clap": 0.25, "custom_snap": 0.15}
ECHO_LEVELS = {0: 1.0, 1: 0.45, 2: 0.24}   # re-strikes that sustain a long note
SOFT_LEVEL = 0.55       # softly played notes
DOUBLE_LEVEL = 0.34     # second timbre under the tune
MAX_BOOST = 1.5         # overall gain when nothing would clip
# Spare slots, least musically useful first. Trumpets are left alone (their
# sound events are new and may differ between versions), drums keep their roles.
SLOT_POOL = ["cow_bell", "banjo", "bit", "didgeridoo", "iron_xylophone", "xylophone", "chime",
             "pling", "guitar", "bell", "harp", "flute", "bass"]
MIXABLE = set(SLOT_POOL) | {"basedrum", "snare", "hat"}
FALLBACK = {"custom_pad": "harp", "custom_clap": "snare", "custom_snap": "hat"}


@dataclass
class Voice:
    slot: str            # note-block instrument whose block and sound event carry it
    voice: str           # what it sounds like (instrument or custom_*)
    lane: str
    target: float
    source: str          # sound file id in the pack
    custom: str = None   # custom sound name when the file comes from sounds.py
    distance: float = 6.0
    echo: bool = False
    detail: str = ""     # "uzatma", "hafif", "ikinci ses"
    volume: float = 1.0 / 3.0
    hits: int = 0


@dataclass
class Mix:
    voices: dict = field(default_factory=dict)     # slot -> Voice
    aliases: int = 0
    fallbacks: list = field(default_factory=list)
    natural: bool = False    # every block as loud as in the plain game

    def custom_files(self):
        return sorted({v.custom for v in self.voices.values() if v.custom})

    def heard(self, slot):
        """Loudness at the listener (for the preview)."""
        v = self.voices.get(slot)
        if v is None:
            return 1.0
        return _heard(v.volume, v.distance)


def _heard(volume, distance):
    loud = 3.0 * volume
    return min(1.0, loud) * max(0.0, 1.0 - distance / (RANGE * max(1.0, loud)))


def _volume_for(target, distance):
    """Smallest pack volume that is heard at `target` from `distance`."""
    fall = max(0.25, 1.0 - distance / RANGE)
    if target <= fall:
        return max(0.03, target / fall / 3.0)
    # louder than a vanilla block at this distance: stretch the range instead
    need = distance / (RANGE * max(1e-3, 1.0 - target)) / 3.0
    return max(1.0 / 3.0, min(1.0, need))


def _target(inst, lane, sung=False):
    wanted = DRUM_TARGET.get(inst, 0.3) if inst in PERCUSSION else TARGET.get(lane, 0.5)
    if sung and inst not in PERCUSSION:
        wanted = BEHIND_SINGER.get(lane, wanted)
    return wanted * 10 ** (-LOUDNESS_DB.get(inst, 0.0) / 20.0)


def _tier(h):
    """(factor, importance rank, label) of a hit inside its part."""
    if h.echo:
        return ECHO_LEVELS[int(h.echo)], 2 + int(h.echo), "uzatma"
    if h.double:
        return DOUBLE_LEVEL, 2, "ikinci ses"
    if h.soft:
        return SOFT_LEVEL, 1, "hafif"
    return 1.0, 0, ""


def assign(arrangement, available=None, natural=False):
    """Give every hit a slot; rewrites h.inst to the slot and keeps h.voice.

    natural: no balancing at all, only the listener's own part levels count.
    """
    available = sounds.available() if available is None else available
    hits = [h for _, hs in arrangement.steps for h in hs]
    for h in hits:
        h.voice = h.inst
    used = {h.inst for h in hits if not h.inst.startswith("custom_")}
    free = [s for s in SLOT_POOL if s not in used]
    mix = Mix(natural=natural)

    # custom sounds that cannot be made or placed fall back to vanilla
    for h in hits:
        if h.voice.startswith("custom_"):
            name = CUSTOM[h.voice]
            if name not in available:
                h.voice = FALLBACK[h.voice]
                used.add(h.voice)
    free = [s for s in SLOT_POOL if s not in used]

    groups = {}
    for h in hits:
        factor, rank, detail = _tier(h)
        key = (voice_lane(h), rank, round(factor * h.level, 2), detail)
        groups.setdefault(key, []).append(h)
    primary = {}
    soft_hat = "hat" in available
    # One overall gain: as loud as possible without pushing any voice past the
    # game's maximum, because clipping there would undo the balance.
    sung = any(h.lane == "vokal" for h in hits)
    top = max((_target(v, lane, sung) * f for ((v, lane), _, f, _) in groups), default=1.0)
    scale = min(MAX_BOOST, 0.84 / top) if top > 0 else 1.0
    for ((voice, lane), rank, factor, detail), hs in sorted(groups.items(), key=lambda kv: (kv[0][1], -len(kv[1]))):
        echo = detail == "uzatma"
        target = factor if natural else _target(voice, lane, sung) * factor * scale
        if voice.startswith("custom_"):
            if not free:
                mix.fallbacks.append(voice)
                slot = FALLBACK[voice]
                for h in hs:
                    h.voice = slot
                if slot not in mix.voices:
                    mix.voices[slot] = Voice(slot, slot, lane, _target(slot, lane) * scale,
                                             sounds.vanilla_name(slot))
            else:
                slot = free.pop(0)
                name = CUSTOM[voice]
                mix.voices[slot] = Voice(slot, voice, lane, target, "railtune:custom/" + name, custom=name)
        elif voice not in primary:
            # Copper trumpets have no volume entry of their own here; a spare slot
            # playing the trumpet sample can be levelled like everything else.
            borrowed = voice not in MIXABLE and bool(free)
            slot = free.pop(0) if borrowed else voice
            primary[voice] = slot
            if voice in MIXABLE or borrowed:
                if voice == "hat" and soft_hat:
                    mix.voices[slot] = Voice(slot, voice, lane, target, "railtune:custom/hat", custom="hat")
                else:
                    mix.voices[slot] = Voice(slot, voice, lane, target, sounds.vanilla_name(voice))
        else:
            # Share a slot that already carries this timbre at nearly this level,
            # else borrow a spare one, else take the nearest level there is.
            same = [v for v in mix.voices.values() if v.voice == voice]
            near = min(same, key=lambda v: abs(v.target - target), default=None)
            if near is None:
                slot = primary[voice]
            elif abs(near.target - target) <= 0.2 * max(near.target, target):
                slot = near.slot
            elif free:
                slot = free.pop(0)
                source = near.source if near.custom else sounds.vanilla_name(voice)
                mix.voices[slot] = Voice(slot, voice, lane, target, source, custom=near.custom, echo=echo)
                mix.aliases += 1
            else:
                slot = near.slot
                if rank >= 2 and near.target > 1.6 * target:
                    for h in hs:      # drop quiet extras rather than shout them
                        h.count = 0
        if slot in mix.voices:
            mix.voices[slot].detail = mix.voices[slot].detail or detail
        for h in hs:
            h.inst = slot
            if slot in mix.voices:
                mix.voices[slot].hits += h.count
    if any(h.count == 0 for h in hits):
        arrangement.steps = [(t, [h for h in hs if h.count > 0]) for t, hs in arrangement.steps]
        arrangement.steps = [(t, hs) for t, hs in arrangement.steps if hs]
    arrangement.mix = mix
    return mix


def voice_lane(h):
    return (h.voice, "ritim" if h.voice in PERCUSSION else h.lane)


def finish(mix, circuit, mode):
    """Set volumes from where the notes actually ended up."""
    sums = {}
    for (x, y, z), (inst, _) in circuit.note_meta.items():
        if mode == "cart":
            d = (z * z + 2.0) ** 0.5 + 1.5      # beside the rail, plus the cart's lag
        else:
            d = 5.0                              # walking listener: roughly beside the line
        s = sums.setdefault(inst, [0.0, 0])
        s[0] += d
        s[1] += 1
    for slot, v in mix.voices.items():
        if slot in sums:
            v.distance = sums[slot][0] / sums[slot][1]
        # A third in the pack, heard over 48 blocks, is exactly the unmodified game.
        v.volume = min(1.0, v.target / 3.0) if mix.natural else _volume_for(v.target, v.distance)
    return mix


def sound_events(mix):
    """Entries for assets/minecraft/sounds.json."""
    out = {}
    for slot, v in mix.voices.items():
        out["block.note_block." + slot] = {
            "replace": True,
            "subtitle": "subtitles.block.note_block.note",
            "sounds": [{"name": v.source, "volume": round(v.volume, 3),
                        "attenuation_distance": int(RANGE)}],
        }
    return out


def describe(mix):
    from .instruments import INSTRUMENT_NAMES_TR as N
    rows = []
    for slot, v in sorted(mix.voices.items(), key=lambda kv: -kv[1].hits):
        name = N.get(v.voice, v.voice)
        where = "" if slot == v.voice else " (%s yuvasinda)" % N.get(slot, slot)
        if v.detail:
            name += " " + v.detail
        rows.append("%s/%s%s: %%%d" % (v.lane, name, where, round(100 * mix.heard(slot))))
    return rows

