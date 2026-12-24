"""On dinleme: aranjmani Minecraft'in kendi nota sesleriyle WAV olarak calar.

Sesler oyuncunun kendi .minecraft/assets klasorunden okunur (dosyalari pakete
koymayiz). OGG cozmek icin soundfile, karistirmak icin numpy gerekir; yoksa
basit sentez seslerine doner.
"""
import glob
import json
import os
import wave

from .instruments import INSTR, SOUND_FILE

RATE = 44100


def minecraft_dir():
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA", ""), ".minecraft")
    mac = os.path.expanduser("~/Library/Application Support/minecraft")
    return mac if os.path.isdir(mac) else os.path.expanduser("~/.minecraft")


def _sound_paths():
    root = os.path.join(minecraft_dir(), "assets")
    indexes = sorted(glob.glob(os.path.join(root, "indexes", "*.json")), key=os.path.getmtime, reverse=True)
    for idx in indexes:
        try:
            with open(idx, encoding="utf-8") as f:
                objects = json.load(f).get("objects", {})
        except (OSError, ValueError):
            continue
        found = {}
        for inst, name in SOUND_FILE.items():
            entry = objects.get("minecraft/sounds/note/%s.ogg" % name)
            if entry:
                h = entry["hash"]
                path = os.path.join(root, "objects", h[:2], h)
                if os.path.isfile(path):
                    found[inst] = path
        if found:
            return found
    return {}


def _load_samples(np):
    samples = {}
    try:
        import soundfile
    except ImportError:
        soundfile = None
    if soundfile is not None:
        for inst, path in _sound_paths().items():
            try:
                data, sr = soundfile.read(path, dtype="float32", always_2d=True)
            except Exception:
                continue
            mono = data.mean(axis=1)
            if sr != RATE:
                n = int(len(mono) * RATE / sr)
                mono = np.interp(np.linspace(0, len(mono) - 1, n), np.arange(len(mono)), mono).astype("float32")
            samples[inst] = mono
    return samples


def _synth(np, inst):
    """Fallback timbre: a short plucked tone at F#4 (note 12)."""
    t = np.arange(int(RATE * 0.6)) / RATE
    f = 369.99
    if inst in ("basedrum", "snare", "hat"):
        noise = np.random.default_rng(1).standard_normal(len(t)).astype("float32")
        return (noise * np.exp(-t * (40 if inst == "hat" else 18)) * 0.4).astype("float32")
    tone = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t)
    return (tone * np.exp(-t * 6) * 0.5).astype("float32")


