#!/usr/bin/env python3
"""
midi2mc.py  -  MIDI / Note Block Studio dosyasini Minecraft Java dunyasina cevirir.

Kullanim:
    python midi2mc.py sarki.mid --name "Sarki Adi" --out "%appdata%/.minecraft/saves"

Varsayilan mod minecart: dunyada minecart'a bin, yanindaki dugmeye bas; muzik
rayin yaninda seninle birlikte akar. --mode walk eski yuruyerek dinleme duzenidir.
"""
import argparse
import os
import sys

from railtune import events, pipeline, preview, world
from railtune.layout_walk import MIN_ROW_LENGTH

safe_name = pipeline.safe_name


def scan_channels(path):
    """Dosyadaki kanallari ozetler: {kanal: (nota_sayisi, [programlar])}"""
    return events.channel_summary(events.read_song(path))


def midi_preview(path, max_points=6000):
    return events.preview(events.read_song(path), max_points)


def main():
    ap = argparse.ArgumentParser(description="MIDI / NBS -> Minecraft Java nota blogu dunyasi")
    ap.add_argument("midi", help=".mid, .midi veya .nbs dosyasi")
    ap.add_argument("--name", help="Dunya (ve sarki) adi; verilmezse dosya adi")
    ap.add_argument("--out", default="./worlds", help="Cikti klasoru (ornek: .minecraft/saves)")
    ap.add_argument("--mode", choices=pipeline.MODES, default="cart",
                    help="cart: minecart ile birlikte akan muzik (varsayilan); walk: yuruyerek dinleme")
    ap.add_argument("--row-length", type=int, default=80, help="Yuruyus modunda toplam satir genisligi")
    ap.add_argument("--max-poly", type=int, default=12, help="Parca basina ayni anda en fazla nota (2-12)")
    ap.add_argument("--speed", type=float, default=1.0, help="Hiz carpani (0.5 = yari hiz)")
    ap.add_argument("--no-auto-speed", action="store_true", help="Ritmi redstone izgarasina oturtma")
    ap.add_argument("--transpose", type=int, default=0, help="Yarim ton kaydirma (-12..12)")
    ap.add_argument("--no-split", action="store_true", help="Genis partileri enstrumanlara bolme")
    ap.add_argument("--tremolo", action="store_true", help="Uzun notalari tekrar cal (yaylilar, org)")
    ap.add_argument("--accents", action="store_true", help="Guclu notalari cift blokla vurgula")
    ap.add_argument("--beat-grid", action="store_true",
                    help="Sarkinin vurusunu bul, notalari 16'lik izgaraya oturt (MP3/WAV kaynakli MIDI icin)")
    ap.add_argument("--chords", action="store_true",
                    help="Kalabalik esligi sade akorlara indir, vokal susunca enstruman ezgisini one al")
    ap.add_argument("--soft-drums", action="store_true", help="Davulu seyrelt ve yumusat")
    ap.add_argument("--no-mix", action="store_true", help="Kaynak paketiyle ses seviyesi dengelemeyi kapat")
    ap.add_argument("--max-seconds", type=float, default=0, help="Sarkinin ilk N saniyesini al")
    ap.add_argument("--skip-channels", default="", help="Atlanacak MIDI kanallari, ornek: 3,4 (0-15)")
    ap.add_argument("--no-drums", action="store_true")
    ap.add_argument("--schem", action="store_true", help="Ayrica .schem (WorldEdit) kaydet")
    ap.add_argument("--nbs", action="store_true", help="Ayrica Note Block Studio (.nbs) kaydet")
    ap.add_argument("--preview", metavar="WAV", help="Minecraft sesleriyle on dinleme WAV dosyasi yaz")
    ap.add_argument("--overwrite", action="store_true", help="Ayni adli dunya varsa uzerine yaz")
    ap.add_argument("--info", action="store_true", help="Sadece kanal/enstruman ozeti yaz")
    ap.add_argument("--data-version", type=int, default=world.DEFAULT_DATA_VERSION,
                    help="Chunk formati (3700 = 1.20.4; yeni surumler acilista yukseltir)")
    ap.add_argument("--version-name", default=world.DEFAULT_VERSION_NAME)
    a = ap.parse_args()

    try:
        skip = {int(x) for x in a.skip_channels.split(",") if x.strip() != ""}
    except ValueError:
        sys.exit("--skip-channels sayilardan olusmali, ornek: 3,4")
    if any(not 0 <= ch <= 15 for ch in skip):
        sys.exit("--skip-channels degerleri 0-15 araliginda olmali.")
    if a.speed <= 0:
        sys.exit("--speed 0'dan buyuk olmali.")
    if a.row_length < MIN_ROW_LENGTH:
        sys.exit("--row-length en az %d olmali." % MIN_ROW_LENGTH)
    if not -24 <= a.transpose <= 24:
        sys.exit("--transpose -24 ile 24 arasinda olmali.")
    if not os.path.isfile(a.midi):
        sys.exit("Dosya bulunamadi: %s" % a.midi)
    name = a.name or os.path.splitext(os.path.basename(a.midi))[0]
    opts = pipeline.make_options(a.speed, a.max_seconds, a.max_poly, skip, a.no_drums,
                                 not a.no_auto_speed, a.transpose, not a.no_split, a.tremolo, a.accents,
                                 beat_grid=a.beat_grid, chords=a.chords, soft_drums=a.soft_drums,
                                 mix=not a.no_mix)
    try:
        song = events.read_song(a.midi)
        if a.info:
            for ch, (n, progs) in sorted(events.channel_summary(song).items()):
                kind = "davul" if ch == 9 else "program " + ",".join(map(str, progs))
                print("kanal %2d: %5d nota  (%s)" % (ch, n, kind))
            return
        built = pipeline.build(song, opts, a.mode, a.row_length)
        pipeline.convert(song, name, a.out, opts, a.mode, a.row_length, a.overwrite,
                         a.data_version, a.version_name, export_schem=a.schem, export_nbs=a.nbs,
                         built=built)
        if a.preview:
            path, real = preview.render(built[0], a.preview, gains=pipeline.lane_gains(built[0], a.mode))
            print("On dinleme yazildi: %s (%s)" % (path, "Minecraft sesleri" if real else "basit sentez"))
    except FileExistsError as e:
        sys.exit("Klasor zaten var; --overwrite kullan veya baska --out sec: %s" % e)
    except ImportError as e:
        sys.exit("Eksik paket: %s" % e)
    except (RuntimeError, ValueError) as e:
        sys.exit(str(e))
    except (OSError, EOFError, KeyError, IndexError, Exception) as e:
        sys.exit("Dosya okunamadi veya gecersiz: %s" % e)


if __name__ == "__main__":
    main()
