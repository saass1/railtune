"""Ucretsiz (telifsiz) 3 deneme sarkisi icin MIDI uretir."""
import mido
from mido import Message, MetaMessage, MidiFile, MidiTrack

TPB = 480
N = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def p(name):
    """'E5' -> 76, 'D#5' -> 75, 'G#4' -> 68"""
    base = N[name[0]]
    i = 1
    if name[i] == "#":
        base += 1
        i += 1
    return 12 * (int(name[i:]) + 1) + base


def write(path, bpm, channels):
    """channels: {kanal: (program, [(baslangic_vurus, sure_vurus, nota, hiz), ...])}"""
    mid = MidiFile(ticks_per_beat=TPB)
    tr = MidiTrack()
    mid.tracks.append(tr)
    tr.append(MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    ev = []
    for ch, (prog, notes) in channels.items():
        if ch != 9:
            ev.append((0, 0, Message("program_change", channel=ch, program=prog)))
        for st, du, nt, vel in notes:
            ev.append((int(st * TPB), 1, Message("note_on", channel=ch, note=nt, velocity=vel)))
            ev.append((int((st + du) * TPB), 0, Message("note_off", channel=ch, note=nt, velocity=0)))
    ev.sort(key=lambda e: (e[0], e[1]))
    last = 0
    for t, _, m in ev:
        m.time = t - last
        last = t
        tr.append(m)
    mid.save(path)


def melody(seq, start=0.0, vel=90):
    out, t = [], start
    for name, dur in seq:
        if name is not None:
            out.append((t, dur * 0.95, p(name), vel))
        t += dur
    return out, t


def drums(beats, start=0.0):
    out = []
    for b in range(int(beats)):
        t = start + b
        if b % 4 in (0, 2):
            out.append((t, 0.25, 36, 100))
        if b % 4 in (1, 3):
            out.append((t, 0.25, 38, 95))
        out.append((t, 0.25, 42, 60))
        out.append((t + 0.5, 0.25, 42, 50))
    return out


def bassline(chords, beats_each=4, start=0.0):
    out, t = [], start
    for root, fifth in chords:
        for i in range(int(beats_each)):
            out.append((t + i, 0.9, p(root if i % 2 == 0 else fifth), 85))
        t += beats_each
    return out


# ---- 1) Ode to Joy (Beethoven) ----
q, e, h, dq = 1, 0.5, 2, 1.5
ode_a = [("E4", q), ("E4", q), ("F4", q), ("G4", q), ("G4", q), ("F4", q), ("E4", q), ("D4", q),
         ("C4", q), ("C4", q), ("D4", q), ("E4", q), ("E4", dq), ("D4", e), ("D4", h)]
ode_b = [("E4", q), ("E4", q), ("F4", q), ("G4", q), ("G4", q), ("F4", q), ("E4", q), ("D4", q),
         ("C4", q), ("C4", q), ("D4", q), ("E4", q), ("D4", dq), ("C4", e), ("C4", h)]
m, end = melody(ode_a + ode_b + ode_a + ode_b)
chords = [("C2", "G2"), ("C2", "G2"), ("C2", "G2"), ("G1", "D2")] * 2
write("demos/ode_to_joy.mid", 112, {
    0: (0, m),
    1: (32, bassline([("C2", "G2"), ("C2", "G2"), ("C2", "G2"), ("G1", "D2")] * 4 + [("C2", "G2")] * 0)),
    2: (24, [(b * 4 + k, 0.9, p(n), 58) for b, ch in enumerate(["C", "C", "C", "G"] * 4)
             for k in (1, 3) for n in ({"C": ("C4", "E4", "G4"), "G": ("B3", "D4", "G4")}[ch])]),
    9: (0, drums(end)),
})

# ---- 2) Twinkle Twinkle Little Star ----
tw = [("C5", q), ("C5", q), ("G5", q), ("G5", q), ("A5", q), ("A5", q), ("G5", h),
      ("F5", q), ("F5", q), ("E5", q), ("E5", q), ("D5", q), ("D5", q), ("C5", h),
      ("G5", q), ("G5", q), ("F5", q), ("F5", q), ("E5", q), ("E5", q), ("D5", h),
      ("G5", q), ("G5", q), ("F5", q), ("F5", q), ("E5", q), ("E5", q), ("D5", h),
      ("C5", q), ("C5", q), ("G5", q), ("G5", q), ("A5", q), ("A5", q), ("G5", h),
      ("F5", q), ("F5", q), ("E5", q), ("E5", q), ("D5", q), ("D5", q), ("C5", h)]
m, end = melody(tw)
cho = [("C3", "G3"), ("C3", "G3"), ("F2", "C3"), ("C3", "G3"), ("G2", "D3"), ("C3", "G3")]
cho2 = [("C3", "G3"), ("F2", "C3"), ("C3", "G3"), ("G2", "D3"), ("C3", "G3"), ("F2", "C3"), ("C3", "G3"), ("G2", "C3"), ("C3", "G3"), ("C3", "G3"), ("F2", "C3"), ("C3", "G3")]
write("demos/twinkle_twinkle.mid", 104, {
    0: (73, m),
    1: (24, bassline(cho2, 2)),
})

# ---- 3) Fur Elise (Beethoven) - ilk iki bolum, 3/8 ----
# Birim onaltilik nota; sayi verilmezse sure 1'dir.
A1 = "E5 D#5 E5 D#5 E5 B4 D5 C5 A4:2 - C4 E4 A4 B4:2 - E4 G#4 B4 C5:2 - E4"
A2 = "E5 D#5 E5 D#5 E5 B4 D5 C5 A4:2 - C4 E4 A4 B4:2 - E4 C5 B4"
LEFT = {"Am": "A2 E3 A3", "E": "E2 E3 G#3", "C": "C3 G3 C4", "G": "G2 G3 B3"}


def line(text, start, vel):
    out, t = [], start
    for tok in text.split():
        name, _, d = tok.partition(":")
        d = int(d or 1)
        if name != "-":
            accent = 10 if (t - 2) % 6 == 0 else 0
            out.append((t * 0.25, d * 0.25 * 0.95, p(name), vel + accent))
        t += d
    return out, t


right, left = [], []


def phrase(text, chords, vel):
    """chords: (olcu, akor); olcu 0, giristeki iki notadan sonraki ilk olcudur."""
    global pos
    notes, end = line(text, pos, vel)
    right.extend(notes)
    for bar, chord in chords:
        left.extend(line(LEFT[chord], pos + 2 + 6 * bar, 52)[0])
    pos = end


pos = 0
theme = [(1, "Am"), (2, "E"), (3, "Am")]
phrase(A1, theme, 78)
phrase(A2, theme[:2], 78)
phrase("A4:4", [], 78)
phrase(A1, theme, 86)
phrase(A2, theme[:2], 86)
# orta cumle: bir sonraki olcuye uc nota ile girer
phrase("A4:2 - B4 C5 D5", [], 88)
pos -= 2
bars = "- - E5:3 G4 F5 E5 D5:3 F4 E5 D5 C5:3 E4 D5 C5 B4:2 - E4 - -"
phrase(bars, [(0, "C"), (1, "G"), (2, "Am"), (3, "E")], 90)
pos -= 2
phrase(A1, theme, 78)
phrase(A2, theme[:2], 72)
left.extend(line("A2 E3 A3", pos, 48)[0])
phrase("A4:6", [], 72)
write("demos/fur_elise.mid", 72, {0: (0, right), 1: (0, left)})
print("tamam")
