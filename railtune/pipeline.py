"""Ust seviye akis: dosya -> aranjman -> yerlesim -> dogrulama -> dunya."""
import os
import re
import shutil

from . import arrange as arr_mod, imza
from . import events, formats, world
from . import mix as mix_mod
from .instruments import blk
from .layout_cart import build_cart
from .layout_compact import build_compact
from .layout_walk import MIN_ROW_LENGTH, build_walk

MODES = ("cart", "walk")            # layouts that become a world of their own


def safe_name(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip(" .")
    return s or "Muzik"


def make_options(speed=1.0, max_seconds=0, max_poly=12, skip_channels=(), no_drums=False,
                 auto_speed=True, transpose=0, split_parts=True, tremolo=False, accents=False,
                 lead_focus=True, beat_grid=False, chords=False, soft_drums=False, mix=True,
                 dynamics=True, sustain=True, layer="auto", instruments=None, roles=None, levels=None,
                 start=0.0, end=0.0, plain_blocks=False,
                 game_sounds=True, backing=0, snap_voice=True, simple=False, natural=False):
    return arr_mod.Options(speed=float(speed), auto_speed=bool(auto_speed), max_seconds=float(max_seconds or 0),
                           skip_channels=frozenset(skip_channels), no_drums=bool(no_drums),
                           max_poly=max(2, min(12, int(max_poly))), transpose=int(transpose),
                           split_parts=bool(split_parts), tremolo=bool(tremolo), accents=bool(accents),
                           lead_focus=bool(lead_focus), beat_grid=bool(beat_grid), chords=bool(chords),
                           soft_drums=bool(soft_drums), mix=bool(mix), dynamics=bool(dynamics),
                           sustain=bool(sustain), layer=layer if layer in ("auto", "on", "off") else "auto",
                           instruments=dict(instruments or {}), roles=dict(roles or {}), levels=dict(levels or {}),
                           start=max(0.0, float(start)), end=max(0.0, float(end)), plain_blocks=bool(plain_blocks),
                           game_sounds=bool(game_sounds), backing=int(backing), snap_voice=bool(snap_voice), simple=bool(simple), natural=bool(natural))


def lane_gains(arrangement, mode):
    """Loudness per note-block slot as heard by the listener (for the preview)."""
    m = getattr(arrangement, "mix", None)
    if m is None:
        return {}
    gains = {slot: m.heard(slot) for slot in m.voices}
    top = max(gains.values()) if gains else 1.0
    return {slot: g / top for slot, g in gains.items()} if top > 0 else gains


def build(song, opts, mode="cart", row_length=80, max_height=24, direction="up", turn=0):
    arrangement = arr_mod.arrange(song, opts)
    if not arrangement.steps:
        raise RuntimeError("Secilen ayarlarla calinabilir nota bulunamadi.")
    # The game's own sounds only, unless somebody asks for the made-up ones.
    arrangement.mix = mix_mod.assign(arrangement, () if opts.game_sounds else None, opts.natural) if getattr(opts, "mix", False) else None
    if mode == "cart":
        circuit = build_cart(arrangement.steps)
    elif mode == "compact":
        circuit = build_compact(arrangement.steps, max_height, direction, turn)
    else:
        lanes = arrangement.lanes()
        per_lane = max(MIN_ROW_LENGTH, int(row_length) // max(1, len(lanes))) if len(lanes) > 1 else int(row_length)
        circuit = build_walk(arrangement.steps, per_lane, lanes if len(lanes) > 1 else None)
    problems = circuit.simulate()
    if arrangement.mix is not None:
        mix_mod.finish(arrangement.mix, circuit, mode)
    return arrangement, circuit, problems


def summarize(song, opts, mode="cart", row_length=80):
    arrangement, circuit, problems = build(song, opts, mode, row_length)
    (x0, _, z0), (x1, _, z1) = circuit.bounds()
    rep = arrangement.report
    info = song.channels
    return {
        "mode": mode,
        "duration": arrangement.duration,
        "events": rep["events"],
        "steps": rep["steps"],
        "peak_poly": rep["peak_poly"],
        "dropped": rep["dropped"] + circuit.stats.get("dropped", 0),
        "folded": rep["folded"],
        "thinned": rep.get("thinned", 0),
        "softened": rep.get("softened", 0),
        "doubled": rep.get("doubled", 0),
        "sustained": rep.get("sustained", 0),
        "song_beats": rep.get("song_beats", False),
        "tempo_bpm": rep.get("tempo_bpm"),
        "beat_grid": rep.get("beat_grid", False) and not rep.get("song_beats", False),
        "beat_ticks": rep.get("beat_ticks"),
        "chords": rep.get("chords", 0),
        "replaced": rep.get("replaced", 0),
        "melody_notes": rep.get("melody_notes", 0),
        "mix": mix_mod.describe(arrangement.mix) if arrangement.mix is not None else [],
        "speed": rep["speed"],
        "speed_changed": abs(rep["speed"] - opts.speed) > 1e-6,
        "timing_before": rep["timing_ms_before"],
        "timing_after": rep["timing_ms_after"],
        "parts": rep["parts"],
        "lanes": arrangement.lanes(),
        "channels": events.channel_summary(song),
        "claps": sum(v.get("claps", 0) for v in info.values()),
        "snaps": sum(v.get("snaps", 0) for v in info.values()),
        "width": x1 - x0 + 1,
        "depth": z1 - z0 + 1,
        "note_blocks": circuit.stats["notes"],
        "repeaters": circuit.stats["repeaters"],
        "track_length": circuit.stats.get("track_length", 0),
        "lag_max": circuit.stats.get("lag_max", 0.0),
        "problems": len(problems),
        "problem_list": problems[:8],
        "_arrangement": arrangement,
        "_circuit": circuit,
    }


def _signed(circuit, title, mode):
    """(blocks, block entities, spawn) for a flat world, with the signature near the start."""
    blocks, extras, spawn = dict(circuit.blocks), dict(circuit.block_entities), circuit.spawn
    ground = world.MIN_Y + 4
    if mode == "compact":
        (x0, y0, z0), _ = circuit.bounds()
        up = lambda p: (p[0], p[1] - y0 + ground, p[2])
        blocks, extras = {up(p): s for p, s in blocks.items()}, {up(p): v for p, v in extras.items()}
        extras[up(circuit.sign)] = imza.sign_nbt(title)
        return blocks, extras, (circuit.spawn[0], ground, circuit.spawn[2])
    for dx, dz in ((2, 2), (2, -2), (1, 2), (1, -2), (2, 3), (2, -3), (0, 3), (0, -3), (-2, 2), (-2, -2), (-3, 0)):
        at = (int(spawn[0]) + dx, ground, int(spawn[2]) + dz)
        if not any((at[0], at[1] + k, at[2]) in blocks for k in (-1, 0, 1)):
            blocks[at] = blk("oak_sign", rotation=4, waterlogged="false")       # faces the arriving player
            extras[at] = imza.sign_nbt(title)
            break
    return blocks, extras, spawn


def convert(source, name, out_dir, opts, mode="cart", row_length=80, overwrite=False,
            data_version=world.DEFAULT_DATA_VERSION, version_name=world.DEFAULT_VERSION_NAME,
            log=print, export_schem=False, export_nbs=False, built=None):
    """Kaynak dosyayi (veya Song) dunyaya cevirir; dunya klasorunu dondurur."""
    song = source if isinstance(source, events.Song) else events.read_song(source)
    if built is None:
        built = build(song, opts, mode, row_length)
    arrangement, circuit, problems = built
    folder = os.path.join(out_dir, safe_name(name))
    if os.path.exists(folder):
        if not overwrite:
            raise FileExistsError(folder)
        # Only ever delete something that looks like a Minecraft world.
        if not os.path.isfile(os.path.join(folder, "level.dat")):
            raise RuntimeError("Hedef klasor bir Minecraft dunyasi gibi gorunmuyor, silinmedi: " + folder)
        # Move the old world aside first: if Minecraft has it open this fails
        # before anything is lost, and a failed write puts it back.
        old = folder + ".eski-%d" % os.getpid()
        os.rename(folder, old)
        try:
            result = convert(song, name, out_dir, opts, mode, row_length, False, data_version, version_name,
                             log, export_schem, export_nbs, built)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            os.rename(old, folder)
            raise
        shutil.rmtree(old, ignore_errors=True)
        return result
    blocks, extras, spawn = _signed(circuit, name, mode)
    world.write_world(folder, name, blocks, spawn, data_version, version_name, extras, circuit.entities)
    pack = world.build_resource_pack(mode == "cart", arrangement.mix)
    if pack:
        world.write_resource_pack(folder, pack, data_version, log)
    (x0, _, z0), (x1, _, z1) = circuit.bounds()
    rep = arrangement.report
    log("Dunya yazildi: " + folder)
    log("Sure: %.1f sn | nota blogu: %d | tekrarlayici: %d | alan: %d x %d blok"
        % (arrangement.duration, circuit.stats["notes"], circuit.stats["repeaters"], x1 - x0 + 1, z1 - z0 + 1))
    if rep.get("song_beats"):
        log("Vurus: her vurus %.2f redstone adimi (hiz %.3f)" % (rep["beat_ticks"], rep["speed"]))
    elif rep.get("beat_grid"):
        log("Vurus: %.0f BPM, bir vurus %.2f redstone adimi (hiz %.3f)"
            % (rep["tempo_bpm"], rep["beat_ticks"], rep["speed"]))
    elif abs(rep["speed"] - opts.speed) > 1e-6:
        log("Ritim izgarasi: hiz %.3f yapildi, zamanlama hatasi %.0f ms -> %.0f ms"
            % (rep["speed"], rep["timing_ms_before"], rep["timing_ms_after"]))
    for part in rep["parts"]:
        if part["split"]:
            log("Kanal %d bolundu: %s" % (part["channel"], " + ".join(b[0] for b in part["bands"])))
    log("Oktav katlanan: %d | atilan: %d | devre simulasyonu: %s"
        % (rep["folded"], rep["dropped"] + circuit.stats.get("dropped", 0),
           "TAMAM" if not problems else "%d sorun" % len(problems)))
    if rep.get("chords"):
        log("Eslik sadelestirildi: %d nota yerine %d akor notasi, vokal susunca %d notalik enstruman ezgisi"
            % (rep["replaced"], rep["chords"], rep["melody_notes"]))
    if arrangement.mix is not None:
        log("Ses seviyeleri: " + ", ".join(mix_mod.describe(arrangement.mix)))
    for p in problems[:5]:
        log("  UYARI: " + p)
    if mode == "cart":
        log("Minecart rayi: %d blok | notalar minecart'a en fazla %.1f blok uzakta calar"
            % (circuit.stats["track_length"], circuit.stats["lag_max"]))
    if export_schem:
        path = formats.write_schem(os.path.join(folder, safe_name(name) + ".schem"), circuit, data_version)
        log("Schematic kaydedildi: " + path)
    if export_nbs:
        path = formats.write_nbs(os.path.join(folder, safe_name(name) + ".nbs"), arrangement, name)
        log("Note Block Studio dosyasi kaydedildi: " + path)
    return folder
