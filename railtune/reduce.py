"""Ses dosyasindan gelen eslik partilerini sadelestirme.

Bir karisik kayittan cikarilan gitar/piyano notalari cok kalabalik ve gurultuludur:
Bir pop sarkisinda gitardan 2700 nota cikti, vokal 487. Bir muzisyen bunu nota nota
calmaz; akoru duyar ve sade calar. Burada:

* Her vurus (hizli sarkilarda iki vurus) icin eslikte gercekten calinan en guclu
  (en fazla 3) ses bulunur; akor kalibi uydurulmaz, makamsi sarkilarda da sarkinin
  kendi sesleri kalir. Kisa titremeler yumusatilir, sesler bir oncekine en yakin
  cevrimle calinir.
* Vokal sustugunda (giris, aralar) eslik partilerinin en ust cizgisi tek sesli
  bir "enstruman ezgisi" olarak one gecer; melodi vokalden enstrumana devredilir.
* Bas partisi oldugu gibi kalir.
"""
from collections import defaultdict

from .events import NoteEvent
from .instruments import PERCUSSION

MELODY_CHANNEL = 13
CHORD_CHANNEL = 14
MELODY_NAME = "Enstruman ezgisi"
CHORD_NAME = "Eslik akorlari"
PAD = "custom_pad"
VOICING_LO, VOICING_HI = 55, 77
VOCAL_HOLD = 1.5        # seconds of silence before the instruments take the tune

_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _is_bass(ch, names, evs):
    name = names.get(ch, "").lower()
    if "bas" in name and "vokal" not in name:
        return True
    progs = [e.program for e in evs]
    return bool(progs) and sum(32 <= p <= 39 for p in progs) > 0.5 * len(progs)


def _intervals(evs, hold):
    out = []
    for e in sorted(evs, key=lambda e: e.time):
        a, b = e.time, e.time + max(e.duration, 0.1) + hold
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _inside(t, ivs):
    lo, hi = 0, len(ivs)
    while lo < hi:
        mid = (lo + hi) // 2
        if ivs[mid][1] < t:
            lo = mid + 1
        else:
            hi = mid
    return lo < len(ivs) and ivs[lo][0] <= t <= ivs[lo][1]


def instrument_melody(acc, vocal_ivs):
    """Top monophonic line of the accompaniment where nobody sings."""
    cand = [e for e in acc if not _inside(e.time, vocal_ivs)
            and e.note >= 55 and e.velocity >= 40 and e.duration >= 0.07]
    cand.sort(key=lambda e: e.time)
    line, i = [], 0
    while i < len(cand):
        j = i
        while j < len(cand) and cand[j].time - cand[i].time < 0.04:
            j += 1
        top = max(cand[i:j], key=lambda e: (e.note, e.velocity))
        if not line or top.time - line[-1].time >= 0.09:
            line.append(top)
        i = j
    # Lonely leaps are usually transcription errors (a harmonic, a chord tone).
    clean = []
    for k, e in enumerate(line):
        prev = line[k - 1].note if k else None
        nxt = line[k + 1].note if k + 1 < len(line) else None
        if prev is not None and nxt is not None and abs(e.note - prev) > 12 and abs(e.note - nxt) > 12:
            continue
        clean.append(e)
    return [NoteEvent(e.time, e.note, max(e.velocity, 80), e.duration, MELODY_CHANNEL, 0) for e in clean]


def _windows(beats, duration):
    if beats is not None and len(beats.times) > 2:
        step = 1 if beats.period >= 0.45 else 2
        ts = [t for t in beats.times[::step]]
        ts = [t for t in ts if t < duration + beats.period]
        return list(zip(ts, ts[1:]))
    out, t = [], 0.0
    while t < duration:
        out.append((t, t + 0.6))
        t += 0.6
    return out


