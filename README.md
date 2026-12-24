# Railtune

Turns a song into a note block machine you can play in Minecraft Java. It reads MIDI, Note Block Studio (`.nbs`), MP3 and WAV.

![The app playing Ode to Joy](docs/demo.gif)

[Türkçe](README.tr.md)

You open a song, listen to it, change what you don't like and press a button. You get either a new world or a small machine inside your own survival world.

There are three ways to listen in the game:

- **By minecart.** The notes sit along a rail and you ride past them. This is the best one for full songs, since the music never gets out of earshot.
- **On foot.** Melody, chords, bass and drums each get their own redstone line.
- **Compact.** A small machine with a button. It grows upward or forward, whichever fits your base.

## Running it

You need Windows and Python 3.10 or 3.11.

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

After the first time you can just double-click `railtune.bat`.

For MP3 and WAV, install the bigger set. It pulls in PyTorch, so expect a few gigabytes:

```
.venv\Scripts\python -m pip install -r requirements-audio.txt
```

`build_exe.bat` makes a single exe. The exe opens MIDI and NBS by itself, but still needs the `.venv` folder above for MP3 and WAV.

The app runs in your browser but only talks to your own computer. Nothing gets uploaded. It speaks English, Turkish, German, Spanish, French, Portuguese and Russian.

## Putting it in a survival world

Pick *Compact*, then your own world. The app shows a map of the chunks you have explored. Click a spot or type coordinates, and it tells you which blocks have to be cleared.

It adds one data pack folder to the world and touches nothing else. Go in, dig out the marked area, step outside, and the machine appears for free. You don't need cheats.

Since the machine is free, it can't be mined for materials: if a single block goes missing, the whole thing disappears and drops nothing. That goes for TNT, creepers and pistons too. `/trigger railtune1` builds it again or removes it.

Make a backup of your world first anyway.

## Versions

One pack covers 1.19.4 and later.

| Version | What I checked |
|---|---|
| 1.21.8, 1.21.10, 1.21.11, 26.3 | built, played and broken inside the game's own test server |
| 1.19.4, 1.20, 1.20.6, 1.21.4 | every command and block checked against the game's own lists, not played |

## What to expect from MP3s

MIDI sounds best. For MP3 and WAV, [Demucs](https://github.com/adefossez/demucs) splits the song into instruments and [Basic Pitch](https://github.com/spotify/basic-pitch) guesses the notes. You'll recognise the song, but there will be wrong notes. The singer becomes a flute, so no words.

Other limits come from the game. Redstone moves in steps of 0.1 seconds, so the tempo is nudged a little to keep the beat even. Very fast runs can blur together, and a note block can't hold a note.

Only use songs you're allowed to use. The three demo songs are old enough to be in the public domain.

## Command line

```
python midi2mc.py song.mid --name "My song" --out "%appdata%\.minecraft\saves"
```

`python midi2mc.py --help` lists the rest (the help text is in Turkish). It can also write `.schem`, `.nbs` and a WAV preview.

## The code

Everything is in `railtune/`. A song goes through `events.py` (reading), `arrange.py` (which instrument plays what), one of the `layout_*.py` files (where the blocks go) and `world.py` or `datapack.py` (writing).

Before anything is written, `circuit.py` simulates the redstone from the button press and checks that every note plays once, on the right tick.

```
.venv\Scripts\python -m unittest discover -s tests
```

`tests/oyun_testi.py` runs a machine inside a Minecraft version you have installed (1.21.6 or later). Most comments are in Turkish. Issues in English or Turkish are both fine.

## License

MIT. Not affiliated with Mojang or Microsoft. No game files are included; the preview uses the sounds from your own Minecraft install.
