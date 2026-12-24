#!/usr/bin/env python3
"""Ayrilmis vokal kanalini notalara cevirir (tek sesli, hece hece).

Basic Pitch cok sesli enstrumanlar icin iyidir; sarkicida ise heceleri yutar,
vibratoyu ayri notalar sanir. Burada insan sesine ozel bir yol izlenir:

1. pYIN ile her 10 ms'de soylenen perde bulunur.
2. Sarkinin akort kaymasi olculur, perde yarim tonlara Viterbi ile oturtulur;
   vibrato ve kaymalar yeni nota acmaz.
3. Ses siddetindeki cukurlardan ve ani girislerden heceler ayrilir. Ayni
   perdede art arda soylenen heceler boylece ayri nota olur; sozu tanitan budur.

Komut satiri: python vocal_melody.py vokal.wav cikti.mid
"""
import sys

SR = 16000
HOP = 160                 # 10 ms
FMIN, FMAX = 75.0, 1000.0
CHANGE_COST = 5.0         # how unwilling the melody is to move to another semitone
MIN_NOTE = 0.07


def _segments(mask, bridge, shortest):
    """[start, end) runs of True, joining gaps up to `bridge` frames."""
    runs, start = [], None
    for i, on in enumerate(list(mask) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if runs and start - runs[-1][1] <= bridge:
                runs[-1][1] = i
            else:
                runs.append([start, i])
            start = None
    return [r for r in runs if r[1] - r[0] >= shortest]


def _viterbi(np, midi, lo, hi):
    """Steadiest semitone path through one sung phrase (NaN = no evidence)."""
    states = np.arange(lo, hi + 1)
    n, k = len(midi), len(states)
    cost = np.zeros((n, k))
    ok = ~np.isnan(midi)
    cost[ok] = np.minimum(np.abs(midi[ok][:, None] - states[None, :]), 2.0) ** 1.5
    back = np.zeros((n, k), dtype=int)
    total = cost[0].copy()
    for i in range(1, n):
        j = int(np.argmin(total))
        jump = total[j] + CHANGE_COST
        stay = total <= jump
        back[i] = np.where(stay, np.arange(k), j)
        total = np.where(stay, total, jump) + cost[i]
    path = np.zeros(n, dtype=int)
    path[-1] = int(np.argmin(total))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i][path[i]]
    return states[path]


def track(y, sr):
    """Pitch, voicing, loudness and attack strength every 10 ms (the slow part)."""
    import librosa
    import numpy as np
    if sr != SR:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    if not len(y) or float(np.abs(y).max()) < 1e-5:
        return None
    f0, voiced, _ = librosa.pyin(y, fmin=FMIN, fmax=FMAX, sr=SR, frame_length=1024, hop_length=HOP,
                                 resolution=0.2, max_transition_rate=60)
    rms = librosa.feature.rms(y=y, frame_length=512, hop_length=HOP)[0]
    flux = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP, n_fft=512)
    n = min(len(f0), len(rms), len(flux))
    return f0[:n], voiced[:n], rms[:n], flux[:n]


