"""Girdi dosyalarini ortak nota olaylarina cevirir (MIDI, Note Block Studio .nbs)."""
import os
import struct
from collections import defaultdict
from dataclasses import dataclass, field

from .instruments import NBS_ORDER

BEND_RANGE = 2.0  # GM default pitch-bend range in semitones


@dataclass
class NoteEvent:
    time: float            # seconds
    note: int              # MIDI note, pitch bend already rounded in
    velocity: int
    duration: float        # seconds
    channel: int
    program: int = 0
    drum: bool = False
    instrument: str = None  # fixed Minecraft instrument (from .nbs files)
    bent: bool = False      # pitch bend moved this note to another semitone


@dataclass
class Song:
    events: list
    duration: float
    channels: dict = field(default_factory=dict)   # ch -> {"notes": n, "programs": set()}
    tempo_bpm: float = None
    source: str = "midi"
    channel_names: dict = field(default_factory=dict)   # ch -> track name
    beats: list = None      # beat times (s) from the MIDI tempo map; None when unknown
    heard_beats: list = None   # beat times (s) heard in the recording (audio pipeline)

    def lead_channels(self):
        """Channels carrying a sung melody (named by the audio pipeline)."""
        return {ch for ch, name in self.channel_names.items() if "vokal" in name.lower()}


HEARD_BEATS = "railtune-beats "


def _channel_info():
    return defaultdict(lambda: {"notes": 0, "programs": set(), "claps": 0, "snaps": 0})


def _tempo_map_beats(mid):
    """Time in seconds of every quarter note, following all tempo changes."""
    import mido
    tpb = mid.ticks_per_beat
    if not 1 <= tpb <= 32767:
        return None                      # SMPTE time code has no beats
    changes, tick = [(0, 500000)], 0
    for msg in mido.merge_tracks(mid.tracks):
        tick += msg.time
        if msg.type == "set_tempo":
            if changes[-1][0] == tick:
                changes[-1] = (tick, msg.tempo)
            else:
                changes.append((tick, msg.tempo))
    beats, sec, i = [], 0.0, 0
    for b in range(tick // tpb + 3):
        target = b * tpb
        while i + 1 < len(changes) and changes[i + 1][0] <= target:
            sec += (changes[i + 1][0] - changes[i][0]) * changes[i][1] / 1e6 / tpb
            i += 1
        beats.append(sec + (target - changes[i][0]) * changes[i][1] / 1e6 / tpb)
    return beats


def read_midi(path):
    import mido
    mid = mido.MidiFile(path)
    t = 0.0
    prog = defaultdict(int)
    bend = defaultdict(float)
    active = defaultdict(list)          # (ch, note) -> [event, ...]
    events = []
    info = _channel_info()
    tempo = heard = None
    for msg in mid:
        t += msg.time
        if msg.type == "text" and msg.text.startswith(HEARD_BEATS):
            heard = [int(v) / 1000.0 for v in msg.text[len(HEARD_BEATS):].split()]
        elif msg.type == "set_tempo" and tempo is None:
            tempo = mido.tempo2bpm(msg.tempo)
        elif msg.type == "program_change":
            prog[msg.channel] = msg.program
        elif msg.type == "pitchwheel":
            bend[msg.channel] = msg.pitch / 8192.0 * BEND_RANGE
        elif msg.type == "note_on" and msg.velocity > 0:
            ch = msg.channel
            drum = ch == 9
            shift = 0 if drum else int(round(bend[ch]))
            ev = NoteEvent(t, msg.note + shift, msg.velocity, 0.0, ch, prog[ch], drum, bent=shift != 0)
            events.append(ev)
            active[(ch, msg.note)].append(ev)
            info[ch]["notes"] += 1
            info[ch]["programs"].add(prog[ch])
            if drum and msg.note == 75:
                info[ch]["claps"] += 1
            elif drum and msg.note == 76:
                info[ch]["snaps"] += 1
        elif msg.type in ("note_off", "note_on"):
            stack = active.get((msg.channel, msg.note))
            if stack:
                ev = stack.pop(0)
                ev.duration = max(0.0, t - ev.time)
    for stack in active.values():
        for ev in stack:
            ev.duration = max(0.05, t - ev.time)
    names = {}
    for track in mid.tracks:
        name = next((m.name for m in track if m.type == "track_name"), "")
        if name:
            for m in track:
                if hasattr(m, "channel") and m.channel not in names:
                    names[m.channel] = name
    return Song(events, t, dict(info), tempo, "midi", names, _tempo_map_beats(mid) if mid.type != 2 else None,
                heard)


def _nbs_string(data, pos):
    (n,) = struct.unpack_from("<i", data, pos)
    pos += 4
    return data[pos:pos + n].decode("utf-8", "replace"), pos + n


def read_nbs(path):
    """Note Block Studio (v0-v5) dosyasini olaylara cevirir; enstrumanlar korunur."""
    with open(path, "rb") as f:
        data = f.read()
    pos = 0
    (first,) = struct.unpack_from("<h", data, pos)
    pos += 2
    version = 0
    if first == 0:
        version, _vanilla = struct.unpack_from("<BB", data, pos)
        pos += 2
        if version >= 3:
            pos += 2  # song length
    pos += 2  # layer count
    for _ in range(4):  # name, author, original author, description
        _, pos = _nbs_string(data, pos)
    (tempo100,) = struct.unpack_from("<h", data, pos)
    pos += 2
    pos += 3  # auto-saving, duration, time signature
    pos += 20  # minutes, clicks, blocks added/removed
    _, pos = _nbs_string(data, pos)
    if version >= 4:
        pos += 4  # loop on/off, max loop count, loop start tick
    tps = max(tempo100, 1) / 100.0
    events = []
    info = _channel_info()
    tick = -1
    while True:
        (jump,) = struct.unpack_from("<h", data, pos)
        pos += 2
        if jump == 0:
            break
        tick += jump
        layer = -1
        while True:
            (ljump,) = struct.unpack_from("<h", data, pos)
            pos += 2
            if ljump == 0:
                break
            layer += ljump
            inst_id, key = struct.unpack_from("<BB", data, pos)
            pos += 2
            velocity, fine = 100, 0
            if version >= 4:
                velocity, _pan, fine = struct.unpack_from("<BBh", data, pos)
                pos += 4
            if inst_id >= len(NBS_ORDER):
                continue  # custom instruments are not available in vanilla
            inst = NBS_ORDER[inst_id]
            note = key + 21 + int(round(fine / 100.0))
            ch = min(layer, 15)
            drum = inst in ("basedrum", "snare", "hat")
            events.append(NoteEvent(tick / tps, note, max(1, min(127, velocity * 127 // 100)),
                                    0.2, ch, 0, drum, inst))
            info[ch]["notes"] += 1
            info[ch]["programs"].add(0)
    duration = (tick + 1) / tps if tick >= 0 else 0.0
    return Song(events, duration, dict(info), tps * 15.0, "nbs")


def read_song(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".nbs":
        return read_nbs(path)
    return read_midi(path)


def channel_summary(song):
    return {ch: (v["notes"], sorted(v["programs"])) for ch, v in song.channels.items()}


def preview(song, max_points=6000):
    notes = [(e.time, e.note, e.channel) for e in song.events]
    if len(notes) > max_points:
        stride = len(notes) / float(max_points)
        notes = [notes[int(i * stride)] for i in range(max_points)]
    return {"duration": song.duration, "notes": notes}
