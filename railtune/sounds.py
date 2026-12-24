"""Dunyanin kaynak paketine giren ozel sesler.

Hedef: oyunda "bu ne ya" dedirtmemek. Bu yuzden sesler sifirdan sentezlenmez;
Minecraft'in kendi nota bloku seslerinden turetilir (oyuncunun kendi
.minecraft klasorundeki dosyalardan, dunyanin paketine yazilir):

* pad   - flut sesinin bir oktav pesi, hafif koro (uc kopya, kucuk perde ve
          zaman farkiyla), yumusak giris ve oda yankisi. Uzun eslik akorlari
          icin; tini yine Minecraft flutu gibi duyulur, sadece daha yumusak ve
          surekli.
* hat   - oyunun hi-hat sesi, tizligi alinmis ve kisa bir yanki eklenmis:
          ayni ses, kulagi tirmalamayan hali.
* clap  - projedeki alkis kaydi, tiz ucu yumusatilmis ve oyunun diger
          sesleriyle ayni seviyeye cekilmis.

Hepsi nota=12'de (F#4, perde 1.0) kaydedilir; nota blogunun perde ayari
normal enstrumanlardaki gibi calisir. Vanilla sesler bulunamazsa pad yoktur
(akorlar harp ile calar), hat oyunun kendi sesi kalir.
"""
import io
import os

from .instruments import SOUND_FILE

RATE = 44100
_CACHE = {}


def _np():
    import numpy as np
    return np


def _asset_root():
    from .world import _asset_root as root
    return os.path.join(root(), "assets", "railtune", "sounds", "percussion")


def _vanilla():
    if "vanilla" not in _CACHE:
        try:
            from . import preview
            _CACHE["vanilla"] = preview._load_samples(_np())
        except Exception:
            _CACHE["vanilla"] = {}
    return _CACHE["vanilla"]


def _read(path):
    import soundfile
    np = _np()
    data, sr = soundfile.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if sr != RATE:
        n = int(len(mono) * RATE / sr)
        mono = np.interp(np.linspace(0, len(mono) - 1, n), np.arange(len(mono)), mono).astype("float32")
    return mono


def _resample(x, ratio):
    """ratio > 1 raises pitch (shorter), < 1 lowers it."""
    np = _np()
    n = int(len(x) / ratio)
    return np.interp(np.arange(n) * ratio, np.arange(len(x)), x).astype("float32")


def _lowpass(x, cutoff):
    np = _np()
    a = 1.0 - np.exp(-2.0 * np.pi * cutoff / RATE)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc += a * (v - acc)
        y[i] = acc
    return y


def _comb(x, delay, gain):
    np = _np()
    y = np.copy(x)
    for start in range(delay, len(y), delay):
        end = min(len(y), start + delay)
        y[start:end] += gain * y[start - delay:end - delay]
    return y


def _allpass(x, delay, gain):
    np = _np()
    y = np.zeros_like(x)
    for start in range(0, len(x), delay):
        end = min(len(x), start + delay)
        prev_x = x[start - delay:end - delay] if start >= delay else np.zeros(end - start, dtype=x.dtype)
        prev_y = y[start - delay:end - delay] if start >= delay else np.zeros(end - start, dtype=x.dtype)
        y[start:end] = -gain * x[start:end] + prev_x + gain * prev_y
    return y


def _room(x, size=1.0, tail=1.2):
    """Small Schroeder reverb; size scales delays, tail is the length added (s)."""
    np = _np()
    pad = np.concatenate([x, np.zeros(int(tail * RATE), dtype="float32")])
    combs = [(1557, 0.80), (1617, 0.79), (1491, 0.78), (1422, 0.77)]
    wet = sum(_comb(pad, int(d * size), g) for d, g in combs) / len(combs)
    for d, g in ((225, 0.5), (556, 0.5)):
        wet = _allpass(wet, max(1, int(d * size)), g)
    return pad, wet.astype("float32")


def _fade(x, attack=0.0, release=0.15):
    np = _np()
    y = np.copy(x)
    a = int(attack * RATE)
    if a:
        y[:a] *= np.linspace(0.0, 1.0, a)
    r = min(len(y), int(release * RATE))
    if r:
        y[-r:] *= np.linspace(1.0, 0.0, r) ** 2
    return y


def _normalize(x, peak):
    np = _np()
    m = float(np.max(np.abs(x))) or 1.0
    return (x / m * peak).astype("float32")


def make_pad(v):
    np = _np()
    flute = v.get("flute")
    if flute is None:
        return None
    low = _resample(flute, 0.5)              # flute is recorded at F#5; pad sits at F#4
    voices = []
    for ratio, delay in ((1.0, 0.0), (1.0035, 0.011), (0.9965, 0.019)):
        d = np.concatenate([np.zeros(int(delay * RATE), dtype="float32"), _resample(low, ratio)])
        voices.append(d)
    n = max(len(d) for d in voices)
    body = sum(np.pad(d, (0, n - len(d))) for d in voices) / 3.0
    harp = v.get("harp")
    if harp is not None:                     # a hint of attack keeps it a "note block"
        body[:len(harp)] += 0.12 * harp[:n]
    body = _fade(body, attack=0.05, release=0.25)
    dry, wet = _room(body, size=1.1, tail=1.0)
    out = _lowpass(0.75 * dry + 0.45 * wet, 4200.0)
    return _normalize(_fade(out, release=0.6), 0.33)


def make_hat(v):
    hat = v.get("hat")
    if hat is None:
        return None
    soft = _lowpass(_lowpass(hat, 5200.0), 7000.0)
    dry, wet = _room(soft, size=0.45, tail=0.18)
    return _normalize(_fade(0.85 * dry + 0.25 * wet, release=0.08), 0.45)


def make_clap(_v):
    path = os.path.join(_asset_root(), "clap.ogg")
    if not os.path.isfile(path):
        return None
    clap = _lowpass(_read(path), 6500.0)
    dry, wet = _room(clap, size=0.6, tail=0.25)
    return _normalize(_fade(0.8 * dry + 0.3 * wet, release=0.1), 0.42)


MAKERS = {"pad": make_pad, "hat": make_hat, "clap": make_clap}


def samples():
    """name -> float32 mono array at RATE, for every sound we could build."""
    if "samples" not in _CACHE:
        out = {}
        try:
            v = _vanilla()
            for name, fn in MAKERS.items():
                try:
                    s = fn(v)
                except Exception:
                    s = None
                if s is not None:
                    out[name] = s
        except ImportError:
            pass
        _CACHE["samples"] = out
    return _CACHE["samples"]


def available():
    return set(samples())


def ogg_bytes(name):
    import soundfile
    buf = io.BytesIO()
    soundfile.write(buf, samples()[name], RATE, format="OGG", subtype="VORBIS")
    return buf.getvalue()


def vanilla_name(inst):
    return "minecraft:note/" + SOUND_FILE[inst]
