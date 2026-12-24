"""Kayittan cikan notalari, elle beste yapan birinin yazacagi kadar sadelestirir.

Bir kayittan saniyede yirmi nota cikar; nota bloguyla hepsi birden calininca
hicbir sey anlasilmaz. Burada her an icin tek is kalir:

* tek ezgi: vokal, o susunca calgilarin ust sesi. Cok hizli pes pese gelen
  notalardan uzun ve guclu olanlar kalir, ana ses disindaki kisa notalar
  en yakin ana sese cekilir;
* ezginin altinda duran kucuk bir akor, akorlar arasinda sekizliklerde sirayla
  calan tek notalar (calgilarin gercekten bastigi ses, yoksa akorun sesi);
* vurus basinda (ve basin gercekten caldigi ara sekizliklerde) tek bas notasi;
* vurusta en fazla bir davul, zil yok.
"""
from collections import defaultdict

from . import reduce
from .events import NoteEvent
from .instruments import DRUMS, PERCUSSION

MIN_GAP = 0.19              # seconds between two notes of the tune
CHORD_LO, CHORD_HI = 48, 65
BASS_LO = 33


def home_notes(events):
    """The seven pitch classes the song lives in; no major/minor template."""
    weight = [0.0] * 12
    for e in events:
        weight[e.note % 12] += max(0.05, min(1.5, e.duration)) * e.velocity
    return set(sorted(range(12), key=lambda k: -weight[k])[:7])


def _to_home(note, home, before, after):
    """Nearest home note; the one closer to its neighbours when two are as near."""
    if note % 12 in home:
        return note
    near = [n for n in (note - 1, note + 1) if n % 12 in home] or [note]
    around = [n for n in (before, after) if n is not None] or [note]
    return min(near, key=lambda n: sum(abs(n - a) for a in around))


