"""Aranjor: nota olaylarini nota blogu partilerine cevirir.

Muzisyen gibi davranir: her partiyi (kanal + program) butun olarak inceler,
gerekirse 2-3 register bandina boler (ornek: piyano sol el -> kontrbas, sag el ->
harp), her banda sabit bir enstruman ve oktav kaydirmasi verir ki melodinin
sekli bozulmasin. Zamanlamayi redstone izgarasina oturtur ve ayni anda calan
nota sinirinda melodi ile basi korur.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from . import groove, reduce, sade
from .instruments import (DOUBLES, DRUMS, INSTR, INSTRUMENT_NAMES_TR, LADDERS, PERCUSSION,
                          in_range, program_to_instrument, sustained_program)

LANES = ("vokal", "melodi", "eslik", "bas", "ritim")
ACCOMPANIMENT = ("melodi", "eslik")
MELODY_WORDS = re.compile(r"melod|lead|vocal|voice|solo|sing", re.I)
SHIFTS = (0, 12, -12, 24, -24, 36, -36)


@dataclass
class Options:
    speed: float = 1.0
    auto_speed: bool = True
    max_seconds: float = 0.0
    start: float = 0.0           # only play this stretch of the song (seconds, song time)
    end: float = 0.0             # 0 = to the end
    plain_blocks: bool = False   # no oxidising copper (survival worlds)
    game_sounds: bool = True     # only the game's own note-block sounds
    backing: int = 0             # most backing notes at one moment under a singer (0 = all)
    snap_voice: bool = True      # the singer keeps to the same sixteenths as the band
    skip_channels: frozenset = frozenset()
    no_drums: bool = False
    max_poly: int = 12           # per lane and redstone step
    transpose: int = 0
    split_parts: bool = True
    tremolo: bool = False
    accents: bool = False
    lead_focus: bool = True      # thin accompaniment that masks the sung melody
    beat_grid: bool = False      # find the song's beat and lock notes to it (audio input)
    natural: bool = False        # every note as loud as in the plain game, no balancing or extra notes
    simple: bool = False         # one tune, small chords, one bass note, few drums (audio input)
    chords: bool = False         # replace busy accompaniment by chords + handed-off tune
    soft_drums: bool = False     # thinner, softer percussion
    pad: bool = False            # chords on the soft pad sound (else harp)
    mix: bool = True             # per-part volumes through the world's resource pack
    # The options below need the mixer: without it every block is equally loud.
    dynamics: bool = True        # softly played notes sound softer
    sustain: bool = True         # held strings/winds/voices fade out through quiet re-strikes
    layer: str = "auto"          # quiet second timbre under the tune: "auto" (sparse songs), "on", "off"
    instruments: dict = field(default_factory=dict)   # channel -> note-block instrument
    roles: dict = field(default_factory=dict)         # channel -> lane
    levels: dict = field(default_factory=dict)        # channel -> loudness factor


@dataclass
class Hit:
    tick: int
    inst: str
    note: int          # 0-24 note-block pitch
    lane: str
    prio: float
    channel: int
    pitch: int = 0     # sounding MIDI pitch (for previews / exports)
    count: int = 1     # 2 = accent (two identical blocks)
    voice: str = ""    # sound actually heard when inst is a borrowed slot (mix.py)
    echo: int = 0      # quiet re-strike that sustains a long note (1 = near, 2 = tail)
    soft: bool = False # played clearly softer than the rest of its part
    double: bool = False  # quiet second timbre under a melody note
    level: float = 1.0 # the listener's own setting for this part


@dataclass
class Band:
    lo: int            # lowest source pitch in band (inclusive)
    hi: int            # highest source pitch (inclusive)
    inst: str
    shift: int         # octave shift applied (semitones)
    notes: int = 0
    folded: int = 0


@dataclass
class Arrangement:
    steps: list                                   # [(tick, [Hit, ...]), ...] sorted
    speed: float
    report: dict = field(default_factory=dict)

    @property
    def duration(self):
        return (self.steps[-1][0] + 1) / 10.0 if self.steps else 0.0

    def lanes(self):
        used = []
        for _, hits in self.steps:
            for h in hits:
                if h.lane not in used:
                    used.append(h.lane)
        return [l for l in LANES if l in used]


# --------------------------------------------------------------------------
# Tempo: redstone grid fit
# --------------------------------------------------------------------------

def _grid_error(times, speed):
    if not times:
        return 0.0
    err = 0.0
    for t in times:
        x = t / speed * 10.0
        err += abs(x - int(x + 0.5))
    return err / len(times)


def suggest_speed(times, base=1.0, spread=0.10):
    """Search a small tempo change that lands onsets on whole redstone ticks."""
    uniq = sorted(set(round(t, 3) for t in times))
    if len(uniq) < 8:
        return base, _grid_error(uniq, base), _grid_error(uniq, base)
    before = _grid_error(uniq, base)
    best, best_cost = base, before
    steps = int(spread / 0.002)
    for i in range(-steps, steps + 1):
        s = base * (1.0 + i * 0.002)
        cost = _grid_error(uniq, s) + 0.4 * abs(s / base - 1.0)
        if cost < best_cost - 1e-9:
            best, best_cost = s, cost
    after = _grid_error(uniq, best)
    # Only worth a tempo change when it clearly tightens the rhythm.
    if after > before * 0.75:
        return base, before, before
    return best, before, after


# --------------------------------------------------------------------------
# Part planning: bands, instruments and octave shifts
# --------------------------------------------------------------------------

class _Hist:
    def __init__(self, pitches):
        self.prefix = [0] * 130
        counts = Counter(pitches)
        acc = 0
        for p in range(129):
            acc += counts.get(p, 0)
            self.prefix[p + 1] = acc

    def count(self, lo, hi):
        lo, hi = max(lo, 0), min(hi, 128)
        if hi < lo:
            return 0
        return self.prefix[hi + 1] - self.prefix[lo]


def _best_shift(hist, inst, lo, hi):
    """Most notes of pitch range [lo, hi] that fit inst after one octave shift."""
    base = INSTR[inst][0]
    best = (-1, 0)
    for s in SHIFTS:
        # source pitch p fits when base <= p + s <= base + 24
        n = hist.count(max(lo, base - s), min(hi, base + 24 - s))
        if n > best[0]:
            best = (n, s)
    return best


def _score(bands_cov, total, pref):
    """Coverage minus musical costs: octave shifts, register jumps, timbre changes."""
    cov = sum(c for c, _, _ in bands_cov)
    shifts = [s for _, s, _ in bands_cov]
    cost = 0.006 * sum(abs(s) // 12 for s in shifts)
    cost += 0.02 * sum(abs(b - a) // 12 for a, b in zip(shifts, shifts[1:]))
    bonus = 0.004 if any(inst == pref for _, _, inst in bands_cov) else 0.0
    return cov + total * (bonus - cost), cov


def _crossing_rate(seq, bands):
    """Share of stepwise melodic moves (<= a fifth) that change band."""
    if len(bands) < 2 or len(seq) < 2:
        return 0.0
    def band_index(p):
        for i, b in enumerate(bands):
            if b.lo <= p <= b.hi:
                return i
        return len(bands) - 1
    steps = crossings = 0
    for (t0, p0), (t1, p1) in zip(seq, seq[1:]):
        if t1 - t0 < 1e-6 or abs(p1 - p0) > 7:
            continue   # chords and hand jumps are not one melodic line
        steps += 1
        crossings += band_index(p0) != band_index(p1)
    return crossings / float(steps) if steps else 0.0


def plan_part(pitches, pref, split=True, times=None):
    """Return bands covering the part, ordered low -> high.

    Shifts never decrease from the low band to the high band, so a split
    cannot turn the right hand below the left hand. A split must rescue a
    meaningful number of notes; a few stragglers are folded instead, keeping
    one timbre for the line.
    """
    if not pitches:
        return []
    hist = _Hist(pitches)
    total = len(pitches)
    lo_all, hi_all = min(pitches), max(pitches)
    ladder = LADDERS.get(pref, [pref])
    candidates = [pref] + [i for i in ladder if i != pref]
    best = None
    for inst in candidates:
        cov, shift = _best_shift(hist, inst, lo_all, hi_all)
        sc, _ = _score([(cov, shift, inst)], total, pref)
        if inst != pref:
            sc -= 0.03 * total   # keep the composer's timbre unless clearly worse
        if best is None or sc > best[0]:
            best = (sc, cov, [Band(lo_all, hi_all, inst, shift)])
    single_cov = best[1]
    need = max(3, 0.05 * total)
    if not split or single_cov >= total - 2 or len(ladder) < 2:
        return best[2]

    def fits(inst, lo, hi, min_shift):
        base = INSTR[inst][0]
        res = (-1, 0)
        for s in SHIFTS:
            if s < min_shift:
                continue
            n = hist.count(max(lo, base - s), min(hi, base + 24 - s))
            if n > res[0] or (n == res[0] and abs(s) < abs(res[1])):
                res = (n, s)
        return res

    uniq = sorted(set(pitches))
    bounds = uniq[1:]
    min_band = max(2, 0.03 * total)
    best_split = None
    for b in bounds:
        if min(hist.count(0, b - 1), hist.count(b, 128)) < min_band:
            continue
        for i, li in enumerate(ladder):
            for hj in ladder[i + 1:]:
                for sl in SHIFTS:
                    base = INSTR[li][0]
                    cl = hist.count(max(lo_all, base - sl), min(b - 1, base + 24 - sl))
                    ch, sh = fits(hj, b, hi_all, sl)
                    sc, cov = _score([(cl, sl, li), (ch, sh, hj)], total, pref)
                    sc -= 0.05 * hist.count(b - 1, b)   # prefer a valley between hands
                    if best_split is None or sc > best_split[0]:
                        best_split = (sc, cov, [Band(lo_all, b - 1, li, sl), Band(b, hi_all, hj, sh)])
    if len(ladder) > 2 and (best_split is None or best_split[1] < total - 2):
        for x, b1 in enumerate(bounds):
            for b2 in bounds[x + 1:]:
                if min(hist.count(0, b1 - 1), hist.count(b1, b2 - 1), hist.count(b2, 128)) < min_band:
                    continue
                for i, a in enumerate(ladder):
                    for s1 in (0, 12, -12, 24, -24):
                        base = INSTR[a][0]
                        c1 = hist.count(max(lo_all, base - s1), min(b1 - 1, base + 24 - s1))
                        for j in range(i + 1, len(ladder)):
                            c2, s2 = fits(ladder[j], b1, b2 - 1, s1)
                            for k in range(j + 1, len(ladder)):
                                c3, s3 = fits(ladder[k], b2, hi_all, s2)
                                sc, cov = _score([(c1, s1, a), (c2, s2, ladder[j]), (c3, s3, ladder[k])],
                                                 total, pref)
                                sc -= 0.02 * total  # a third timbre must earn its place
                                if best_split is None or sc > best_split[0]:
                                    best_split = (sc, cov, [Band(lo_all, b1 - 1, a, s1),
                                                            Band(b1, b2 - 1, ladder[j], s2),
                                                            Band(b2, hi_all, ladder[k], s3)])
    if best_split and best_split[1] - single_cov >= need and best_split[0] > best[0]:
        # A line that keeps crossing the split would flicker between timbres;
        # if one instrument holds most of it, folding a few notes sounds better.
        if times is not None and single_cov >= 0.8 * total:
            seq = sorted(zip(times, pitches))
            if _crossing_rate(seq, best_split[2]) > 0.25:
                return best[2]
        return best_split[2]
    return best[2]


def map_pitch(band, p):
    """Note-block pitch (0-24) for source pitch p inside band; folds stragglers."""
    base = INSTR[band.inst][0]
    q = p + band.shift
    folded = False
    while q < base:
        q += 12
        folded = True
    while q > base + 24:
        q -= 12
        folded = True
    return q - base, q, folded


def _fixed_instrument(inst, p):
    base = INSTR[inst][0]
    if base is None:
        return min(24, max(0, p - 33)), p, False
    q, folded = p, False
    while q < base:
        q += 12
        folded = True
    while q > base + 24:
        q -= 12
        folded = True
    return q - base, q, folded


def _band_label(band):
    name = INSTRUMENT_NAMES_TR.get(band.inst, band.inst)
    octs = band.shift // 12
    if octs:
        name += " (%+d okt.)" % octs
    return name


# --------------------------------------------------------------------------
# Main entry
# --------------------------------------------------------------------------

def arrange(song, opts=None):
    opts = opts or Options()
    skip = set(opts.skip_channels)
    events = [e for e in song.events
              if e.channel not in skip and not (opts.no_drums and e.drum)]
    speed = max(0.05, float(opts.speed))
    names = dict(getattr(song, "channel_names", {}) or {})
    leads = song.lead_channels() if hasattr(song, "lead_channels") else set()
    onsets = [e.time for e in events]
    timing_before = _grid_error(sorted(set(round(t, 3) for t in onsets)), speed)
    timing_after = timing_before
    suggested = speed
    beats = grid = None
    if (opts.beat_grid or opts.chords or opts.simple) and events:
        beats = groove.heard_beats(getattr(song, "heard_beats", None), song.duration) or groove.find_beats(events, song.duration)
    if opts.beat_grid and beats is not None:
        grid = groove.Grid(beats, speed)
        if not grid.ok:
            grid = None
    if grid is not None:
        suggested = speed = grid.speed
    if grid is None and opts.auto_speed and getattr(song, "beats", None):
        song_grid = groove.TempoGrid(song.beats, sorted(set(onsets)), speed)
        if song_grid.ok:
            grid = song_grid
            suggested = speed = grid.speed
            timing_after = grid.uneven
    if grid is None and opts.auto_speed and onsets:
        suggested, timing_before, timing_after = suggest_speed(onsets, speed)
        speed = suggested
    chord_info = {}
    if opts.simple:
        events, chord_info = sade.simplify(events, names, leads, beats, song.duration)
        # The tune on the harp, an octave from the voice, over a soft guitar: a
        # flute two octaves up was shrill and hid the tune.
        chosen = {ch: "harp" for ch in leads}
        chosen.update({reduce.MELODY_CHANNEL: "harp", reduce.CHORD_CHANNEL: "guitar"})
        opts = replace(opts, instruments={**chosen, **opts.instruments})
        names = chord_info["names"]
    elif opts.chords:
        events, chord_info = reduce.simplify(events, names, leads, beats, song.duration, opts.pad)
        names = chord_info.get("names", names)
    if opts.max_seconds:
        events = [e for e in events if e.time / speed <= opts.max_seconds]
    if opts.start > 0 or opts.end > 0:
        events = [e for e in events if opts.start <= e.time < (opts.end or float("inf"))]
    if grid is not None:
        tick_of = grid.tick
    else:
        def tick_of(t):
            return int(t / speed * 10.0 + 0.5)
    # Syllables do not sit on sixteenths. Snapping them merges fast words and
    # makes singing stiff, so the voice follows the tempo but keeps its timing.
    voice_tick = tick_of if opts.snap_voice else getattr(grid, "free_tick", tick_of)

    # Group pitched events into parts and plan each part as a whole.
    parts = defaultdict(list)
    for e in events:
        if not e.drum and e.instrument is None:
            parts[(e.channel, e.program)].append(e)
    plans = {}
    part_pitch = {}
    for key, evs in parts.items():
        pitches = [e.note + opts.transpose for e in evs]
        wanted = opts.instruments.get(key[0]) or program_to_instrument(key[1])
        if opts.plain_blocks and wanted.startswith("trumpet"):
            wanted = "pling"
        plans[key] = plan_part(pitches, wanted,
                               opts.split_parts and key[0] not in leads,   # one singer, one timbre
                               [e.time for e in evs])
        part_pitch[key] = sum(pitches) / len(pitches)

    # Lane roles: a sung melody gets its own lane; otherwise the highest-sounding
    # substantial part carries the melody.
    def role(ch):
        name = names.get(ch, "").lower()
        return "melodi" if reduce.MELODY_NAME.lower() in name else "eslik" if "akor" in name else None

    pitched_total = sum(len(v) for v in parts.values()) or 1
    melody_part = next((k for k in parts if opts.roles.get(k[0]) == "melodi"), None)
    if melody_part is None:
        named = [k for k in parts if k[0] not in opts.roles and MELODY_WORDS.search(names.get(k[0], ""))]
        melody_part = max(named, key=lambda k: len(parts[k]), default=None)
    for key in () if melody_part is not None else sorted(parts, key=lambda k: -part_pitch[k]):
        if key[0] not in leads and key[0] not in opts.roles and role(key[0]) is None and len(parts[key]) >= 0.08 * pitched_total:
            melody_part = key
            break

    # One keyboard track often holds the tune and its chords. Only the top line
    # is the tune; the rest has to sit behind it.
    tune = set()
    if melody_part is not None and not leads:
        tune = {id(e) for e in _top_line(parts[melody_part])}
    loud_ref = _velocity_reference(events)

    def lane_of(key, band, e):
        if key[0] in opts.roles:
            wanted = opts.roles[key[0]]
            return "eslik" if wanted == "melodi" and tune and id(e) not in tune else wanted
        if key[0] in leads:
            return "vokal"
        if role(key[0]):
            return role(key[0])
        if INSTR[band.inst][0] is not None and INSTR[band.inst][0] <= 42 and band.hi < 60:
            return "bas"
        if program_to_instrument(key[1]) in ("bass", "didgeridoo"):
            return "bas"
        return "melodi" if key == melody_part and (not tune or id(e) in tune) else "eslik"

    def is_soft(e):
        return opts.dynamics and opts.mix and not opts.natural and e.velocity < 0.74 * loud_ref.get(e.channel, 0)

    restrike = 3
    if grid is not None and 2 <= round(grid.ticks_per_beat / 2.0) <= 4:
        restrike = int(round(grid.ticks_per_beat / 2.0))     # fall in with the eighths
    raw = []
    folded = 0
    for e in events:
        when = voice_tick if e.channel in leads else tick_of
        tick = when(e.time)
        vel = e.velocity / 127.0
        if e.drum and e.instrument is None:
            inst, note = DRUMS.get(e.note, ("hat", 14))
            raw.append(Hit(tick, inst, note, "ritim", vel + (1.0 if inst in ("basedrum", "snare") else 0.3),
                           e.channel, e.note, soft=is_soft(e), level=opts.levels.get(e.channel, 1.0)))
            continue
        p = e.note + opts.transpose
        if e.instrument is not None:
            note, sounding, f = _fixed_instrument(e.instrument, p)
            if e.instrument in PERCUSSION:
                lane = "ritim"
            elif e.instrument == reduce.PAD or role(e.channel) == "eslik":
                lane = "eslik"
            else:
                lane = "bas" if sounding < 54 else "melodi"
            if e.channel in opts.roles and lane != "ritim":
                lane = opts.roles[e.channel]
            raw.append(Hit(tick, e.instrument, note, lane, vel, e.channel, sounding, soft=is_soft(e),
                           level=opts.levels.get(e.channel, 1.0)))
            folded += f
            continue
        key = (e.channel, e.program)
        band = next((b for b in plans[key] if b.lo <= p <= b.hi), plans[key][-1])
        note, sounding, f = map_pitch(band, p)
        band.notes += 1
        band.folded += f
        folded += f
        lane = lane_of(key, band, e)
        level = opts.levels.get(e.channel, 1.0)
        count = 2 if opts.accents and e.velocity >= 112 else 1
        raw.append(Hit(tick, band.inst, note, lane, vel, e.channel, sounding, count,
                       soft=is_soft(e), level=level))
        held = opts.sustain and lane != "vokal" and sustained_program(e.program)     # repeats blur the words
        if held and opts.mix and e.duration >= 0.4:
            # A note block only plucks; a violin or a flute holds the tone. Note
            # block composers repeat the note ever more quietly, so the ear hears
            # one long note instead of separate dots.
            last = when(e.time + e.duration)
            for n, t in enumerate(list(range(tick + restrike, last, restrike))[:6]):
                raw.append(Hit(t, band.inst, note, lane, vel * 0.3, e.channel, sounding,
                               echo=1 if n < 2 else 2, level=level))
        elif opts.tremolo and sustained_program(e.program) and e.duration >= 0.5:
            last = tick_of(e.time + e.duration)
            for t in range(tick + 3, last, 3):
                raw.append(Hit(t, band.inst, note, lane, vel * 0.45, e.channel, sounding))

    doubled = 0
    if opts.mix and (opts.layer == "on" or (opts.layer == "auto" and not opts.simple)):
        raw, doubled = _layer_tune(raw, opts.layer == "on")
    if opts.plain_blocks or opts.game_sounds:
        for h in raw:
            h.inst = {"custom_clap": "snare", "custom_snap": "hat", "custom_pad": "harp"}.get(h.inst, h.inst)
    softened = 0
    if opts.soft_drums:
        raw, softened = _soften_drums(raw, grid)
    thinned = 0
    if opts.lead_focus and leads:
        raw, thinned = _make_room_for_lead(raw)
        if opts.backing:
            raw, more = _under_the_singer(raw, opts.backing)
            thinned += more
    if opts.start > 0 and raw:
        first = min(h.tick for h in raw)          # an excerpt starts right away
        for h in raw:
            h.tick -= first
    steps, dropped, peak = _apply_polyphony(raw, opts.max_poly, opts.lead_focus)

    report = {
        "speed": speed,
        "speed_suggested": suggested,
        "timing_ms_before": timing_before * 100.0,
        "timing_ms_after": timing_after * 100.0,
        "folded": folded,
        "dropped": dropped,
        "thinned": thinned,
        "has_lead": bool(leads),
        "softened": softened,
        "doubled": doubled,
        "sustained": sum(1 for _, hits in steps for h in hits if h.echo),
        "song_beats": isinstance(grid, groove.TempoGrid),
        "tempo_bpm": beats.bpm if beats is not None else None,
        "beat_grid": grid is not None,
        "beat_ticks": grid.ticks_per_beat if grid is not None else None,
        "beat_moved_ms": (1000.0 * sum(grid.moved) / len(grid.moved)) if grid is not None and grid.moved else 0.0,
        "chords": chord_info.get("chord_notes", 0),
        "replaced": chord_info.get("replaced", 0),
        "melody_notes": chord_info.get("melody_notes", 0),
        "peak_poly": peak,
        "events": sum(h.count for _, hits in steps for h in hits),
        "steps": len(steps),
        "parts": [],
    }
    for key in sorted(plans):
        bands = plans[key]
        report["parts"].append({
            "channel": key[0], "program": key[1],
            "bands": [(_band_label(b), b.lo, b.hi, b.notes, b.folded) for b in bands],
            "split": len(bands) > 1,
        })
    return Arrangement(steps, speed, report)


def _velocity_reference(events):
    """Typical loud velocity per channel; empty for parts played at one level."""
    by_ch = defaultdict(list)
    for e in events:
        by_ch[e.channel].append(e.velocity)
    out = {}
    for ch, vs in by_ch.items():
        vs.sort()
        out[ch] = vs[int(0.75 * (len(vs) - 1))]
    return out


def _top_line(evs):
    """The tune of a keyboard part: the highest note, unless a higher one still rings."""
    evs = sorted(evs, key=lambda e: (e.time, -e.note))
    line, i = [], 0
    while i < len(evs):
        j = i
        while j < len(evs) and evs[j].time - evs[i].time < 0.03:
            j += 1
        top = max(evs[i:j], key=lambda e: e.note)
        i = j
        if line:
            prev = line[-1]
            rings = prev.time + min(prev.duration, 2.0) > top.time + 0.04
            recent = sorted(e.note for e in line[-8:])
            if top.note < prev.note and rings:
                continue
            # a dip far below the tune is the left hand filling a rest
            if top.note < recent[len(recent) // 2] - 12 and top.time - prev.time < 1.5:
                continue
        line.append(top)
    return line


def _layer_tune(raw, always):
    """Double melody notes with a quiet related timbre.

    In "auto" only songs with few simultaneous notes get it: they sound thin
    on note blocks, while a full band would just turn muddy.
    """
    main = [h for h in raw if not h.echo and h.inst not in PERCUSSION]
    if not main:
        return raw, 0
    if not always and len(main) / float(len({h.tick for h in main})) > 2.6:
        return raw, 0
    extra = []
    for h in main:
        if h.lane not in ("melodi", "vokal"):
            continue
        for inst, up in DOUBLES.get(h.inst, ()):
            if in_range(inst, h.pitch + up):
                extra.append(Hit(h.tick, inst, h.pitch + up - INSTR[inst][0], h.lane, h.prio * 0.2, h.channel,
                                 h.pitch + up, soft=h.soft, double=True, level=h.level))
                break
    return raw + extra, len(extra)


def _soften_drums(raw, grid=None):
    """Fewer, gentler percussion hits.

    Note-block percussion is loud and bright; a hi-hat on every sixteenth or
    a clap on every snare tires the ear within a minute. Hats are kept at
    most once per eighth note and pitched lower, claps at most once per beat
    (they replace a snare on the same step), finger snaps become hats.
    """
    tpb = grid.ticks_per_beat if grid is not None else 5.0
    hat_gap = max(2, int(round(tpb / 2.0)))
    clap_gap = max(3, int(round(tpb * 0.9)))
    drums = sorted((h for h in raw if h.lane == "ritim"), key=lambda h: (h.tick, -h.prio))
    other = [h for h in raw if h.lane != "ritim"]
    clap_ticks = set()
    last = {}
    kept, removed = [], 0
    for h in drums:
        if h.inst == "custom_snap":
            h.inst, h.note = "hat", 8
        if h.inst == "hat":
            h.note = min(h.note, 12)
            gap = hat_gap
        elif h.inst == "custom_clap":
            gap = clap_gap
        else:
            gap = 1
        if h.tick - last.get(h.inst, -999) < gap:
            removed += 1
            continue
        last[h.inst] = h.tick
        if h.inst == "custom_clap":
            clap_ticks.add(h.tick)
        kept.append(h)
    final = []
    for h in kept:
        if h.inst == "snare" and h.tick in clap_ticks:
            removed += 1
            continue
        final.append(h)
    return other + final, removed


def _make_room_for_lead(raw):
    """Drop accompaniment notes that clash with the sung melody.

    Note blocks have no volume control, so the way a band "plays under" a
    singer is by leaving the singer's register free: accompaniment notes
    within a whole tone of a melody note struck at (nearly) the same moment
    are removed. Octave doublings stay; they support the tune.
    """
    lead_at = defaultdict(list)
    for h in raw:
        if h.lane == "vokal" and not h.echo:
            lead_at[h.tick].append(h.pitch)
    kept, thinned = [], 0
    for h in raw:
        if h.lane in ACCOMPANIMENT and h.inst not in PERCUSSION:
            near = [p for t in (h.tick - 1, h.tick, h.tick + 1) for p in lead_at.get(t, ())]
            if any(0 < abs(h.pitch - p) <= 2 or h.pitch == p for p in near):
                thinned += 1
                continue
        kept.append(h)
    return kept, thinned


def _under_the_singer(raw, most):
    """Keep the band recognisable but behind the voice.

    While somebody sings, an instrumental tune steps back into the backing. At
    any moment only the notes that carry the backing stay: its top note, then the
    ones played hardest; octave copies and re-triggers of a ringing note go first.
    """
    sung = sorted({h.tick for h in raw if h.lane == "vokal" and not h.echo})
    if not sung:
        return raw, 0
    import bisect
    for h in raw:
        if h.lane == "melodi":
            i = bisect.bisect_left(sung, h.tick - 6)
            if i < len(sung) and sung[i] <= h.tick + 6:
                h.lane = "eslik"
    groups, rest = defaultdict(list), []
    for h in raw:
        if h.lane in ACCOMPANIMENT and h.inst not in PERCUSSION:
            groups[h.tick].append(h)
        else:
            rest.append(h)
    last, dropped = {}, 0
    for tick in sorted(groups):
        hits = groups[tick]
        top = max(hits, key=lambda h: h.pitch)
        ranked = sorted(hits, key=lambda h: (h is not top, tick - last.get(h.pitch, -9) <= 1, -h.prio))
        kept, tones = [], set()
        for h in ranked:
            if len(kept) >= most or h.pitch % 12 in tones or tick - last.get(h.pitch, -9) <= 1:
                dropped += 1
                continue
            kept.append(h)
            tones.add(h.pitch % 12)
            last[h.pitch] = tick
        rest.extend(kept)
    return rest, dropped


def _apply_polyphony(raw, max_poly, lead_focus=True):
    by_tick = defaultdict(list)
    for h in raw:
        by_tick[h.tick].append(h)
    steps = []
    dropped = 0
    peak = 0
    for tick in sorted(by_tick):
        hits = by_tick[tick]
        # Merge identical blocks (same instrument + pitch) keeping the strongest.
        merged = {}
        for h in hits:
            k = (h.inst, h.note, h.lane, h.echo, h.double)
            if k not in merged or merged[k].prio < h.prio:
                merged[k] = h
        real = {(h.inst, h.note) for h in merged.values() if not h.echo and not h.double}
        hits = [h for h in merged.values() if not ((h.echo or h.double) and (h.inst, h.note) in real)]
        pitched = [h for h in hits if h.inst not in PERCUSSION and not h.echo and not h.double]
        if pitched:
            low = min(pitched, key=lambda h: h.pitch)
            low.prio += 1.5
            for h in pitched:
                if h.lane == "vokal":
                    h.prio += 3.0      # the sung melody is never dropped first
            mel = [h for h in pitched if h.lane == "melodi"] or [h for h in pitched if h.lane != "vokal"]
            if mel:
                top = max(mel, key=lambda h: h.pitch)
                top.prio += 2.0
        # Octave doublings are the first thing a musician would leave out.
        for lane in LANES:
            lane_hits = sorted((h for h in hits if h.lane == lane), key=lambda h: -h.prio)
            seen = set()
            for h in lane_hits:
                if h.inst in PERCUSSION:
                    continue
                pc = h.pitch % 12
                if pc in seen:
                    h.prio -= 0.8
                seen.add(pc)
        kept = []
        lead_now = lead_focus and any(h.lane == "vokal" and not h.echo for h in hits)
        acc_cap = max(3, max_poly // 2) if lead_now else None
        acc_used = 0
        for lane in LANES:
            lane_hits = sorted((h for h in hits if h.lane == lane), key=lambda h: -h.prio)
            used = 0
            for h in lane_hits:
                if acc_cap is not None and lane in ACCOMPANIMENT:
                    if acc_used >= acc_cap:
                        dropped += 1
                        continue
                    acc_used += h.count
                if used + h.count <= max_poly:
                    kept.append(h)
                    used += h.count
                elif used < max_poly:
                    h.count = 1
                    kept.append(h)
                    used += 1
                else:
                    dropped += 1
        if kept:
            peak = max(peak, sum(h.count for h in kept))
            steps.append((tick, kept))
    return steps, dropped, peak
