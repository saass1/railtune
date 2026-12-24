"""Vurus bulma ve ritmi muzikal izgaraya oturtma.

Redstone 0.1 sn adimlarla calar. Sarkinin vurusu bu adimlara tam denk gelmezse
vuruslar 2-3-2-3 adim gibi duzensiz duser ve ritim "aksar". Burada once
sarkinin temposu ve vuruslari bulunur, hiz cok az ayarlanarak bir vurus (veya
iki/dort vurus) tam sayida redstone adimina esitlenir; notalar ham zamanlari
yerine 16'lik (gerekirse uclemeli) muzikal izgaraya oturtulur. Boylece ana
vurus hic kaymaz, transkripsiyonun kucuk zaman titremeleri de gider.
"""
from dataclasses import dataclass

from .instruments import DRUMS

MIN_BPM, MAX_BPM = 60.0, 190.0
GOOD_DEVIATION = 0.03    # tempo change accepted without hesitation
MAX_DEVIATION = 0.08     # largest tempo change we ever make for the grid


@dataclass
class Beats:
    period: float        # seconds per beat (average)
    times: list          # beat times in seconds (locally corrected)
    confidence: float    # 0..1, how strongly onsets line up with the beat

    @property
    def bpm(self):
        return 60.0 / self.period


def _weight(e):
    v = max(0.2, e.velocity / 127.0)
    if e.drum and e.instrument is None:
        inst = DRUMS.get(e.note, ("hat", 0))[0]
        return v * (1.0 if inst in ("basedrum", "snare", "custom_clap") else 0.4)
    if e.instrument in ("custom_clap", "custom_snap"):
        return v
    if 32 <= e.program <= 39 or e.note < 48:
        return v * 0.6
    return v * 0.3


def find_beats(events, duration=None):
    """Tempo and beat times from note onsets; None when there is no clear beat."""
    try:
        import numpy as np
    except ImportError:
        return None
    pts = [(e.time, _weight(e)) for e in events]
    if len(pts) < 32:
        return None
    t = np.array([p[0] for p in pts], dtype=float)
    w = np.array([p[1] for p in pts], dtype=float)
    end = float(duration or t.max()) + 1.0
    strong = w >= 0.5
    if strong.sum() < 16:
        strong = w >= np.quantile(w, 0.7)
    ts, ws = t[strong], w[strong]

    def resultant(period, tt, ww):
        z = (ww * np.exp(2j * np.pi * tt / period)).sum()
        return abs(z) / ww.sum(), z

    # Scan every tempo finely enough that the beat cannot drift more than a
    # tenth of a beat over the song: a 0.1 % tempo error over four minutes is
    # already half a beat. Strong hits (kick, snare, bass) carry most weight,
    # all notes break ties between related tempos (3:2, 2:1).
    span = max(30.0, float(t.max() - t.min()))
    periods = []
    p = 60.0 / MAX_BPM
    while p <= 60.0 / MIN_BPM:
        periods.append(p)
        p *= 1.0 + 0.1 * p / span
    periods = np.array(periods)
    phases_s = np.exp(2j * np.pi * ts[None, :] / periods[:, None]) if len(periods) * len(ts) < 4e6 else None
    if phases_s is not None:
        r_strong = np.abs((phases_s * ws[None, :]).sum(axis=1)) / ws.sum()
    else:
        r_strong = np.array([resultant(q, ts, ws)[0] for q in periods])
    cand = [i for i in range(1, len(periods) - 1)
            if r_strong[i] >= r_strong[i - 1] and r_strong[i] >= r_strong[i + 1] and r_strong[i] > 0.12]
    if not cand:
        return None
    cand = sorted(cand, key=lambda i: -r_strong[i])[:12]
    best, period = None, None
    for i in cand:
        q = periods[i]
        r_all = resultant(q, t, w)[0]
        bpm = 60.0 / q
        prior = np.exp(-0.5 * (np.log2(bpm / 112.0) / 1.0) ** 2)
        score = (0.6 * r_strong[i] + 0.4 * r_all) * (0.5 + 0.5 * prior)
        if best is None or score > best:
            best, period = score, float(q)
    # polish around the winner
    fine = period * (1.0 + np.linspace(-0.002, 0.002, 201))
    period = float(fine[int(np.argmax([resultant(q, ts, ws)[0] for q in fine]))])
    conf, z = resultant(period, ts, ws)
    if conf < 0.15:
        return None
    phase = (np.angle(z) / (2 * np.pi)) * period % period

    # Local phase correction follows small tempo drifts (live drummers,
    # rubato) without letting single notes pull the grid around.
    first = int(np.floor((0.0 - phase) / period)) - 1
    last = int(np.ceil((end - phase) / period)) + 1
    base = np.array([phase + i * period for i in range(first, last + 1)])
    offsets = np.full(len(base), np.nan)
    for i, b in enumerate(base):
        m = np.abs(t - b) <= 4 * period
        if m.sum() < 4:
            continue
        zz = (w[m] * np.exp(2j * np.pi * (t[m] - b) / period)).sum()
        if abs(zz) / w[m].sum() < 0.2:
            continue
        offsets[i] = np.angle(zz) / (2 * np.pi) * period
    if np.isnan(offsets).all():
        offsets[:] = 0.0
    idx = np.arange(len(base))
    good = ~np.isnan(offsets)
    offsets = np.interp(idx, idx[good], offsets[good])
    smooth = np.array([np.median(offsets[max(0, i - 3):i + 4]) for i in idx])
    smooth = np.clip(smooth, -0.25 * period, 0.25 * period)
    times = base + smooth
    for i in range(1, len(times)):
        times[i] = max(times[i], times[i - 1] + 0.5 * period)
    return Beats(period, [float(v) for v in times], float(conf))


