import hashlib
import json
import os
import random
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import midi2mc  # noqa: E402
import nbt_reader  # noqa: E402
from railtune import arrange, events, formats, pipeline, world  # noqa: E402
from railtune.events import NoteEvent, Song  # noqa: E402
from railtune.instruments import INSTR, blk, in_range, program_to_instrument  # noqa: E402
from railtune.layout_cart import CART_SPEED, build_cart  # noqa: E402
from railtune.layout_walk import MIN_ROW_LENGTH, build_walk  # noqa: E402

DEMO = os.path.join(ROOT, "demos", "ode_to_joy.mid")
DEMOS = [os.path.join(ROOT, "demos", n) for n in ("fur_elise.mid", "ode_to_joy.mid", "twinkle_twinkle.mid")]
QUIET = lambda m: None  # noqa: E731


def song_of(notes, duration=None):
    evs = [NoteEvent(*n) for n in notes]
    return Song(evs, duration or (max(e.time for e in evs) + 1), {})


class LegacyLayoutTests(unittest.TestCase):
    def test_serpentine_matches_previous_version_block_for_block(self):
        with open(os.path.join(ROOT, "tests", "fixtures", "legacy_layout.json")) as f:
            golden = json.load(f)
        for name, v in golden.items():
            tl = [(t, [tuple(x) for x in notes]) for t, notes in v["timeline"]]
            c = build_walk(tl, 80)
            digest = hashlib.sha256(repr(sorted(c.blocks.items())).encode()).hexdigest()
            self.assertEqual(digest, v["blocks"], name)
            self.assertEqual(c.simulate(), [], name)


class ArrangerTests(unittest.TestCase):
    def test_program_mapping_known(self):
        for p in range(128):
            self.assertIn(program_to_instrument(p), INSTR)

    def test_every_note_lands_in_its_instrument_range(self):
        for path in DEMOS:
            a = arrange.arrange(events.read_midi(path))
            for _, hits in a.steps:
                for h in hits:
                    self.assertTrue(0 <= h.note <= 24, (path, h))

    def test_wide_piano_splits_into_ordered_bands_without_shifting(self):
        random.seed(1)
        notes = []
        for i in range(300):
            notes.append((i * 0.25, random.randint(33, 52), 80, 0.2, 0, 0))
            notes.append((i * 0.25 + 0.125, random.randint(62, 88), 90, 0.2, 0, 0))
        a = arrange.arrange(song_of(notes), arrange.Options(auto_speed=False))
        bands = a.report["parts"][0]["bands"]
        self.assertGreaterEqual(len(bands), 2)
        self.assertEqual(a.report["folded"], 0)

    def test_split_never_inverts_register(self):
        from railtune.arrange import plan_part
        from railtune.instruments import LADDERS
        random.seed(2)
        for _ in range(60):
            lo = random.randint(24, 60)
            pitches = [random.randint(lo, lo + 45) for _ in range(150)]
            pref = random.choice(sorted(LADDERS))
            bands = plan_part(pitches, pref, True, [i * 0.1 for i in range(150)])
            shifts = [b.shift for b in bands]
            self.assertEqual(shifts, sorted(shifts), (pref, [(b.inst, b.lo, b.hi, b.shift) for b in bands]))
            for a, b in zip(bands, bands[1:]):
                self.assertLessEqual(INSTR[a.inst][0], INSTR[b.inst][0])

    def test_stepwise_line_keeps_one_timbre(self):
        # An arpeggio crossing an instrument boundary every other note.
        notes = [(i * 0.25, (45, 52, 57)[i % 3], 80, 0.2, 1, 32) for i in range(60)]
        a = arrange.arrange(song_of(notes), arrange.Options(auto_speed=False))
        self.assertEqual(len(a.report["parts"][0]["bands"]), 1)

    def test_auto_speed_tightens_off_grid_rhythm(self):
        notes = [(i * 0.273, 72, 80, 0.2, 0, 73) for i in range(80)]   # 110 BPM eighths
        a = arrange.arrange(song_of(notes))
        self.assertLess(a.report["timing_ms_after"], a.report["timing_ms_before"] * 0.75)
        self.assertNotEqual(a.speed, 1.0)

    def test_polyphony_limit_keeps_melody_and_bass(self):
        chord = [(0.0, p, 60, 0.5, 0, 0) for p in range(40, 90, 3)]
        full = arrange.arrange(song_of(chord), arrange.Options(auto_speed=False, max_poly=12))
        sounding = [h.pitch for _, hits in full.steps for h in hits]
        a = arrange.arrange(song_of(chord), arrange.Options(auto_speed=False, max_poly=4))
        kept = [h.pitch for _, hits in a.steps for h in hits]
        self.assertIn(max(sounding), kept)
        self.assertIn(min(sounding), kept)
        self.assertGreater(a.report["dropped"], 0)

    def test_pitch_bend_rounds_to_nearest_semitone(self):
        import mido
        m = mido.MidiFile()
        tr = mido.MidiTrack()
        m.tracks.append(tr)
        tr.append(mido.Message("pitchwheel", pitch=4096, time=0))   # +1 semitone
        tr.append(mido.Message("note_on", note=60, velocity=90, time=0))
        tr.append(mido.Message("note_off", note=60, velocity=0, time=240))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "b.mid")
            m.save(path)
            s = events.read_midi(path)
        self.assertEqual(s.events[0].note, 61)
        self.assertTrue(s.events[0].bent)


