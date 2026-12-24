# Railtune

Plays your songs with note blocks in Minecraft. Takes MIDI, NBS, MP3 and WAV. Java Edition only.

![Railtune](docs/demo.gif)

[Türkçe](README.tr.md)

## Install

1. Click the green **Code** button above, then **Download ZIP**, and unzip it.
2. Double-click `install.bat`. It downloads everything, Python included. About 600 MB to download, 2.5 GB on disk.
3. The app opens when it's done. After that, use `railtune.bat`.

If Windows says it "protected your PC", click *More info*, then *Run anyway*. It asks because the file isn't signed.

## Use

Drop a song on the window, listen, swap instruments if you want. Then pick how to hear it in the game:

- Ride a minecart through the notes. Best for long songs.
- Walk next to the line.
- A small machine with a button.

The first two make a new world. The machine can also go in your own survival world: pick a spot on the map, go in and dig it out, and the machine shows up. No cheats needed.

You get the machine for free, so you can't take it apart for blocks. Break one and the whole thing vanishes with no drops. `/trigger railtune1` brings it back.

Back up your world before you add it.

## Good to know

With an MP3 the app has to guess the notes, so some will be wrong. There are no lyrics either, a flute plays the vocals. If you can find a MIDI of the same song, use that, it sounds a lot cleaner.

Made for 1.19.4 and up, tested mostly on 1.21.8 and 26.3. If something breaks on an older version, open an issue.

`build_exe.bat` makes an exe. For the command line, see `python midi2mc.py --help` (in Turkish).

MIT license. Not affiliated with Mojang. [Demucs](https://github.com/adefossez/demucs) and [Basic Pitch](https://github.com/spotify/basic-pitch) do the MP3 part.