class _Clock:
    """Positions on the song's beat, or on an even half-second pulse without one."""

    def __init__(self, beats, duration):
        if beats is not None:
            self.times = list(beats.times)
        else:
            self.times = [0.5 * i for i in range(int(duration / 0.5) + 3)]
        self.period = (self.times[-1] - self.times[0]) / (len(self.times) - 1)

    def at(self, pos):
        i = min(max(int(pos // 1), 0), len(self.times) - 2)
        return self.times[i] + (pos - i) * (self.times[i + 1] - self.times[i])

    def pos(self, t):
        import bisect
        i = min(max(bisect.bisect_right(self.times, t) - 1, 0), len(self.times) - 2)
        return i + (t - self.times[i]) / (self.times[i + 1] - self.times[i])


def tune(notes, clock, home, channel, program):
    """One clear line: at most one note at a time, never a flurry."""
    slots = {}
    for e in notes:
        q = round(clock.pos(e.time) * 4) / 4.0
        value = min(0.8, e.duration) * (0.5 + e.velocity / 254.0)
        value *= 1.25 if q % 1 == 0 else 1.1 if q % 0.5 == 0 else 0.85
        if q not in slots or slots[q][0] < value:
            slots[q] = (value, e)
    spots = sorted(slots)
    if not spots:
        return []
    # Keep the set of notes worth most that leaves room between neighbours.
    import bisect
    times = [clock.at(q) for q in spots]
    best, choice = [0.0], []
    for i, q in enumerate(spots):
        j = bisect.bisect_right(times, times[i] - MIN_GAP, 0, i)
        take = best[j] + slots[q][0]
        choice.append((take > best[i], j))
        best.append(max(take, best[i]))
    kept, i = [], len(spots)
    while i:
        used, j = choice[i - 1]
        if used:
            kept.append(i - 1)
            i = j
        else:
            i -= 1
    kept.reverse()
    out = []
    for n, k in enumerate(kept):
        e = slots[spots[k]][1]
        before = out[-1].note if out else None
        after = slots[spots[kept[n + 1]]][1].note if n + 1 < len(kept) else None
        note = _to_home(e.note, home, before, after) if e.duration < 0.45 else e.note
        # A single leap of an octave or more and back is a transcription slip.
        if before is not None and after is not None and abs(after - before) <= 7:
            while note - max(before, after) > 9:
                note -= 12
            while min(before, after) - note > 9:
                note += 12
        end = times[kept[n + 1]] if n + 1 < len(kept) else times[k] + e.duration
        out.append(NoteEvent(times[k], note, 100, max(0.1, min(end - times[k], e.duration + 0.15)), channel, program))
    return out


def _voicing(tones, previous):
    """Two or three chord notes under the tune, moving as little as possible."""
    options = []
    for low in range(CHORD_LO, CHORD_LO + 12):
        if low % 12 in tones:
            notes = sorted(low + (t - low) % 12 for t in tones)
            if notes[-1] <= CHORD_HI:
                options.append(notes)
    if not options:
        return []
    goal = previous or [52, 56, 60]
    centre = lambda v: sum(v) / len(v)
    return min(options, key=lambda v: abs(centre(v) - centre(goal)))


def simplify(events, names, leads, beats, duration):
    """(events, info) in the shape arrange() expects from reduce.simplify()."""
    by_ch = defaultdict(list)
    for e in events:
        by_ch[e.channel].append(e)
    sung, bass, drums, band = [], [], [], []
    for ch, evs in by_ch.items():
        if ch in leads:
            sung.extend(evs)
        elif any(e.drum or e.instrument in PERCUSSION for e in evs):
            drums.extend(evs)
        elif reduce._is_bass(ch, names, evs):
            bass.extend(evs)
        else:
            band.extend(evs)
    clock = _Clock(beats, duration)
    home = home_notes(sung + band + bass)
    lead = sung[0] if sung else None
    out = tune(sung, clock, home, lead.channel, lead.program) if sung else []
    # Between the verses the band's top line takes over.
    quiet = reduce._intervals(out, reduce.VOCAL_HOLD) if out else []
    solo = tune(reduce.instrument_melody(band, quiet), clock, home, reduce.MELODY_CHANNEL, 0)
    out = out + solo

    # A chord about every 0.5-0.8 s: with the single notes in between this comes to
    # 10-12 notes a second. Six sounded empty, eighteen hid the tune.
    step = 1 if clock.period >= 0.48 else 2 if clock.period >= 0.33 else 4
    spans = [(i, clock.times[i], clock.times[min(i + step, len(clock.times) - 1)]) for i in range(0, len(clock.times) - 1, step)]
    spans = [s for s in spans if s[2] > 0 and s[1] < duration]
    import bisect
    band.sort(key=lambda e: e.time)
    played = [e.time for e in band]
    chords, previous = [], None
    for (i, a, b), tones in zip(spans, reduce.detect_chords(band, bass, [(a, b) for _, a, b in spans])):
        tones = [t for t in tones or () if t in home]
        previous = _voicing(tones, previous) or previous
        if tones and previous:
            chords += [NoteEvent(max(0.0, a), n, 70, b - a, reduce.CHORD_CHANNEL, 0) for n in previous]
            half = clock.period / 2.0
            for k in range(1, 2 * step):
                t = clock.at(i + k / 2.0)
                near = [e for e in band[bisect.bisect_left(played, t - half / 2):bisect.bisect_left(played, t + half / 2)]
                        if e.note % 12 in home and e.velocity >= 40]
                note = previous[-k % len(previous)]
                if near:
                    pc = max(near, key=lambda e: min(e.duration, 0.6) * e.velocity).note % 12
                    note = CHORD_LO + 5 + (pc - CHORD_LO - 5) % 12
                chords.append(NoteEvent(max(0.0, t), note, 62, half, reduce.CHORD_CHANNEL, 0))

    bass.sort(key=lambda e: e.time)
    starts = [e.time for e in bass]
    low = []
    for k in range(2 * (len(clock.times) - 1)):
        a, b = clock.at(k / 2.0), clock.at((k + 1) / 2.0)
        # On the beat whatever sounds during it; in between only what is struck there.
        span = b if k % 2 else clock.at(k / 2.0 + 1)
        lead_in = min(0.08, (b - a) / 3)
        weight = defaultdict(float)
        for e in bass[bisect.bisect_left(starts, a - lead_in):bisect.bisect_left(starts, span - lead_in)]:
            weight[e.note % 12] += min(e.duration, span - a) * e.velocity
        if not weight or b <= 0:
            continue
        pc = max(weight, key=weight.get)
        low.append(NoteEvent(max(0.0, a), BASS_LO + (pc - BASS_LO) % 12, 76 if k % 2 else 90, b - a, bass[0].channel, bass[0].program))

    beat_drums = {}
    for e in drums:
        kind = DRUMS.get(e.note, ("hat", 0))[0]
        kind = {"custom_clap": "snare", "custom_snap": "hat"}.get(kind, kind)
        if kind not in ("basedrum", "snare"):
            continue
        spot = round(clock.pos(e.time))
        if abs(clock.at(spot) - e.time) <= 0.12 and (spot not in beat_drums or beat_drums[spot].velocity < e.velocity):
            beat_drums[spot] = NoteEvent(max(0.0, clock.at(spot)), 36 if kind == "basedrum" else 38, 90, 0.1, e.channel, 0, True)
    everything = sorted(out + chords + low + list(beat_drums.values()), key=lambda e: e.time)
    labels = dict(names)
    labels[reduce.CHORD_CHANNEL] = reduce.CHORD_NAME
    if solo:
        labels[reduce.MELODY_CHANNEL] = reduce.MELODY_NAME
    return everything, {"chord_notes": len(chords), "melody_notes": len(solo), "replaced": len(events), "names": labels}