class CircuitTests(unittest.TestCase):
    def test_simulator_catches_wrong_timing_and_broken_wire(self):
        a = arrange.arrange(events.read_midi(DEMO))
        c = build_walk(a.steps, 80, a.lanes())
        self.assertEqual(c.simulate(), [])
        pos = next(iter(c.notes))
        c.notes[pos] += 3
        self.assertTrue(c.simulate())
        c = build_walk(a.steps, 80, a.lanes())
        d = sorted(c.dust)[40]
        c.dust.discard(d)
        c.blocks[d] = ("minecraft:air", ())
        c.finalize()
        self.assertTrue(c.simulate())

    def test_walk_lanes_all_start_from_one_button(self):
        for path in DEMOS:
            a = arrange.arrange(events.read_midi(path))
            for row in (80, MIN_ROW_LENGTH):
                c = build_walk(a.steps, row, a.lanes())
                self.assertEqual(c.simulate(), [], (path, row))
                self.assertEqual(c.stats["lanes"], len(a.lanes()))


class CartTests(unittest.TestCase):
    def test_demos_play_beside_the_cart(self):
        for path in DEMOS:
            a = arrange.arrange(events.read_midi(path))
            c = build_cart(a.steps)
            self.assertEqual(c.simulate(), [], path)
            self.assertEqual(c.stats["dropped"], 0)
            self.assertLess(c.stats["lag_max"], 6.0)
            self.assertEqual(len(c.entities), 1)

    def test_dense_song_keeps_up(self):
        random.seed(3)
        notes = []
        for i in range(400):
            t = i * 0.1
            notes.append((t, 72 + random.randint(0, 14), 90, 0.1, 0, 73))
            if i % 2 == 0:
                notes.append((t, 55 + random.randint(0, 10), 70, 0.2, 1, 0))
                notes.append((t, [36, 42, 38, 42][(i // 2) % 4], 100, 0.1, 9, 0, True))
            if i % 4 == 0:
                notes.append((t, 33 + random.randint(0, 12), 90, 0.4, 2, 33))
        a = arrange.arrange(song_of(notes), arrange.Options(auto_speed=False))
        c = build_cart(a.steps)
        self.assertEqual(c.simulate(), [])
        self.assertEqual(c.stats["dropped"], 0)
        # Track long enough for the whole song at cart speed.
        self.assertGreaterEqual(c.stats["track_length"], a.steps[-1][0] * CART_SPEED)

    def test_redstone_blocks_touch_nothing_but_rails(self):
        a = arrange.arrange(events.read_midi(DEMO))
        c = build_cart(a.steps)
        for (x, y, z), st in c.blocks.items():
            if st[0] != "minecraft:redstone_block":
                continue
            for n in ((x + 1, y, z), (x - 1, y, z), (x, y, z + 1), (x, y, z - 1), (x, y - 1, z)):
                other = c.blocks.get(n, ("minecraft:air",))[0]
                self.assertIn(other, ("minecraft:air", "minecraft:redstone_block", "minecraft:stone"), n)


class OutputTests(unittest.TestCase):
    def test_cart_world_files_read_back(self):
        with tempfile.TemporaryDirectory() as out:
            folder = pipeline.convert(DEMO, "Test", out, pipeline.make_options(), "cart", log=QUIET)
            level = nbt_reader.read_gz(os.path.join(folder, "level.dat"))
            self.assertEqual(level["Data"]["LevelName"], "Test")
            chunks = []
            for f in os.listdir(os.path.join(folder, "region")):
                chunks += nbt_reader.read_region(os.path.join(folder, "region", f))
            self.assertTrue(chunks)
            names = {p["Name"] for ch in chunks for s in ch["sections"] for p in s["block_states"]["palette"]}
            self.assertIn("minecraft:powered_rail", names)
            self.assertIn("minecraft:note_block", names)
            ents = []
            for f in os.listdir(os.path.join(folder, "entities")):
                for ch in nbt_reader.read_region(os.path.join(folder, "entities", f)):
                    ents += ch["Entities"]
            self.assertEqual([e["id"] for e in ents], ["minecraft:minecart"])
            # Exactly one resource pack copy (two copies stopped worlds from opening).
            packs = [os.path.relpath(os.path.join(d, f), folder) for d, _, fs in os.walk(folder)
                     for f in fs if f == "resources.zip"]
            self.assertEqual(packs, ["resources.zip"])
            with zipfile.ZipFile(os.path.join(folder, "resources.zip")) as z:
                defs = json.loads(z.read("assets/minecraft/sounds.json"))
            self.assertEqual(defs["entity.minecart.riding"], {"replace": True, "sounds": []})

    def test_overwrite_guard(self):
        with tempfile.TemporaryDirectory() as out:
            opts = pipeline.make_options()
            pipeline.convert(DEMO, "Test", out, opts, "walk", log=QUIET)
            with self.assertRaises(FileExistsError):
                pipeline.convert(DEMO, "Test", out, opts, "walk", log=QUIET)
            pipeline.convert(DEMO, "Test", out, opts, "walk", overwrite=True, log=QUIET)
            os.makedirs(os.path.join(out, "Other"))
            keep = os.path.join(out, "Other", "keep.txt")
            open(keep, "w").close()
            with self.assertRaises(RuntimeError):
                pipeline.convert(DEMO, "Other", out, opts, "walk", overwrite=True, log=QUIET)
            self.assertTrue(os.path.exists(keep))

    def test_pack_location_follows_data_version(self):
        data = world.build_resource_pack(True)
        for version, expected in ((3700, "resources.zip"), (4800, os.path.join("resourcepacks", "resources.zip"))):
            with tempfile.TemporaryDirectory() as w:
                world.write_resource_pack(w, data, version, QUIET)
                found = [os.path.relpath(os.path.join(d, f), w) for d, _, fs in os.walk(w) for f in fs]
                self.assertEqual(found, [expected])
        self.assertIsNone(world.build_resource_pack(False))

    def test_nbs_round_trip_and_schematic(self):
        song = events.read_midi(DEMO)
        a, c, _ = pipeline.build(song, pipeline.make_options(), "walk")
        with tempfile.TemporaryDirectory() as d:
            nbs = formats.write_nbs(os.path.join(d, "s.nbs"), a, "Ode")
            back = events.read_nbs(nbs)
            self.assertEqual(len(back.events), a.report["events"])
            a2, c2, problems = pipeline.build(back, pipeline.make_options(), "cart")
            self.assertEqual(problems, [])
            schem = nbt_reader.read_gz(formats.write_schem(os.path.join(d, "s.schem"), c, 3700))
            self.assertEqual(schem["Version"], 2)
            self.assertIn("minecraft:note_block[instrument=harp,note=6,powered=false]",
                          {k.split("]")[0] + "]" for k in schem["Palette"]} | set(schem["Palette"]))

    def test_safe_name(self):
        self.assertEqual(midi2mc.safe_name('a<b>:"c"'), "a_b___c_")
        self.assertEqual(midi2mc.safe_name("..."), "Muzik")


class AudioCleanupTests(unittest.TestCase):
    def test_harmonic_ghosts_and_short_notes_removed(self):
        import mido
        import audio_pipeline
        m = mido.MidiFile(type=0, ticks_per_beat=480)
        tr = mido.MidiTrack()
        m.tracks.append(tr)
        tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
        for dt, kind, n, v in [(0, "on", 40, 100), (0, "on", 52, 40), (0, "on", 45, 90),
                               (480, "off", 40, 0), (0, "off", 52, 0), (0, "off", 45, 0),
                               (10, "on", 60, 80), (20, "off", 60, 0)]:
            tr.append(mido.Message("note_on" if kind == "on" else "note_off", note=n, velocity=v, time=dt))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.mid")
            m.save(p)
            self.assertEqual(audio_pipeline.clean_part(p, p + ".c.mid"), (2, 2))
            self.assertEqual(audio_pipeline.clean_part(p, p + ".m.mid", "low"), (1, 3))


class LeadVocalTests(unittest.TestCase):
    def lead_song(self, acc_lo):
        random.seed(7)
        notes = []
        for i in range(240):
            t = i * 0.125
            if (i // 32) % 2 == 0:
                notes.append((t, 72 + random.choice([0, 2, 4, 5, 7]), 90, 0.25, 4, 73))
            notes.append((t, acc_lo + random.randint(0, 10), 70, 0.2, 0, 0))
            if i % 4 == 0:
                notes.append((t, 36 + random.randint(0, 7), 90, 0.4, 1, 32))
            if i % 2 == 0:
                notes.append((t, [36, 42, 38, 42][(i // 2) % 4], 100, 0.1, 9, 0, True))
        s = song_of(notes)
        s.channel_names = {4: "Vokal melodisi", 0: "Diger enstrumanlar", 1: "Bas", 9: "Davul"}
        return s

    def test_vocal_gets_own_lane_and_clashing_accompaniment_is_thinned(self):
        s = self.lead_song(66)   # accompaniment in the harp range, same register as the voice
        on = arrange.arrange(s, arrange.Options(auto_speed=False))
        off = arrange.arrange(s, arrange.Options(auto_speed=False, lead_focus=False))
        self.assertIn("vokal", on.lanes())
        self.assertGreater(on.report["thinned"], 0)
        self.assertEqual(off.report["thinned"], 0)
        for tick, hits in on.steps:
            leads = [h.pitch for h in hits if h.lane == "vokal"]
            for h in hits:
                if h.lane in ("melodi", "eslik"):
                    self.assertFalse(any(abs(h.pitch - p) <= 2 for p in leads), (tick, h))

    def test_cart_puts_vocal_beside_rider_and_band_further_out(self):
        from railtune.layout_cart import FAR_Z
        a = arrange.arrange(self.lead_song(66), arrange.Options(auto_speed=False))
        c = build_cart(a.steps)
        self.assertEqual(c.simulate(), [])
        lane_at = {}
        for tick, hits in a.steps:
            for h in hits:
                lane_at.setdefault((h.inst, h.note), set()).add(h.lane)
        near_right = [p for p in c.notes if 0 < p[2] < FAR_Z]
        far_right = [p for p in c.notes if p[2] >= FAR_Z]
        left = [p for p in c.notes if p[2] < 0]
        # the tune (vocal + top instrument line) rides beside the cart; only
        # chord accompaniment would go to the outer trunk
        self.assertTrue(near_right and left)
        flute_near = sum(1 for p in near_right if c.note_meta[p][0] == "flute")
        self.assertEqual(flute_near, sum(1 for p in c.notes if c.note_meta[p][0] == "flute"))
        self.assertFalse(any(c.note_meta[p][0] == "flute" for p in far_right))

    def test_track_names_mark_the_vocal_channel(self):
        import mido
        m = mido.MidiFile(type=1)
        for name, ch, prog, note in (("Vokal melodisi", 4, 73, 72), ("Bas", 1, 32, 40)):
            tr = mido.MidiTrack()
            tr.append(mido.MetaMessage("track_name", name=name, time=0))
            tr.append(mido.Message("program_change", channel=ch, program=prog, time=0))
            tr.append(mido.Message("note_on", channel=ch, note=note, velocity=90, time=0))
            tr.append(mido.Message("note_off", channel=ch, note=note, velocity=0, time=240))
            m.tracks.append(tr)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "v.mid")
            m.save(path)
            self.assertEqual(events.read_midi(path).lead_channels(), {4})

    def test_vocal_gate_finds_sung_sections_and_drops_leak_notes(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy yok")
        import wave
        import mido
        import audio_pipeline
        sr = 16000
        t = np.arange(sr * 10) / sr
        y = 0.02 * np.random.default_rng(0).standard_normal(len(t))
        y += (((t > 2) & (t < 4.5)) | ((t > 6) & (t < 8))) * 0.4 * np.sin(2 * np.pi * 330 * t)
        with tempfile.TemporaryDirectory() as d:
            wav_path = os.path.join(d, "vocals.wav")
            with wave.open(wav_path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())
            gate = audio_pipeline.vocal_regions(wav_path)
            self.assertEqual([(round(a, 1), round(b, 1)) for a, b in gate], [(2.0, 4.5), (6.0, 8.0)])
            m = mido.MidiFile(type=0, ticks_per_beat=480)
            tr = mido.MidiTrack()
            m.tracks.append(tr)
            tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
            last = 0
            for start in (0.5, 3.0, 5.0, 7.0, 9.0):   # 3.0 and 7.0 are sung, others are leak
                on = int(start * 960)
                tr.append(mido.Message("note_on", note=64, velocity=80, time=on - last))
                tr.append(mido.Message("note_off", note=64, velocity=0, time=300))
                last = on + 300
            midi_path = os.path.join(d, "v.mid")
            m.save(midi_path)
            kept, removed = audio_pipeline.clean_part(midi_path, midi_path + ".c.mid", "high", gate=gate)
            self.assertEqual((kept, removed), (2, 3))


def band_song(bpm=100.0, bars=24, jitter=0.03, seed=3):
    """A transcribed-sounding pop loop: drums, bass, busy guitar, a voice in places."""
    import random
    rnd = random.Random(seed)
    beat = 60.0 / bpm
    prog = [(48, (0, 4, 7)), (43, (7, 11, 2)), (45, (9, 0, 4)), (41, (5, 9, 0))]   # C G Am F
    notes = []
    j = lambda: rnd.uniform(-jitter, jitter)
    for bar in range(bars):
        root, tones = prog[bar % 4]
        for b in range(4):
            t0 = (bar * 4 + b) * beat
            notes.append((t0 + j(), 36 if b % 2 == 0 else 38, 110, 0.1, 9, 0, True))
            for k in range(4):
                notes.append((t0 + k * beat / 4 + j(), 42, 70, 0.05, 9, 0, True))
            notes.append((t0 + j(), root, 100, beat * 0.9, 1, 33))
            for k in range(4):        # strummed sixteenths, full of ghost notes
                for tone in tones:
                    notes.append((t0 + k * beat / 4 + j(), 60 + tone, rnd.randint(50, 100), beat / 4, 2, 24))
                notes.append((t0 + k * beat / 4 + j(), rnd.randint(55, 80), 45, 0.08, 2, 24))
            if 8 <= bar < 16:
                notes.append((t0 + j(), 72 + tones[b % 3], 100, beat * 0.8, 4, 73))
    s = song_of(notes)
    s.channel_names = {1: "Bas", 2: "Gitar", 4: "Vokal melodisi", 9: "Davul"}
    return s


class GrooveTests(unittest.TestCase):
    def setUp(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy yok")

    def test_finds_tempo_and_locks_beats_to_whole_ticks(self):
        from railtune import groove
        for bpm in (92.0, 100.0, 128.0, 81.0):
            s = band_song(bpm)
            b = groove.find_beats(s.events, s.duration)
            self.assertIsNotNone(b, bpm)
            ratio = b.bpm / bpm
            self.assertTrue(any(abs(ratio - r) < 0.01 for r in (0.5, 1.0, 2.0)), (bpm, b.bpm))
            g = groove.Grid(b)
            self.assertTrue(g.ok)
            self.assertLessEqual(abs(g.speed - 1.0), groove.MAX_DEVIATION + 1e-9)
            self.assertAlmostEqual(g.ticks_per_unit, round(g.ticks_per_unit))

    def test_beat_grid_removes_jitter(self):
        s = band_song(100.0, jitter=0.035)
        a = arrange.arrange(s, arrange.Options(beat_grid=True, max_poly=12))
        self.assertTrue(a.report["beat_grid"])
        kicks = sorted(h.tick for t, hs in a.steps for h in hs if h.voice in ("", "basedrum") and h.inst == "basedrum")
        gaps = {b - a_ for a_, b in zip(kicks, kicks[1:])}
        # every kick (beats 1 and 3) lands exactly the same number of ticks apart
        self.assertEqual(len(gaps), 1, gaps)


class ReduceTests(unittest.TestCase):
    def test_chords_follow_the_progression_and_tune_hands_over(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy yok")
        from railtune import groove, reduce
        s = band_song(100.0)
        b = groove.find_beats(s.events, s.duration)
        out, info = reduce.simplify(s.events, s.channel_names, s.lead_channels(), b, s.duration)
        self.assertLess(info["chord_notes"], info["replaced"] / 3)
        chords = [e for e in out if e.channel == reduce.CHORD_CHANNEL]
        # bar 1 is C major, bar 2 G major: the notes struck there are those triads
        beat = 0.6
        bar1 = {e.note % 12 for e in chords if 0.2 < e.time < 4 * beat - 0.2}
        bar2 = {e.note % 12 for e in chords if 4 * beat + 0.2 < e.time < 8 * beat - 0.2}
        self.assertEqual(bar1, {0, 4, 7})
        self.assertEqual(bar2, {7, 11, 2})
        for e in chords:
            self.assertTrue(reduce.VOICING_LO <= e.note <= reduce.VOICING_HI)
        # the instruments carry the tune only where the voice rests (bars 8-16 sing)
        tune = [e for e in out if e.channel == reduce.MELODY_CHANNEL]
        self.assertTrue(tune)
        self.assertFalse(any(8 * 4 * beat + 0.1 < e.time < 16 * 4 * beat for e in tune))


class MixTests(unittest.TestCase):
    def test_shared_timbre_gets_a_quiet_copy_and_custom_sounds_need_no_heads(self):
        from railtune import mix
        s = band_song(100.0, bars=12)
        o = pipeline.make_options(beat_grid=True, chords=True, soft_drums=True)
        a, c, problems = pipeline.build(s, o, "cart")
        self.assertEqual(problems, [])
        self.assertEqual(c.block_entities, {})          # no player heads anywhere
        self.assertFalse(any(b[0] == "minecraft:player_head" for b in c.blocks.values()))
        for slot, v in a.mix.voices.items():
            # only the voice may be pushed past a vanilla block's loudness
            self.assertLessEqual(v.volume, 1.0 if v.lane == "vokal" else 1 / 3.0 + 1e-9)
        lead = a.mix.heard("flute")
        pad = [s_ for s_, v in a.mix.voices.items() if v.voice in ("custom_pad", "harp") and v.lane == "eslik"]
        self.assertTrue(pad)
        self.assertLess(a.mix.heard(pad[0]), lead)
        events_ = mix.sound_events(a.mix)
        self.assertIn("block.note_block.flute", events_)
        self.assertTrue(all(e["sounds"][0]["attenuation_distance"] == 48 for e in events_.values()))

    def test_pack_carries_volumes_and_custom_files(self):
        import zipfile
        s = band_song(100.0, bars=6)
        o = pipeline.make_options(beat_grid=True, chords=True, soft_drums=True)
        with tempfile.TemporaryDirectory() as out:
            folder = pipeline.convert(s, "Mix", out, o, "cart", log=QUIET)
            with zipfile.ZipFile(os.path.join(folder, "resources.zip")) as z:
                defs = json.loads(z.read("assets/minecraft/sounds.json"))
                customs = [n for n in z.namelist() if n.startswith("assets/railtune/sounds/custom/")]
            self.assertIn("entity.minecart.riding", defs)
            for e in defs.values():
                for snd in e["sounds"]:
                    if snd["name"].startswith("railtune:"):
                        self.assertIn("assets/railtune/sounds/%s.ogg" % snd["name"].split(":")[1], customs)

    def test_soft_drums_thin_hats_and_lower_their_pitch(self):
        s = band_song(100.0, bars=8)
        hard = arrange.arrange(s, arrange.Options(beat_grid=True))
        soft = arrange.arrange(s, arrange.Options(beat_grid=True, soft_drums=True))
        n = lambda a: sum(1 for _, hs in a.steps for h in hs if h.inst == "hat")
        self.assertLess(n(soft), n(hard) * 0.7)
        self.assertTrue(all(h.note <= 12 for _, hs in soft.steps for h in hs if h.inst == "hat"))


class MusicianTests(unittest.TestCase):
    """The techniques note block composers use by hand."""

    def test_midi_beats_get_even_ticks(self):
        # 112 BPM eighths are 2.68 ticks: rounding each note alone gives 3-2-3-2
        beat = 60 / 112.0
        song = song_of([(i * beat / 2, 60 + i % 5, 80, 0.2, 0, 0) for i in range(64)])
        song.beats = [i * beat for i in range(40)]
        a = arrange.arrange(song, arrange.Options(layer="off"))
        ticks = [t for t, _ in a.steps]
        self.assertEqual({b - a_ for a_, b in zip(ticks, ticks[1:])}, {3})

    def test_tempo_changes_survive_the_grid(self):
        beats = [i * 0.5 for i in range(17)] + [8 + i * 0.8 for i in range(1, 20)]
        song = song_of([(b, 60, 80, 0.2, 0, 0) for b in beats[:32]])
        song.beats = beats
        ticks = [t for t, _ in arrange.arrange(song, arrange.Options(layer="off")).steps]
        self.assertEqual((ticks[1] - ticks[0], ticks[31] - ticks[30]), (5, 8))

    def test_tune_is_separated_from_chords_on_one_track(self):
        notes = []
        for i in range(32):
            notes.append((i * 0.5, 74 + i % 4, 90, 0.45, 0, 0))
            notes += [(i * 0.5, p, 70, 0.45, 0, 0) for p in (60, 64, 67)]
        a = arrange.arrange(song_of(notes), arrange.Options(layer="off"))
        for _, hits in a.steps:
            tune = [h.pitch for h in hits if h.lane == "melodi"]
            self.assertEqual(tune, [max(h.pitch for h in hits)])

    def test_same_wanted_level_is_equally_loud_for_every_timbre(self):
        from railtune import mix
        from railtune.instruments import LOUDNESS_DB
        heard = {i: mix._target(i, "melodi") * 10 ** (LOUDNESS_DB[i] / 20) for i in ("flute", "guitar", "bass", "bit")}
        for v in heard.values():
            self.assertAlmostEqual(v, mix.TARGET["melodi"], places=6)

    def test_long_strings_fade_and_soft_notes_get_their_own_level(self):
        notes = [(i * 1.0, 60 + i % 7, 100 if i % 2 else 50, 0.95, 0, 48) for i in range(20)]
        a, _, problems = pipeline.build(song_of(notes), pipeline.make_options(auto_speed=False, layer="off"))
        self.assertEqual(problems, [])
        level = {k: v.target for k, v in a.mix.voices.items()}
        loud = [level[h.inst] for _, hs in a.steps for h in hs if not h.echo and not h.soft]
        soft = [level[h.inst] for _, hs in a.steps for h in hs if not h.echo and h.soft]
        echo = [level[h.inst] for _, hs in a.steps for h in hs if h.echo]
        self.assertTrue(loud and soft and echo)
        self.assertLess(max(soft), min(loud))
        self.assertLess(max(echo), min(loud))

    def test_listener_choices_reach_the_world(self):
        opts = pipeline.make_options(instruments={0: "flute"}, roles={0: "eslik"}, levels={0: 0.5}, layer="off")
        a, _, _ = pipeline.build(events.read_midi(DEMO), opts)
        mine = [h for _, hs in a.steps for h in hs if h.channel == 0]
        self.assertEqual({h.lane for h in mine}, {"eslik"})
        self.assertIn("flute", {h.voice for h in mine})


class RecognisableTests(unittest.TestCase):
    """What made songs from recordings hard to recognise, kept from coming back."""

    def sung(self, beat=60 / 108.0):
        notes = []
        for i in range(240):
            t = i * beat / 2
            notes += [(t, 66 + i % 5, 90, 0.2, 4, 73), (t, 36 + i % 3, 80, 0.3, 1, 32)]
            notes += [(t, p, 60 + p % 9, 0.3, 2, 24) for p in (50, 55, 59, 62, 67)]
        song = song_of(notes)
        song.channel_names = {4: "Vokal melodisi", 1: "Bas", 2: "Gitar"}
        song.heard_beats = [i * beat + 0.01 * (i % 2) for i in range(121)]
        return song

    def test_heard_tempo_wins_over_a_guess_and_eighths_stay_even(self):
        a = arrange.arrange(self.sung(), pipeline.make_options(beat_grid=True, backing=3))
        self.assertAlmostEqual(a.report["tempo_bpm"], 108, delta=0.5)
        self.assertEqual(a.report["beat_ticks"], 6)
        sung = [t for t, hs in a.steps if any(h.lane == "vokal" for h in hs)]
        self.assertEqual({y - x for x, y in zip(sung, sung[1:])}, {3})

    def test_only_game_sounds_and_the_singer_is_in_front(self):
        a, circuit, problems = pipeline.build(self.sung(), pipeline.make_options(beat_grid=True, chords=True, soft_drums=True))
        self.assertEqual(problems, [])
        self.assertEqual(a.mix.custom_files(), [])
        self.assertFalse(any(h.voice.startswith("custom") for _, hs in a.steps for h in hs))
        a, _, _ = pipeline.build(self.sung(), pipeline.make_options(beat_grid=True, backing=3))
        for _, hs in a.steps:
            self.assertLessEqual(sum(h.lane == "eslik" and not h.double for h in hs), 3)
            self.assertFalse(any(h.echo for h in hs if h.lane == "vokal"))
        level = {v.lane: v.target for v in a.mix.voices.values() if not v.detail}
        from railtune.instruments import LOUDNESS_DB
        self.assertGreater(level["vokal"] * 10 ** (LOUDNESS_DB["flute"] / 20), 3 * level["eslik"] * 10 ** (LOUDNESS_DB["guitar"] / 20))

    def test_simple_arrangement_is_one_tune_over_a_little_band(self):
        import random
        rng, song = random.Random(4), self.sung()
        for t in range(0, 60):       # stray syllables and doubled notes, as a transcription has them
            song.events.append(events.NoteEvent(t + rng.random(), 60 + rng.randrange(20), 90, 0.06, 4, 73))
        song.events.sort(key=lambda e: e.time)
        a, _, problems = pipeline.build(song, pipeline.make_options(beat_grid=True, simple=True))
        self.assertEqual(problems, [])
        tune = [(t, h) for t, hs in a.steps for h in hs if h.lane in ("vokal", "melodi")]
        gaps = [y[0] - x[0] for x, y in zip(tune, tune[1:])]
        self.assertGreaterEqual(min(gaps), 2)
        self.assertGreater(len(tune), 150)
        self.assertEqual({h.voice for _, h in tune}, {"harp"})
        for _, hs in a.steps:
            self.assertLessEqual(sum(h.lane == "eslik" for h in hs), 3)
            self.assertLessEqual(sum(h.lane == "bas" for h in hs), 1)
        density = sum(len(hs) for _, hs in a.steps) / a.duration
        self.assertTrue(9 <= density <= 13, density)

    def test_recordings_sound_like_the_plain_game_by_default(self):
        import app
        from railtune import mix, preview
        studio = app.Studio.__new__(app.Studio)
        studio.song, studio.audio = self.sung(), True
        opts = studio._options({})
        self.assertTrue(opts.natural)
        self.assertFalse(opts.simple or opts.chords or opts.backing)
        a, circuit, problems = pipeline.build(studio.song, opts)
        self.assertEqual(problems, [])
        notes = [h for _, hs in a.steps for h in hs]
        self.assertFalse(any(h.echo or h.double or h.count != 1 for h in notes))
        self.assertEqual({h.inst for h in notes if h.lane == "vokal"}, {"flute"})
        self.assertTrue(all(abs(v.volume - 1 / 3) < 1e-9 for v in a.mix.voices.values()))
        # what the pack plays is what an unmodified game plays
        plain = preview.heard_notes(circuit, None)
        packed = preview.heard_notes(circuit, a.mix)
        for x, y in zip(plain, packed):
            self.assertAlmostEqual(x[4], y[4], places=6)
        quiet = studio._options({"parts": {"4": {"level": 0.5}}})
        a, _, _ = pipeline.build(studio.song, quiet)
        self.assertAlmostEqual(next(v.volume for v in a.mix.voices.values() if v.lane == "vokal"), 1 / 6)

    def test_heard_beats_survive_the_midi_file(self):
        import audio_pipeline
        import shutil
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.mid")
            shutil.copy(DEMO, path)
            audio_pipeline._write_beats(path, [0.5, 1.0625, 1.6])
            self.assertEqual(events.read_midi(path).heard_beats, [0.5, 1.062, 1.6])


class OverwriteTests(unittest.TestCase):
    def test_failed_write_keeps_the_old_world(self):
        with tempfile.TemporaryDirectory() as d:
            opts = pipeline.make_options()
            folder = pipeline.convert(DEMO, "Eski", d, opts, log=QUIET)
            before = os.path.getsize(os.path.join(folder, "level.dat"))
            real = world.write_world
            world.write_world = lambda *a, **k: (_ for _ in ()).throw(OSError("disk dolu"))
            try:
                with self.assertRaises(OSError):
                    pipeline.convert(DEMO, "Eski", d, opts, overwrite=True, log=QUIET)
            finally:
                world.write_world = real
            self.assertEqual(os.listdir(d), ["Eski"])
            self.assertEqual(os.path.getsize(os.path.join(folder, "level.dat")), before)


class VoiceTests(unittest.TestCase):
    def test_sung_syllables_and_vibrato(self):
        try:
            import librosa  # noqa: F401
            import numpy as np
        except ImportError:
            self.skipTest("librosa yok")
        import vocal_melody
        sr, parts = 16000, []
        wanted = [57, 57, 57, 60, 62, 60]              # three syllables on one pitch, then a tune
        for p in wanted:
            t = np.arange(int(0.42 * sr)) / sr
            f = 440 * 2 ** ((p - 69 + 0.35 * np.sin(2 * np.pi * 5.5 * t)) / 12)
            phase = 2 * np.pi * np.cumsum(f) / sr
            tone = sum(np.sin(k * phase) / k for k in range(1, 7))
            env = np.minimum(1, t / 0.03) * np.minimum(1, (t[-1] - t) / 0.05)
            parts += [tone * (0.08 + 0.92 * env)]
        notes = vocal_melody.transcribe((0.2 * np.concatenate(parts)).astype("float32"), sr)
        self.assertEqual([n[2] for n in notes], wanted)


class SurvivalTests(unittest.TestCase):
    OPTS = dict(mix=False, plain_blocks=True, sustain=False, layer="off", max_poly=6)

    def build(self, **more):
        height = more.pop("height", 24)
        return pipeline.build(events.read_midi(DEMO), pipeline.make_options(**dict(self.OPTS, **more)), "compact", max_height=height)

    def test_compact_machine_plays_every_note_on_time(self):
        for height in (12, 24, 60):
            arrangement, circuit, problems = self.build(height=height)
            self.assertEqual(problems, [])
            self.assertEqual(circuit.stats["notes"], sum(h.count for _, hs in arrangement.steps for h in hs))
            lo, hi = circuit.bounds()
            self.assertLessEqual(hi[1] - lo[1] + 1, height)
            for (x, y, z), state in circuit.blocks.items():
                if state[0] == "minecraft:sand":
                    self.assertIn((x, y - 1, z), circuit.blocks)      # sand would fall

    def test_grows_up_or_forward_in_any_direction(self):
        size = lambda c: [b - a + 1 for a, b in zip(*c.bounds())]
        song = events.read_midi(DEMO)
        make = lambda **k: pipeline.build(song, pipeline.make_options(**self.OPTS), "compact", **k)
        tower = size(make()[1])
        self.assertGreater(tower[1], max(tower[0], tower[2]))
        for turn in range(4):
            _, circuit, problems = make(direction="forward", turn=turn)
            self.assertEqual(problems, [])
            w, h, d = size(circuit)
            self.assertLessEqual(h, 5)
            self.assertGreater((d, w)[turn % 2], 2 * (w, d)[turn % 2])     # long side: z, x, z, x
            bx, bz = circuit.button[0], circuit.button[2]
            (x0, _, z0), (x1, _, z1) = circuit.bounds()
            self.assertTrue(bx in (x0, x1) or bz in (z0, z1))              # reachable from outside

    def test_flat_world_gets_the_machine_and_the_signature(self):
        from railtune import imza
        for mode in ("compact", "cart", "walk"):
            with tempfile.TemporaryDirectory() as d:
                song = events.read_midi(DEMO)
                built = pipeline.build(song, pipeline.make_options(**self.OPTS), mode)
                blocks, extras, spawn = pipeline._signed(built[1], "Şarkım", mode)
                signs = [p for p, s in blocks.items() if s[0] in imza.SIGN]
                self.assertEqual(len(signs), 1, mode)
                self.assertIn("Railtune", extras[signs[0]]["Text1"])
                if mode == "compact":
                    self.assertEqual(min(p[1] for p in blocks), -60)
                self.assertNotIn(tuple(int(v) for v in spawn), blocks)
                folder = pipeline.convert(song, "Şarkım", d, pipeline.make_options(**self.OPTS), mode, built=built, log=QUIET)
                self.assertTrue(os.path.isfile(os.path.join(folder, "level.dat")))

    def test_too_long_for_the_height_is_reported(self):
        from railtune.layout_compact import TooLong
        long = song_of([(i * 0.2, 60 + i % 12, 80, 0.1, 0, 0) for i in range(4000)])
        with self.assertRaises(TooLong):
            pipeline.build(long, pipeline.make_options(**self.OPTS), "compact", max_height=7)

    def test_excerpt_starts_at_once_and_is_shorter(self):
        whole = self.build()[0]
        part = self.build(start=10.0, end=20.0)[0]
        self.assertEqual(part.steps[0][0], 0)
        self.assertLess(part.duration, 12)
        self.assertGreater(whole.duration, 30)

    def test_pack_guards_and_removes_every_block(self):
        from railtune import datapack
        _, circuit, _ = self.build(instruments={0: "bell"})
        files = datapack.build(circuit, (100, 40, -200), "railtune3")
        blocks, lo, hi, button = datapack.placed(circuit, (100, 40, -200))
        self.assertEqual(lo, (100, 40, -200))
        for folder in ("function", "functions"):
            text = {k.split(folder + "/", 1)[1]: v for k, v in files.items() if "/%s/" % folder in k and k.endswith("mcfunction")}
            for start, word in (("put/", "setblock"), ("scan/", "unless block"), ("cut/", "if block")):
                lines = [l for k, v in text.items() if k.startswith(start) for l in v.splitlines() if word in l]
                self.assertEqual(len(lines), len(blocks), start)
            cells = sum(len(v.splitlines()) for k, v in text.items() if k.startswith("count/"))
            self.assertEqual(cells, (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1) * (hi[2] - lo[2] + 1))
            self.assertIn("gold_block", text["scan/precious.mcfunction"])
            self.assertFalse(any("return" in l.split() for v in text.values() for l in v.splitlines()))
        meta = json.loads(files["pack.mcmeta"])["pack"]
        self.assertEqual((meta["pack_format"], meta["min_format"]), (15, 15))
        self.assertEqual(set(datapack.TEXT), {"tr", "en", "de", "es", "fr", "pt", "ru"})

    def test_pack_is_added_without_touching_the_world(self):
        from railtune import datapack
        with tempfile.TemporaryDirectory() as d:
            _, circuit, _ = self.build()
            for k in (1, 2):
                name = datapack.next_name(d)
                self.assertEqual(name, "railtune%d" % k)
                datapack.write(d, datapack.build(circuit, (0, 0, 60 * k), name))
            self.assertEqual([m["ns"] for m in datapack.installed(d)], ["railtune1", "railtune2"])
            self.assertEqual(os.listdir(d), ["datapacks"])
            with self.assertRaises(FileExistsError):
                datapack.write(d, datapack.build(circuit, (0, 0, 0), "railtune1"))

    def test_saved_world_is_read_back(self):
        from railtune import saves
        with tempfile.TemporaryDirectory() as d:
            blocks = {(x, y, z): blk("stone") for x in range(-20, 20) for z in range(5) for y in (-60, -59)}
            blocks[(3, -58, 2)] = blk("chest", facing="north")
            blocks[(-4, -58, 1)] = blk("water", level=0)
            world.write_world(os.path.join(d, "Ev"), "Ev", blocks, (7, -58, 9))
            self.assertEqual([(w["id"], w["spawn"]) for w in saves.worlds(d)], [("Ev", [7, 9])])
            w = saves.World(os.path.join(d, "Ev"))
            c = saves.read_chunk(w._read(-1, 0), 31)
            names, cells = c.section(-4)
            self.assertEqual(names[cells[-58 + 64, 1, 12]], "water")
            self.assertEqual(names[cells[-60 + 64, 0, 0]], "stone")
            self.assertTrue(w.tile(0, 0).startswith(b"\x89PNG"))
            self.assertEqual(w.look((0, 0, 0), (5, 5, 5))["missing"], 1)   # no height map was saved


class PreviewTests(unittest.TestCase):
    def test_preview_renders_wav(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy yok")
        from railtune import preview
        a = arrange.arrange(events.read_midi(DEMO))
        with tempfile.TemporaryDirectory() as d:
            path, _ = preview.render(a, os.path.join(d, "p.wav"), max_seconds=5)
            self.assertGreater(os.path.getsize(path), 44100)


if __name__ == "__main__":
    unittest.main()