def transcribe(y, sr, tracked=None):
    """[(start s, end s, midi note, velocity)] for a mono vocal recording."""
    import numpy as np
    tracked = tracked or track(y, sr)
    if tracked is None:
        return []
    f0, voiced, rms, flux = tracked
    n = len(f0)
    db = 20 * np.log10(np.maximum(rms, 1e-7))
    loud = float(np.percentile(db, 95))
    # Separation leaves a faint wash of the band; quiet word endings are still
    # louder than that, so the floor sits lower than an ordinary gate.
    audible = db > loud - 26
    midi = np.full(n, np.nan)
    good = voiced & audible & ~np.isnan(f0)
    midi[good] = 69 + 12 * np.log2(f0[good] / 440.0)
    if good.sum() < 5:
        return []
    # the singer's tuning: average distance to the nearest semitone
    tuning = float(np.angle(np.exp(2j * np.pi * midi[good]).mean()) / (2 * np.pi))
    midi -= tuning
    strong_flux = float(np.percentile(flux[good], 88))

    notes = []
    for a, b in _segments(good, 4, 6):
        part = midi[a:b]
        if np.nanmax(db[a:b]) < loud - 20:
            continue                          # leak: never gets near singing level
        path = _viterbi(np, part, int(np.nanmin(part)) - 1, int(np.nanmax(part)) + 1)
        cuts = {0, b - a} | {i for i in range(1, b - a) if path[i] != path[i - 1]}
        seg = db[a:b]
        last = 0
        for i in range(6, b - a - 6):
            left, right = seg[max(0, i - 14):i], seg[i + 1:i + 15]
            dip = seg[i] == seg[i - 3:i + 4].min() and min(left.max(), right.max()) - seg[i] > 4.5
            attack = (flux[a + i] == flux[a + i - 4:a + i + 5].max() and flux[a + i] > strong_flux
                      and seg[i + 1:i + 7].max() - seg[max(0, i - 6):i].min() > 3.0)
            if (dip or attack) and i - last >= 10:
                cuts.add(i)
                last = i
        cuts = sorted(cuts)
        pieces = []
        for s, e in zip(cuts, cuts[1:]):
            vals = path[s:e]
            pieces.append([s, e, int(np.bincount(vals - vals.min()).argmax() + vals.min())])
        # Slivers are scoops into the note that follows (or the tail of the one before).
        shortest = int(MIN_NOTE * SR / HOP)
        i = 0
        while i < len(pieces):
            s, e, p = pieces[i]
            if e - s < shortest and len(pieces) > 1:
                if i + 1 < len(pieces):
                    pieces[i + 1][0] = s
                else:
                    pieces[i - 1][1] = e
                pieces.pop(i)
                continue
            i += 1
        for s, e, p in pieces:
            level = float(np.percentile(seg[s:e], 80)) - loud
            if e - s < shortest or level < -24:
                continue
            notes.append((( a + s) * HOP / SR, (a + e) * HOP / SR, p, int(np.clip(112 + 2.4 * level, 45, 120))))
    return _fix_octaves(np, notes)


def _fix_octaves(np, notes):
    """A short excursion an octave away from its surroundings is a tracking slip."""
    out = [list(n) for n in notes]
    for _ in range(2):
        for i, note in enumerate(out):
            near = [out[j][2] for j in range(max(0, i - 6), min(len(out), i + 7))
                    if j != i and abs(out[j][0] - note[0]) < 6.0]
            if len(near) < 3:
                continue
            mid = float(np.median(near))
            best = min((note[2], note[2] - 12, note[2] + 12), key=lambda q: abs(q - mid))
            if abs(note[2] - mid) >= 8 and abs(best - mid) <= 5:
                note[2] = best
    return [tuple(n) for n in out if 36 <= n[2] <= 96]


def write_midi(notes, path):
    import mido
    out = mido.MidiFile(type=0, ticks_per_beat=480)
    track = mido.MidiTrack()
    out.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    rows = []
    for s, e, p, v in notes:
        rows.append((s, 1, mido.Message("note_on", note=p, velocity=v)))
        rows.append((e, 0, mido.Message("note_off", note=p, velocity=0)))
    rows.sort(key=lambda r: (r[0], r[1]))
    prev = 0
    for sec, _, msg in rows:
        tick = max(prev, int(round(sec * 960)))
        track.append(msg.copy(time=tick - prev))
        prev = tick
    out.save(path)


def main():
    if sys.argv[1] == "--vurus":
        import librosa
        y, sr = librosa.load(sys.argv[2], sr=22050, mono=True)
        _, beats = librosa.beat.beat_track(y=y, sr=sr, units="time", trim=False)
        with open(sys.argv[3], "w", encoding="utf-8") as f:
            f.write(" ".join("%.4f" % b for b in beats))
        print("%d vurus" % len(beats))
        return
    import soundfile
    data, sr = soundfile.read(sys.argv[1], dtype="float32", always_2d=True)
    notes = transcribe(data.mean(axis=1), sr)
    write_midi(notes, sys.argv[2])
    print("%d hece" % len(notes))


if __name__ == "__main__":
    main()
