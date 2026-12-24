"""Optional local audio-to-MIDI pipeline for MP3/WAV inputs."""
import glob
import os
import shutil
import subprocess
import sys
import threading
from collections import deque


class Cancelled(Exception):
    """Raised when the user cancels a running conversion."""


def _run(args, stage, log, cancel=None):
    env = os.environ.copy()
    # Basic Pitch's CLI prints emoji; Windows Turkish code pages cannot encode them.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env, creationflags=flags)
    tail = deque(maxlen=40)

    def drain():
        for line in proc.stdout:
            line = line.rstrip()
            if line.strip():
                tail.append(line)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    while True:
        try:
            proc.wait(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.wait()
                raise Cancelled()
    reader.join(timeout=5)
    if proc.returncode:
        for line in list(tail)[-24:]:
            log(line)
        raise RuntimeError("%s basarisiz (cikis kodu %d). Yukaridaki arac ciktisina bakin." % (stage, proc.returncode))


def _audio_python():
    """Find the Python 3.10/3.11 environment that has the audio packages.

    A frozen GUI's sys.executable is the app itself, not a Python interpreter;
    subprocess -m therefore cannot run Demucs/Basic Pitch through it.
    """
    frozen = bool(getattr(sys, "frozen", False))
    candidates = []
    if not frozen:
        candidates.append([sys.executable])

    search_dirs = []
    if frozen:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        search_dirs.extend((exe_dir, os.path.dirname(exe_dir)))
    search_dirs.append(os.getcwd())
    # Also support launching the exe from a shortcut with an unrelated cwd.
    for base in list(search_dirs):
        parent = os.path.dirname(base)
        if parent and parent not in search_dirs:
            search_dirs.append(parent)
    for directory in search_dirs:
        for env_name in (".venv", "venv"):
            candidates.append([os.path.join(directory, env_name, "Scripts", "python.exe")])

    # Fallback for a Python 3.11 installation outside the project venv.
    py_launcher = shutil.which("py")
    if py_launcher:
        candidates.append([py_launcher, "-3.11"])
    path_python = shutil.which("python")
    if path_python:
        candidates.append([path_python])

    seen = set()
    for command in candidates:
        if not os.path.isfile(command[0]) and not shutil.which(command[0]):
            continue
        key = tuple(command)
        if key in seen:
            continue
        seen.add(key)
        try:
            probe = subprocess.run(
                command + ["-c", "import demucs, basic_pitch"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=20, check=False,
            )
            if probe.returncode == 0:
                return command
        except (OSError, subprocess.SubprocessError):
            continue
    raise RuntimeError(
        "MP3/WAV donusumu icin Demucs ve Basic Pitch bulunamadi. "
        "Proje klasorundeki .venv ortamini kurun/koruyun ve uygulamayi yeniden acin. "
        "README'deki MP3/WAV kurulum adimlari gerekli."
    )


# Per-stem Basic Pitch settings: a bass line has no business above 400 Hz and
# a voice rarely leaves 80-1100 Hz; limiting the band removes most false notes.
STEM_ARGS = {
    "bass": ["--minimum-frequency", "30", "--maximum-frequency", "400", "--minimum-note-length", "80"],
    "vocals": ["--minimum-frequency", "80", "--maximum-frequency", "1100", "--minimum-note-length", "100",
               "--onset-threshold", "0.6", "--frame-threshold", "0.3"],
    "other": ["--minimum-note-length", "70"],
    "guitar": ["--minimum-note-length", "70"],
    "piano": ["--minimum-note-length", "70"],
}


def _transcribe(stem_path, midi_dir, python_command, log, cancel=None, extra=()):
    _run(python_command + ["-m", "basic_pitch.predict"] + list(extra) + [midi_dir, stem_path],
         "Basic Pitch nota cikarma", log, cancel)
    expected = os.path.join(midi_dir, os.path.splitext(os.path.basename(stem_path))[0] + "_basic_pitch.mid")
    if os.path.isfile(expected):
        return expected
    midis = glob.glob(os.path.join(midi_dir, "*.mid")) + glob.glob(os.path.join(midi_dir, "*.midi"))
    if not midis:
        raise RuntimeError("Basic Pitch MIDI nota dosyasi olusturamadi: " + os.path.basename(stem_path))
    return max(midis, key=os.path.getmtime)


def _transcribe_voice(stem_path, output_path, python_command, log, cancel=None):
    """Sung melody through the singer-specific tracker (vocal_melody.py)."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    _run(python_command + [os.path.join(base, "vocal_melody.py"), stem_path, output_path],
         "Vokal melodisini cikarma", log, cancel)
    return output_path


def clean_part(path, output_path, mono=None, min_len=0.06, gate=None, min_velocity=0):
    """Remove transcription debris; optionally keep one voice (mono='low'/'high').

    - notes shorter than min_len seconds are dropped,
    - quiet notes an octave/twelfth/two octaves above a louder simultaneous
      note are treated as harmonics the model mistook for real notes,
    - mono keeps the lowest (bass) or the strongest-then-highest (melody)
      note of every overlapping cluster,
    - gate (list of (start, end) seconds) keeps only notes that mostly fall
      inside those ranges, min_velocity drops faint notes.
    Returns (kept, removed).
    """
    import mido
    src = mido.MidiFile(path)
    t = 0.0
    active = {}
    notes = []
    for msg in src:
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            active.setdefault((msg.channel, msg.note), []).append((t, msg.velocity))
        elif msg.type in ("note_off", "note_on"):
            stack = active.get((msg.channel, msg.note))
            if stack:
                start, vel = stack.pop(0)
                notes.append([start, t, msg.note, vel])
    total = len(notes)
    notes = [n for n in notes if n[1] - n[0] >= min_len and n[3] >= min_velocity]
    if gate is not None:
        def inside(n):
            covered = sum(max(0.0, min(n[1], b) - max(n[0], a)) for a, b in gate)
            return covered >= 0.5 * (n[1] - n[0])
        notes = [n for n in notes if inside(n)]
    notes.sort()
    drop = set()
    for i, (s0, e0, p0, v0) in enumerate(notes):
        j = i + 1
        while j < len(notes) and notes[j][0] - s0 <= 0.04:
            s1, e1, p1, v1 = notes[j]
            if p1 - p0 in (12, 19, 24) and v1 < 0.7 * v0:
                drop.add(j)
            elif p0 - p1 in (12, 19, 24) and v0 < 0.7 * v1:
                drop.add(i)
            j += 1
    notes = [n for k, n in enumerate(notes) if k not in drop]
    if mono:
        kept = []
        for n in notes:
            if kept and n[0] < kept[-1][1] - 0.02:
                prev = kept[-1]
                if mono == "low":
                    better = n[2] < prev[2]
                else:
                    better = (n[3], n[2]) > (prev[3], prev[2])
                if better:
                    prev[1] = min(prev[1], n[0])
                    if prev[1] - prev[0] < min_len:
                        kept.pop()
                    kept.append(n)
                continue
            kept.append(n)
        notes = kept
    out = mido.MidiFile(type=0, ticks_per_beat=480)
    track = mido.MidiTrack()
    out.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    rows = []
    for s0, e0, p, v in notes:
        rows.append((s0, 1, mido.Message("note_on", note=p, velocity=v)))
        rows.append((e0, 0, mido.Message("note_off", note=p, velocity=0)))
    rows.sort(key=lambda r: (r[0], r[1]))
    prev = 0
    for sec, _, msg in rows:
        tick = max(prev, int(round(sec * 960)))
        track.append(msg.copy(time=tick - prev))
        prev = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    out.save(output_path)
    return len(notes), total - len(notes)


def _combine_parts(parts, output_path):
    """Combine independently transcribed stems as separate MIDI channels."""
    import mido

    result = mido.MidiFile(type=1)
    for name, path, channel, program in parts:
        source = mido.MidiFile(path)
        if not result.tracks:
            result.ticks_per_beat = source.ticks_per_beat
        track = mido.MidiTrack()
        track.append(mido.MetaMessage("track_name", name=name, time=0))
        if channel != 9:
            track.append(mido.Message("program_change", channel=channel, program=program, time=0))
        for msg in mido.merge_tracks(source.tracks):
            if msg.type == "end_of_track":
                continue
            if msg.is_meta:
                if msg.type not in ("track_name", "set_tempo", "time_signature"):
                    continue
                if msg.type == "track_name":
                    continue
                track.append(msg.copy())
                continue
            if not hasattr(msg, "channel"):
                continue
            if msg.type == "program_change":
                track.append(msg.copy(channel=channel, program=program))
            elif channel == 9 and msg.type in ("note_on", "note_off"):
                # Drums have no stable pitch. Turn transcribed register into
                # the three useful GM kit voices: kick, snare and closed hat.
                # 75/76 are reserved by our audio classifier for custom
                # clap/snap sounds and must survive this coarse conversion.
                drum_note = msg.note if msg.note in (75, 76) else (36 if msg.note < 48 else 38 if msg.note < 64 else 42)
                track.append(msg.copy(channel=9, note=drum_note))
            else:
                track.append(msg.copy(channel=channel))
        track.append(mido.MetaMessage("end_of_track", time=0))
        result.tracks.append(track)
    result.save(output_path)


def _read_wav_mono(path, target_sr=22050):
    """Mono float32 samples at target_sr; uses soundfile when present (float WAVs)."""
    import numpy as np
    y = sr = None
    try:
        import soundfile
        data, sr = soundfile.read(path, dtype="float32", always_2d=True)
        y = data.mean(axis=1)
    except Exception:
        import wave
        with wave.open(path, "rb") as wav:
            sr = wav.getframerate()
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            raw = wav.readframes(wav.getnframes())
        if width == 1:
            y = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif width == 2:
            y = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif width == 3:
            triples = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            values = triples[:, 0] | (triples[:, 1] << 8) | (triples[:, 2] << 16)
            values = np.where(values & 0x800000, values - 0x1000000, values)
            y = values.astype(np.float32) / 8388608.0
        elif width == 4:
            y = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
        else:
            raise ValueError("Desteklenmeyen WAV ornekleme genisligi: %d bayt" % width)
        if channels > 1:
            y = y.reshape(-1, channels).mean(axis=1)
    if sr != target_sr and len(y):
        new_size = max(1, int(round(len(y) * float(target_sr) / sr)))
        y = np.interp(np.linspace(0, max(0, len(y) - 1), new_size),
                      np.arange(len(y)), y).astype(np.float32)
        sr = target_sr
    return y, sr


def vocal_regions(stem_path, rel_db=-18.0, min_region=0.3, bridge=0.25):
    """Time ranges where the separated vocal stem really carries singing.

    Demucs leaves a quiet wash of the band in the vocal stem during
    instrumental sections; Basic Pitch turns that wash into false melody
    notes. Singing is far louder than the leak, so a level gate relative to
    the stem's own loud parts (95th percentile) separates the two.
    """
    import numpy as np
    y, sr = _read_wav_mono(stem_path, 16000)
    hop = sr // 20  # 50 ms frames
    n = len(y) // hop
    if n < 4:
        return []
    rms = np.sqrt(np.mean(y[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    loud = np.percentile(rms, 95)
    if loud <= 1e-6:
        return []
    active = rms >= loud * (10 ** (rel_db / 20.0))
    regions = []
    start = None
    for i, a in enumerate(active):
        if a and start is None:
            start = i
        elif not a and start is not None:
            regions.append([start * 0.05, i * 0.05])
            start = None
    if start is not None:
        regions.append([start * 0.05, n * 0.05])
    merged = []
    for r in regions:
        if merged and r[0] - merged[-1][1] <= bridge:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    return [(a, b) for a, b in merged if b - a >= min_region]


def _detect_clap_snap_events(stem_path):
    """Conservative onset heuristic for broad, short clap and snap transients."""
    import numpy as np

    y, sr = _read_wav_mono(stem_path, 22050)
    if not len(y):
        return []
    hop = max(1, sr // 100)  # 10 ms onset envelope
    usable = len(y) // hop * hop
    rms = np.sqrt(np.mean(y[:usable].reshape(-1, hop) ** 2, axis=1)) if usable else np.array([])
    flux = np.maximum(np.diff(rms, prepend=rms[0] if len(rms) else 0.0), 0.0)
    if not len(flux) or float(flux.max()) <= 1e-10:
        return []
    median = float(np.median(flux))
    mad = float(np.median(np.abs(flux - median)))
    threshold = max(median + 4.0 * mad, float(flux.max()) * 0.035)
    onset_frames = []
    last_frame = -10
    for frame in range(1, len(flux) - 1):
        if flux[frame] >= threshold and flux[frame] >= flux[frame - 1] and flux[frame] > flux[frame + 1] and frame - last_frame >= 5:
            onset_frames.append(frame)
            last_frame = frame
    events = []
    eps = 1e-12
    for frame in onset_frames:
        start = int(frame * hop)
        segment = y[start:start + int(0.105 * sr)]
        if len(segment) < int(0.06 * sr):
            continue
        spectrum = np.abs(np.fft.rfft(segment * np.hanning(len(segment))))
        power = spectrum * spectrum
        freqs = np.fft.rfftfreq(len(segment), 1.0 / sr)
        total = float(power.sum()) + eps
        low = float(power[freqs < 180].sum()) / total
        mid = float(power[(freqs >= 180) & (freqs < 2500)].sum()) / total
        high = float(power[freqs >= 2500].sum()) / total
        centroid = float((freqs * spectrum).sum() / (spectrum.sum() + eps))
        flatness = float(np.exp(np.mean(np.log(power + eps))) / (np.mean(power) + eps))
        early = float(np.sqrt(np.mean(segment[:int(0.022 * sr)] ** 2)) + eps)
        late_slice = segment[int(0.035 * sr):int(0.095 * sr)]
        late = float(np.sqrt(np.mean(late_slice ** 2)) + eps)
        decay = early / late

        # Finger snaps are brief and bright; claps have a broader mid/high
        # burst and a slightly longer noisy tail. Reject tonal note attacks.
        kind = None
        if high > 0.48 and low < 0.20 and centroid > 3900 and flatness > 0.07 and decay > 1.45:
            kind = "snap"
        elif mid + high > 0.78 and low < 0.28 and 1450 < centroid < 5200 and flatness > 0.13 and decay > 0.9:
            kind = "clap"
        if kind:
            events.append((start / float(sr), kind))
    # Collapse duplicate peaks from the same hand hit.
    compact = []
    for sec, kind in events:
        if compact and sec - compact[-1][0] < 0.075:
            if kind == "clap":
                compact[-1] = (sec, kind)
        else:
            compact.append((sec, kind))
    return compact


def _merge_clap_snap_events(drum_midi, events, output_path):
    """Replace likely matching Basic Pitch drum hits or add missed clap/snap hits."""
    import mido
    from collections import defaultdict, deque

    source = mido.MidiFile(drum_midi)
    events = sorted(events)
    unused = set(range(len(events)))
    t = 0.0
    active = defaultdict(deque)
    records = []
    for msg in source:
        t += msg.time  # MidiFile iteration yields seconds.
        if msg.type == "end_of_track" or msg.type == "set_tempo":
            continue
        out = msg
        if msg.type == "note_on" and msg.velocity > 0:
            category = "kick" if msg.note < 48 else "snare" if msg.note < 64 else "hat"
            wanted = "clap" if category == "snare" else "snap" if category == "hat" else None
            match = min((i for i in unused if events[i][1] == wanted and abs(events[i][0] - t) <= 0.085),
                        key=lambda i: abs(events[i][0] - t), default=None) if wanted else None
            mapped = (75 if events[match][1] == "clap" else 76) if match is not None else msg.note
            if match is not None:
                unused.remove(match)
            active[(msg.channel, msg.note)].append(mapped)
            out = msg.copy(note=mapped)
        elif msg.type in ("note_off", "note_on"):
            queue = active[(msg.channel, msg.note)]
            if queue:
                out = msg.copy(note=queue.popleft())
        records.append((t, 1 if out.type == "note_on" and out.velocity > 0 else 0, out))
    for i in sorted(unused):
        sec, kind = events[i]
        if kind == "snap":
            # Unmatched "snaps" are nearly always hi-hats (also short and bright).
            continue
        note = 75 if kind == "clap" else 76
        records.append((sec, 1, mido.Message("note_on", channel=0, note=note, velocity=92)))
        records.append((sec + 0.045, 0, mido.Message("note_off", channel=0, note=note, velocity=0)))
    records.sort(key=lambda row: (row[0], row[1]))
    result = mido.MidiFile(type=0, ticks_per_beat=480)
    track = mido.MidiTrack()
    result.tracks.append(track)
    track.append(mido.MetaMessage("track_name", name="Alkis ve siktlatma", time=0))
    track.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    previous = 0
    for sec, _, msg in records:
        tick = max(previous, int(round(sec * 960)))
        track.append(msg.copy(time=tick - previous))
        previous = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    result.save(output_path)


def beat_times(audio_path, work_dir, python_command, log=print, cancel=None):
    """Beat times heard in the full recording (runs where librosa is installed).

    The notes alone can suggest a related but wrong tempo (three beats for
    two), and then every note is pulled onto the wrong grid.
    """
    out = os.path.join(work_dir, "vuruslar.txt")
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    _run(python_command + [os.path.join(base, "vocal_melody.py"), "--vurus", audio_path, out], "Vurus bulma", log, cancel)
    with open(out, encoding="utf-8") as f:
        return [float(v) for v in f.read().split()]


def _write_beats(midi_path, times):
    import mido
    from railtune.events import HEARD_BEATS
    mid = mido.MidiFile(midi_path)
    mid.tracks[0].insert(0, mido.MetaMessage("text", text=HEARD_BEATS + " ".join(str(int(round(t * 1000))) for t in times), time=0))
    mid.save(midi_path)


def audio_to_midi(audio_path, work_dir, log=print, separate_guitar_piano=True, detect_claps=True, cancel=None,
                  vocal_melody=True, singer_tracker=False):
    """Separate vocals/drums/bass/other (and optionally guitar/piano) to MIDI.

    singer_tracker follows the pitch of the voice (vocal_melody.py). It covers
    more of the singing but listeners preferred the note model's vocal line.
    """
    python_command = _audio_python()

    stem_dir = os.path.join(work_dir, "stems")
    os.makedirs(stem_dir, exist_ok=True)
    model = "htdemucs_6s" if separate_guitar_piano else "htdemucs"
    if separate_guitar_piano:
        log("1/3 Sarki vokal, davul, bas, gitar, piyano ve diger enstrumanlara ayriliyor. Ek model ilk seferde indirilebilir...")
    else:
        log("1/3 Sarki vokal, davul, bas ve diger enstrumanlara ayriliyor. Ilk model indirmesi uzun surebilir...")
    _run(
        python_command + ["-m", "demucs", "-n", model, "-o", stem_dir, audio_path],
        "Demucs ses ayirma", log, cancel,
    )
    song_dir = os.path.join(stem_dir, model, os.path.splitext(os.path.basename(audio_path))[0])
    if not os.path.isdir(song_dir):
        matches = glob.glob(os.path.join(stem_dir, "**", "bass.wav"), recursive=True)
        if not matches:
            raise RuntimeError("Demucs ayri ses kanallarini olusturamadi.")
        song_dir = os.path.dirname(matches[0])
    midi_dir = os.path.join(work_dir, "midi")
    os.makedirs(midi_dir, exist_ok=True)
    parts = []
    stem_jobs = [
        ("other", 0, 0, "Diger enstrumanlar"),
        ("bass", 1, 32, "Bas"),
        ("drums", 9, 0, "Davul"),
    ]
    if separate_guitar_piano:
        # These stems add useful separation for pop mixes. Demucs documents
        # the guitar stem as serviceable and the piano stem as artifact-prone.
        stem_jobs.extend((("guitar", 2, 24, "Gitar"), ("piano", 3, 0, "Piyano")))
    if vocal_melody:
        # The sung melody is what makes a pop song recognisable; it is played
        # by a single flute-like voice instead of being thrown away.
        stem_jobs.append(("vocals", 4, 73, "Vokal melodisi"))
    drum_midi = None
    drum_path = None
    for stem, channel, program, label in stem_jobs:
        stem_path = os.path.join(song_dir, stem + ".wav")
        if not os.path.isfile(stem_path):
            log("Uyari: " + stem + " kanali bulunamadi, atlandi.")
            continue
        log("2/3 " + label + " kanali notalara cevriliyor...")
        stem_midi_dir = os.path.join(midi_dir, stem)
        os.makedirs(stem_midi_dir, exist_ok=True)
        if stem == "vocals" and singer_tracker:
            try:
                midi_path = _transcribe_voice(stem_path, os.path.join(stem_midi_dir, "vocals_clean.mid"),
                                              python_command, log, cancel)
                parts.append((label, midi_path, channel, program))
                continue
            except RuntimeError as exc:
                log("   Uyari: vokal takipcisi calismadi (%s); genel nota cikarma kullaniliyor." % exc)
        midi_path = _transcribe(stem_path, stem_midi_dir, python_command, log, cancel, STEM_ARGS.get(stem, ()))
        if stem != "drums":
            cleaned = os.path.join(stem_midi_dir, stem + "_clean.mid")
            mono = {"bass": "low", "vocals": "high"}.get(stem)
            # No gate on the vocals: cutting "unsung" stretches also cut a tenth of
            # the syllables, and listeners preferred the line without it.
            kept, removed = clean_part(midi_path, cleaned, mono)
            if removed:
                log("   %s: %d hatali/hayalet nota temizlendi, %d nota kaldi." % (label, removed, kept))
            midi_path = cleaned
        parts.append((label, midi_path, channel, program))
        if stem == "drums":
            drum_midi, drum_path = midi_path, stem_path
    if not parts:
        raise RuntimeError("Nota cikarmak icin uygun enstruman kanali bulunamadi.")
    extra_midi = None
    if detect_claps and drum_path and drum_midi:
        try:
            log("Ritim: alkis ve parmak siklatma vuruslari araniyor...")
            events = _detect_clap_snap_events(drum_path)
            extra_midi = os.path.join(work_dir, "custom_percussion.mid")
            _merge_clap_snap_events(drum_midi, events, extra_midi)
            parts = [(label, extra_midi if label == "Davul" else path, channel, program)
                     for label, path, channel, program in parts]
            log("Ritim analizi: %d olasi alkis/siklatma olayi." % len(events))
        except Exception as exc:
            log("Uyari: ozel ritim algilamasi atlandi (%s)." % exc)
            extra_midi = None
    combined = os.path.join(work_dir, "song_parts.mid")
    _combine_parts(parts, combined)
    try:
        times = beat_times(audio_path, work_dir, python_command, log, cancel)
        _write_beats(combined, times)
        log("Ritim: sarkinin kendisinde %d vurus duyuldu." % len(times))
    except Cancelled:
        raise
    except Exception as exc:
        log("Uyari: vuruslar sesten okunamadi (%s); notalardan tahmin edilecek." % exc)
    if vocal_melody:
        log("3/3 Vokal melodisi ve enstrumanlar ayri MIDI izlerinde birlestirildi.")
    else:
        log("3/3 Vokal disarida birakildi; bulunan enstruman kanallari ayri MIDI izlerinde birlestirildi.")
    return combined, song_dir