def detect_chords(acc, bass, windows):
    """The accompaniment's own strongest pitch classes per window (or None).

    No chord templates: a Turkish pop song in a makam-like scale (one test song sings
    both G and G#) is not major or minor, and forcing triads onto it sounds
    unrelated. We only keep what the band really plays, at most three pitch
    classes, and hold the previous set while it still explains the window.
    """
    import bisect
    chroma = [[0.0] * 12 for _ in windows]
    starts = [w[0] for w in windows]
    for evs, gain in ((acc, 1.0), (bass, 0.5)):
        for e in evs:
            a, b = e.time, e.time + max(e.duration, 0.08)
            i = max(0, bisect.bisect_right(starts, a) - 1)
            while i < len(windows) and windows[i][0] < b:
                ov = min(b, windows[i][1]) - max(a, windows[i][0])
                if ov > 0:
                    chroma[i][e.note % 12] += gain * ov * e.velocity / 127.0
                i += 1
    energy = [sum(c) for c in chroma]
    ref = sorted(energy)[len(energy) // 2] if energy else 0.0
    out, prev = [], None
    for c, en in zip(chroma, energy):
        if en < 0.15 * ref or en <= 1e-9:
            out.append(None)
            prev = None
            continue
        order = sorted(range(12), key=lambda k: -c[k])
        tones = tuple(sorted(k for k in order[:3] if c[k] >= 0.18 * en)) or (order[0],)
        explained = sum(c[k] for k in tones) / en
        if prev is not None and sum(c[k] for k in prev) / en >= 0.85 * explained:
            tones = prev
        out.append(tones)
        prev = tones
    return out


def voice(tones, prev):
    """Three chord tones in the pad register, closest to the previous voicing."""
    options = []
    for bottom in tones:
        root = VOICING_LO + (bottom - VOICING_LO) % 12
        for base in (root, root + 12):
            notes = [base]
            for t in tones:
                if t == bottom:
                    continue
                q = base + (t - base) % 12
                notes.append(q)
            notes.sort()
            if notes[-1] <= VOICING_HI:
                options.append(notes)
    target = prev or [60, 64, 67]
    return min(options, key=lambda v: sum(abs(a - b) for a, b in zip(v, target)))


def simplify(events, channel_names, leads, beats, duration, pad=True):
    """Return (events, info) with accompaniment replaced by chords and a handed-off tune."""
    by_ch = defaultdict(list)
    for e in events:
        by_ch[e.channel].append(e)
    acc, bass, keep = [], [], []
    for ch, evs in by_ch.items():
        if ch in leads or any(e.drum or e.instrument in PERCUSSION for e in evs):
            keep.extend(evs)
        elif _is_bass(ch, channel_names, evs):
            bass.extend(evs)
            keep.extend(evs)
        else:
            acc.extend(e for e in evs if e.instrument is None)
            keep.extend(e for e in evs if e.instrument is not None)
    if not acc:
        return events, {}
    vocal_ivs = _intervals([e for e in events if e.channel in leads], VOCAL_HOLD)
    melody = instrument_melody(acc, vocal_ivs) if leads else []
    windows = _windows(beats, duration)
    labels = detect_chords(acc, bass, windows)
    onsets = sorted((e.time, e.velocity / 127.0) for e in acc)
    import bisect
    otimes = [t for t, _ in onsets]
    chords, prev_voicing, prev_label = [], None, None
    for (a, b), label in zip(windows, labels):
        if label is None:
            prev_label = None
            continue
        tones = label
        v = voice(tones, prev_voicing)
        lo, hi = bisect.bisect_left(otimes, a - 0.05), bisect.bisect_left(otimes, b - 0.05)
        energy = [w for _, w in onsets[lo:hi]]
        strikes = []
        mid = (a + b) / 2.0
        first_half = sum(w for t, w in onsets[lo:hi] if t < mid)
        second_half = sum(energy) - first_half
        if label != prev_label or first_half > 0.3:
            strikes.append(a)
        if second_half > 0.6 and second_half >= 0.5 * first_half:
            strikes.append(mid)
        for k, t in enumerate(strikes):
            end = strikes[k + 1] if k + 1 < len(strikes) else b
            for note in v:
                chords.append(NoteEvent(t, note, 72, end - t, CHORD_CHANNEL, 0,
                                        instrument=PAD if pad else None))
        prev_voicing, prev_label = v, label
    names = dict(channel_names)
    names[CHORD_CHANNEL] = CHORD_NAME
    if melody:
        names[MELODY_CHANNEL] = MELODY_NAME
    out = sorted(keep + melody + chords, key=lambda e: e.time)
    info = {"chord_notes": len(chords), "melody_notes": len(melody), "replaced": len(acc),
            "names": names}
    return out, info