def render(arrangement, path, max_seconds=0, gains=None):
    """Write a WAV preview; returns (path, used_real_sounds).

    gains maps lane -> level, approximating how far each part plays from
    the listener (Minecraft fades sound linearly over 48 blocks)."""
    gains = gains or {}
    import numpy as np
    samples = _load_samples(np)
    real = bool(samples)
    duration = arrangement.duration + 2.0
    if max_seconds:
        duration = min(duration, max_seconds + 2.0)
    out = np.zeros(int(duration * RATE), dtype="float32")
    cache = {}
    custom_slots = {}       # vanilla voices replaced by a softened version (hat)
    mix = getattr(arrangement, "mix", None)
    if mix is not None:
        from . import sounds
        for slot, v in mix.voices.items():
            if v.custom and not v.voice.startswith("custom_") and v.custom in sounds.samples():
                custom_slots[slot] = sounds.samples()[v.custom]
    for tick, hits in arrangement.steps:
        start = int(tick / 10.0 * RATE)
        if start >= len(out):
            break
        for h in hits:
            voice = h.voice or h.inst
            src_custom = None
            if voice.startswith("custom_"):
                from . import sounds
                from .instruments import CUSTOM
                src_custom = sounds.samples().get(CUSTOM.get(voice))
            elif h.inst in custom_slots:
                src_custom = custom_slots[h.inst]
            base_inst = "harp" if voice.startswith("custom_") else voice
            key = (voice, h.note, src_custom is not None)
            if key not in cache:
                src = src_custom if src_custom is not None else samples.get(base_inst)
                if src is None:
                    src = _synth(np, base_inst)
                # note 12 is the recorded pitch; each step is one semitone
                rate = 2.0 ** ((h.note - 12) / 12.0)
                n = int(len(src) / rate)
                cache[key] = np.interp(np.arange(n) * rate, np.arange(len(src)), src).astype("float32")
            snd = cache[key] * (0.35 * h.count * gains.get(h.inst, gains.get(h.lane, 1.0)))
            end = min(len(out), start + len(snd))
            out[start:end] += snd[:end - start]
    peak = float(np.max(np.abs(out))) or 1.0
    out = np.clip(out / max(peak, 1.0) * 0.9, -1, 1)
    pcm = (out * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return path, real


def _voice_sample(np, samples, voice, slot_custom):
    from . import sounds
    from .instruments import CUSTOM
    if voice.startswith("custom_"):
        got = sounds.samples().get(CUSTOM.get(voice))
        if got is not None:
            return got
        voice = {"custom_clap": "snare", "custom_snap": "hat"}.get(voice, "harp")
    elif slot_custom:
        got = sounds.samples().get(slot_custom)
        if got is not None:
            return got
    src = samples.get(voice)
    return src if src is not None else _synth(np, voice)


def heard_notes(circuit, mix=None, mode="cart"):
    """[(tick, slot, voice, note, left gain, right gain, dx, dz)] at the listener's ears.

    Follows Minecraft: a block's sound fades linearly to zero at 16 blocks
    times its volume (three for note blocks), and pans with its direction.
    """
    from .layout_cart import cart_x
    zero = circuit.stats.get("t_zero", 0) or 0
    first = min(circuit.notes.values(), default=0) if mode != "cart" else zero
    (x0, _, z0), (x1, _, z1) = circuit.bounds()
    long_x, long_z = x1 - x0 > 48, z1 - z0 > 48
    out = []
    for (x, y, z), t in circuit.notes.items():
        slot, note = circuit.note_meta[(x, y, z)]
        v = mix.voices.get(slot) if mix is not None else None
        loud = 3.0 * (v.volume if v is not None else 1.0)
        if mode == "cart":
            # rider's ears: rail height plus about a block, facing along the track
            dx, dy, dz = x - cart_x(t) - 0.5, y - (-54.0), z
        elif mode == "compact":
            sx, sy, sz = circuit.spawn           # standing next to the button
            dx, dy, dz = x - sx, y - sy - 1.6, z - sz
            if long_x:                           # longer than notes carry: walking alongside
                dx = 0.0
            elif long_z:
                dz = 0.0
        else:
            dx, dy, dz = 0.0, -1.0, 4.0
        dist = (dx * dx + dy * dy + dz * dz) ** 0.5
        reach = (48.0 if v is not None else 16.0) * max(1.0, loud)
        gain = min(1.0, loud) * max(0.0, 1.0 - dist / reach)
        side = dz / dist if dist > 0.5 else 0.0         # +1 = right ear
        side *= 0.75
        left, right = gain * ((1 - side) / 2) ** 0.5, gain * ((1 + side) / 2) ** 0.5
        out.append((t - first, slot, v.voice if v is not None else slot, note, left, right, dx, dz))
    out.sort(key=lambda n: n[0])
    return out


def render_stereo(circuit, path, mix=None, mode="cart"):
    """WAV of what the rider hears: real samples, real positions, two ears."""
    import numpy as np
    samples = _load_samples(np)
    notes = heard_notes(circuit, mix, mode)
    length = (max((n[0] for n in notes), default=0) / 10.0 + 2.0)
    out = np.zeros((int(length * RATE), 2), dtype="float32")
    cache = {}
    for tick, slot, voice, note, left, right, _, _ in notes:
        key = (slot, voice, note)
        if key not in cache:
            custom = mix.voices[slot].custom if mix is not None and slot in mix.voices else None
            src = _voice_sample(np, samples, voice, custom)
            rate = 2.0 ** ((note - 12) / 12.0)
            n = int(len(src) / rate)
            cache[key] = np.interp(np.arange(n) * rate, np.arange(len(src)), src).astype("float32")
        snd = cache[key]
        start = int(tick / 10.0 * RATE)
        end = min(len(out), start + len(snd))
        if end > start:
            out[start:end, 0] += snd[:end - start] * left
            out[start:end, 1] += snd[:end - start] * right
    # Level by the loud passages, not by one stray peak, and round off the rest.
    level = float(np.percentile(np.abs(out).max(axis=1), 99.5)) or 1.0
    out = np.tanh(out / level * 0.8) * 0.95
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((out * 32767).astype("<i2").tobytes())
    return path, bool(samples)


def available():
    try:
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False