def heard_beats(times, duration):
    """Beats found in the recording itself, smoothed and carried on to both ends."""
    try:
        import numpy as np
    except ImportError:
        return None
    t = np.array(sorted(times or ()), dtype=float)
    if len(t) < 16:
        return None
    period = float(np.median(np.diff(t)))
    # Number the beats, so that a skipped one leaves a gap instead of a long beat.
    n = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(t) / period)))])
    line = np.array([np.polyval(np.polyfit(n[max(0, i - 8):i + 9], t[max(0, i - 8):i + 9], 1), n[i]) for i in range(len(t))])
    index = np.arange(n[0], n[-1] + 1)
    full = np.interp(index, n, line)
    period = float((full[-1] - full[0]) / (len(full) - 1))
    before = int(np.ceil((full[0] + period) / period)) + 1
    after = int(np.ceil(max(0.0, (duration or 0) - full[-1]) / period)) + 2
    full = np.concatenate([full[0] - period * np.arange(before, 0, -1), full, full[-1] + period * np.arange(1, after + 1)])
    return Beats(period, [float(v) for v in full], 1.0)


class Grid:
    """Maps seconds to redstone ticks on the song's own beat."""

    def __init__(self, beats, base_speed=1.0):
        import numpy as np
        self.np = np
        self.beats = beats
        self.times = np.array(beats.times)
        choice = None
        for m in (1, 2, 4):
            k = int(round(m * beats.period * 10.0 / base_speed))
            if k < 2:
                continue
            speed = m * beats.period * 10.0 / k
            dev = abs(speed / base_speed - 1.0)
            # A beat of a whole, even number of ticks keeps eighths equal; that is
            # worth a slightly larger tempo change than a beat that limps.
            cost = dev + (0.09 if k % m else 0.02 if (k // m) % 2 else 0.0)
            if dev <= MAX_DEVIATION and (choice is None or cost < choice[3]):
                choice = (m, k, speed, cost)
        self.ok = choice is not None
        if not self.ok:
            return
        self.beats_per_unit, self.ticks_per_unit, self.speed, _ = choice
        self.ticks_per_beat = self.ticks_per_unit / float(self.beats_per_unit)
        self.offset = -self.position(0.0) * self.ticks_per_beat
        self.moved = []

    def position(self, t):
        """Fractional beat index of time t (beat i starts at times[i])."""
        bt = self.times
        i = int(self.np.searchsorted(bt, t, side="right")) - 1
        i = min(max(i, 0), len(bt) - 2)
        return i + (t - bt[i]) / (bt[i + 1] - bt[i])

    @staticmethod
    def snap(pos):
        whole = int(pos // 1)
        frac = pos - whole
        s = frac * 4.0
        if abs(s - round(s)) <= 0.35:
            return whole + round(s) / 4.0, True
        s = frac * 3.0
        if abs(s - round(s)) <= 0.2:
            return whole + round(s) / 3.0, True
        return pos, False

    def tick(self, t):
        pos = self.position(t)
        q, snapped = self.snap(pos)
        if snapped:
            self.moved.append(abs(q - pos) * self.beats.period)
        return max(0, int(round(q * self.ticks_per_beat + self.offset)))

    def free_tick(self, t):
        """Nearest redstone tick without forcing the note onto a sixteenth."""
        return max(0, int(round(self.position(t) * self.ticks_per_beat + self.offset)))

    def on_subdivision(self, tick, parts=2):
        """True if tick lies on a 1/parts beat subdivision (e.g. an eighth)."""
        x = (tick - self.offset) / self.ticks_per_beat * parts
        return abs(x - round(x)) * self.ticks_per_beat / parts < 0.51


class TempoGrid:
    """Places a MIDI file's own beats on whole redstone ticks.

    Rounding every note to 0.1 s on its own makes even eighths fall 3-2-3-2
    ticks apart: the song limps. Here every beat gets a whole number of ticks
    and notes are placed inside their beat, so each beat has the same shape.
    Tempo changes survive because each beat is rounded separately.
    """

    MAX_CHANGE = 0.13

    def __init__(self, beats, times, base_speed=1.0):
        self.beats = beats
        self.lengths = [max(1e-3, b - a) for a, b in zip(beats, beats[1:])]
        self.ok = False
        self.ticks = []
        if len(self.lengths) < 4 or len(times) < 8:
            return
        pos = [self.position(t) for t in times]
        # A freely played recording ignores the file's beats; leave it alone.
        off = [min(abs(p * d - round(p * d)) / d for d in (4, 6, 8)) for p in pos]
        if sum(o < 0.035 for o in off) < 0.85 * len(off):
            return
        fracs = [(int(p), p - int(p)) for p in pos]
        best = None
        for i in range(-65, 66):
            s = base_speed * (1.0 + i * 0.002)
            ticks = [max(1, int(length * 10.0 / s + 0.5)) for length in self.lengths]
            used = [b for b, _ in fracs]
            change = sum(abs(ticks[b] * 0.1 * base_speed / self.lengths[b] - 1.0) for b in used) / len(used)
            if change > self.MAX_CHANGE:
                continue
            uneven, places = 0.0, set()
            for b, f in fracs:
                x = f * ticks[b]
                uneven += abs(x - int(x + 0.5))
                places.add((b, int(x + 0.5)))
            merged = 1.0 - len(places) / float(len(set(pos)))
            cost = change + 0.5 * uneven / len(fracs) + 1.5 * merged + 1e-4 * abs(i)
            if best is None or cost < best[0]:
                best = (cost, ticks, uneven / len(fracs), change)
        if best is None:
            return
        _, self.ticks, self.uneven, self.change = best
        self.starts = [0]
        for k in self.ticks:
            self.starts.append(self.starts[-1] + k)
        self.ticks_per_beat = sum(self.ticks) / float(len(self.ticks))
        self.speed = sum(self.lengths) / (0.1 * self.starts[-1])
        self.moved = []
        self.ok = True

    def position(self, t):
        import bisect
        i = min(max(bisect.bisect_right(self.beats, t + 1e-6) - 1, 0), len(self.lengths) - 1)
        p = i + max(0.0, (t - self.beats[i]) / self.lengths[i])
        return round(p) if abs(p - round(p)) < 0.012 else p      # tick rounding in the file

    def tick(self, t):
        p = self.position(t)
        b = min(int(p), len(self.ticks) - 1)
        return self.starts[b] + int((p - b) * self.ticks[b] + 0.5)
