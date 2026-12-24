#!/usr/bin/env python3
"""Railtune - studyo arayuzu.

Yalnizca bu bilgisayara (127.0.0.1) acik kucuk bir sunucu ve bir tarayici
penceresi. Ek paket gerektirmez; her istek acilista uretilen gizli anahtari ister.
"""
import collections
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audio_pipeline
from railtune import datapack, events, imza, pipeline, preview, saves
from railtune.instruments import INSTR, PERCUSSION, program_to_instrument
from railtune.layout_compact import FLOOR, TooLong

HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Railtune", "settings.json")
MIDI_EXT, AUDIO_EXT = (".mid", ".midi", ".nbs"), (".mp3", ".wav", ".flac", ".ogg", ".m4a")
MAX_UPLOAD = 300 * 1024 * 1024
LANES = ("vokal", "melodi", "eslik", "bas")
IDLE_EXIT = 240.0      # hidden windows only ping about once a minute
STAGES = (("1/3", "split"), ("2/3", "notes"), ("Ritim", "rhythm"), ("3/3", "join"))


class UserError(Exception):
    """A problem the interface explains; `code` selects the text."""

    def __init__(self, code, detail="", status=400):
        super().__init__(detail or code)
        self.code, self.detail, self.status = code, detail, status


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    data = load_settings()
    data.update(changes)
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def number(data, key, default, lo, hi):
    try:
        v = float(data.get(key, default))
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v)) if v == v else default


class Studio:
    def __init__(self):
        self.lock = threading.Lock()          # song + built arrangement
        self.temp = tempfile.mkdtemp(prefix="railtune_")
        self.song = self.built = self.opts = None
        self.title, self.audio, self.rev, self.mode = "", False, 0, "cart"
        self.cancel = threading.Event()
        self.job = {"running": False, "stage": "", "error": None, "log": []}
        self.last_seen = time.time()
        self.last_world = None
        self.worlds = {}

    # ---- opening a song ----
    def open_file(self, path, title, separate=True, vocal=True):
        ext = os.path.splitext(path)[1].lower()
        if self.job["running"]:
            raise UserError("busy", status=409)
        if ext in MIDI_EXT:
            try:
                song = events.read_song(path)
            except Exception as exc:
                raise UserError("unreadable", str(exc))
            self._set_song(song, title, False)
            return {"ready": True}
        if ext not in AUDIO_EXT:
            raise UserError("format", ext or "?")
        self.cancel.clear()
        self.job = {"running": True, "stage": "check", "error": None, "log": collections.deque(maxlen=200),
                    "since": time.time()}
        threading.Thread(target=self._transcribe, args=(path, title, separate, vocal), daemon=True).start()
        return {"ready": False}

    def _set_song(self, song, title, audio):
        if not song.events:
            raise UserError("empty")
        with self.lock:
            self.song, self.title, self.audio, self.built = song, title, audio, None
            self.rev += 1

    def _transcribe(self, path, title, separate, vocal):
        job, work = self.job, tempfile.mkdtemp(dir=self.temp)

        def log(line):
            job["log"].append(line.strip())
            for mark, stage in STAGES:
                if line.startswith(mark):
                    job["stage"] = stage

        try:
            midi, _ = audio_pipeline.audio_to_midi(path, work, log, separate_guitar_piano=separate,
                                                   cancel=self.cancel, vocal_melody=vocal)
            self._set_song(events.read_song(midi), title, True)
        except audio_pipeline.Cancelled:
            job["error"] = {"code": "cancelled"}
        except UserError as exc:
            job["error"] = {"code": exc.code, "detail": exc.detail}
        except Exception as exc:
            code = "tools" if "bulunamadi" in str(exc) and "Demucs" in str(exc) else "transcribe"
            job["error"] = {"code": code, "detail": str(exc)}
        finally:
            job["running"] = False
            shutil.rmtree(work, ignore_errors=True)

    # ---- arranging ----
    def _options(self, s):
        channels = {}
        for ch, row in (s.get("parts") or {}).items():
            if str(ch).isdigit() and isinstance(row, dict):
                channels[int(ch)] = row
        style = s.get("style") or ("plain" if self.audio else "balanced")
        length = self._length()
        start = number(s, "start", 0, 0, length)
        end = number(s, "end", 0, 0, length)
        simple = self.audio and bool(s.get("chords", False))
        # Songs from recordings keep all their notes at the game's own loudness;
        # listeners picked that over every balanced or thinned version.
        natural = self.audio and not simple and style == "plain"
        cut = dict(natural=natural, start=start, end=end if end > start else 0.0)
        if s.get("mode") == "compact":
            # A survival world keeps its own sounds, so no borrowed voices and no resource pack.
            style = "plain"
            cut.update(mix=False, plain_blocks=True, max_poly=12 if natural else 6)
        drums = s.get("drums", "soft" if self.audio else "full")
        return pipeline.make_options(
            speed=number(s, "speed", 1.0, 0.5, 2.0), transpose=int(number(s, "transpose", 0, -12, 12)),
            skip_channels=[c for c, r in channels.items() if r.get("on") is False],
            no_drums=drums == "off", soft_drums=drums == "soft",
            sustain=style != "plain" and not natural,
            layer="off" if natural else {"plain": "off", "rich": "on"}.get(style, "auto"),
            accents=False, beat_grid=self.audio, simple=simple,
            instruments={c: r["inst"] for c, r in channels.items() if r.get("inst") in INSTR},
            roles={c: r["role"] for c, r in channels.items() if r.get("role") in LANES},
            levels={c: number(r, "level", 1.0, 0.2, 1.6) for c, r in channels.items()}, **cut)

    def _length(self):
        return max((e.time for e in self.song.events), default=0.0) + 0.5

    def arrange(self, settings):
        with self.lock:
            if self.song is None:
                raise UserError("nosong", status=409)
            mode = settings.get("mode") if settings.get("mode") in pipeline.MODES + ("compact",) else "cart"
            opts = self._options(settings)
            try:
                arrangement, circuit, problems = pipeline.build(
                    self.song, opts, mode, max_height=int(number(settings, "height", 24, 7, 96)),
                    direction="forward" if settings.get("dir") == "forward" else "up",
                    turn=0 if settings.get("flat") else int(number(settings, "turn", 0, 0, 3)))
            except TooLong:
                raise UserError("toolong")
            except RuntimeError:
                raise UserError("silent")
            self.built, self.opts, self.mode = (arrangement, circuit, problems), opts, mode
            self.rev += 1
            return self._model()

    def _model(self):
        arrangement, circuit, problems = self.built
        rep, mix = arrangement.report, arrangement.mix
        zero = circuit.stats.get("t_zero", 0) if self.mode == "cart" else min(circuit.notes.values(), default=0)
        low = circuit.bounds()[0][1]
        notes = []
        for pos, t in circuit.notes.items():
            slot, note = circuit.note_meta[pos]
            v = mix.voices.get(slot) if mix else None
            lane = v.lane if v else "ritim" if slot in PERCUSSION else "melodi" if pos[1] else "bas"
            notes.append([t - zero, pos[0], pos[2], note, v.voice if v else slot, lane,
                          round(min(1.0, 3 * v.volume), 2) if v else 1, (pos[1] - low) // FLOOR])
        notes.sort()
        wires = sorted((x, z, (y - low) // FLOOR) for x, y, z in list(circuit.dust) + list(circuit.reps))
        parts = []
        for ch, (count, programs) in sorted(events.channel_summary(self.song).items()):
            drum = any(e.drum for e in self.song.events if e.channel == ch)
            bands = next((p["bands"] for p in rep["parts"] if p["channel"] == ch), [])
            parts.append({"ch": ch, "notes": count, "drum": drum, "name": self.song.channel_names.get(ch, ""),
                          "program": programs[0] if programs else 0, "fixed": self.song.source == "nbs", "auto": program_to_instrument(programs[0])
                          if programs else "harp", "bands": [b[0] for b in bands]})
        (x0, y0, z0), (x1, y1, z1) = circuit.bounds()
        return {
            "rev": self.rev, "title": self.title, "audio": self.audio, "mode": self.mode,
            "duration": arrangement.duration, "zero": zero, "notes": notes, "wires": wires, "parts": parts,
            "size": [x1 - x0 + 1] + ([y1 - y0 + 1] if self.mode == "compact" else []) + [z1 - z0 + 1],
            "length": round(self._length(), 1), "corner": [x0, z0], "blocks": circuit.stats["notes"],
            "problems": len(problems), "dropped": rep["dropped"] + circuit.stats.get("dropped", 0),
            "folded": rep["folded"], "speed": rep["speed"], "beatTicks": rep.get("beat_ticks"),
            "uneven": rep["timing_ms_after"],
        }

    def wav(self):
        with self.lock:
            if self.built is None:
                raise UserError("nosong", status=409)
            arrangement, circuit, _ = self.built
            path = os.path.join(self.temp, "preview.wav")
            _, real = preview.render_stereo(circuit, path, arrangement.mix, self.mode)
            with open(path, "rb") as f:
                return f.read(), real

    # ---- writing the world ----
    def world(self, data):
        name = str(data.get("name") or "").strip()[:80]
        out = str(data.get("out") or "").strip()
        if not name:
            raise UserError("noname")
        if not out or not os.path.isdir(out):
            raise UserError("nofolder", out)
        with self.lock:
            if self.built is None:
                raise UserError("nosong", status=409)
            target = os.path.join(out, pipeline.safe_name(name))
            if os.path.exists(target) and not data.get("overwrite"):
                raise UserError("exists", target, 409)
            log = []
            try:
                folder = pipeline.convert(self.song, name, out, self.opts, self.mode, overwrite=True, log=log.append,
                                          export_schem=bool(data.get("schem")), export_nbs=bool(data.get("nbs")),
                                          built=self.built)
            except PermissionError as exc:
                raise UserError("inuse", str(exc), 409)
            except (OSError, RuntimeError) as exc:
                raise UserError("write", str(exc))
        save_settings(out=out)
        self.last_world = folder
        return {"folder": folder, "log": log}


    # ---- an existing survival world ----
    def _world(self, data):
        out, name = str(data.get("out") or default_saves()), str(data.get("world") or "")
        folder = os.path.join(out, name)
        if not name or os.path.basename(name) != name or not os.path.isfile(os.path.join(folder, "level.dat")):
            raise UserError("nofolder", folder)
        key = os.path.normcase(os.path.abspath(folder))
        with self.lock:
            return self.worlds.setdefault(key, saves.World(folder))

    def _box(self, data):
        """The box the machine takes when its lower corner is at x, y, z."""
        with self.lock:
            if self.built is None or self.mode != "compact":
                raise UserError("nosong", status=409)
            circuit = self.built[1]
        lo = [int(number(data, k, 0, -3e7, 3e7)) for k in "xyz"]
        (x0, y0, z0), (x1, y1, z1) = circuit.bounds()
        return circuit, tuple(lo), (lo[0] + x1 - x0, lo[1] + y1 - y0, lo[2] + z1 - z0)

    def spot(self, data):
        world = self._world(data)
        circuit, lo, hi = self._box(data)
        if data.get("fit") in ("ground", "below"):
            seen = world.look((lo[0], None, lo[2]), (hi[0], None, hi[2]))
            if seen["ground"] is not None:
                y = seen["ground"] + 1 if data["fit"] == "ground" else seen["low"] - (hi[1] - lo[1]) - 1
                y = max(-59, min(319 - (hi[1] - lo[1]), y))
                lo, hi = (lo[0], y, lo[2]), (hi[0], y + hi[1] - lo[1], hi[2])
        return dict(world.look(lo, hi), lo=lo, hi=hi)

    def install(self, data):
        world = self._world(data)
        circuit, lo, hi = self._box(data)
        level = saves._level(world.folder)
        if level["data"] < datapack.MIN_VERSION:
            raise UserError("oldworld")
        if lo[1] < saves.MIN_Y or hi[1] > 319:
            raise UserError("outside")
        if world.look(lo, hi)["missing"]:
            raise UserError("unexplored")
        for other in datapack.installed(world.folder):
            if all(a <= d and c <= b for a, b, c, d in zip(lo, hi, other["lo"], other["hi"])):
                raise UserError("overlap")
        files = datapack.build(circuit, lo, datapack.next_name(world.folder), str(data.get("lang")),
                                title=self.title)
        try:
            folder = datapack.write(world.folder, files)
        except OSError as exc:
            raise UserError("write", str(exc))
        self.last_world = folder
        return dict(json.loads(files["railtune.json"]), open=saves.is_open(world.folder))


STUDIO = Studio()
TOKEN = secrets.token_urlsafe(24)
PICK_LOCK = threading.Lock()


def pick_folder(start):
    import tkinter as tk
    from tkinter import filedialog
    with PICK_LOCK:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askdirectory(parent=root, initialdir=start if os.path.isdir(start) else None) or ""
        finally:
            root.destroy()


def default_saves():
    return os.path.join(preview.minecraft_dir(), "saves")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status, body, kind, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("X-Made-By", "Railtune")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _allowed(self):
        port = self.server.server_address[1]
        if self.headers.get("Host") not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
            return False           # another site pointing its name at this machine
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        given = self.headers.get("X-Key") or (query.get("k") or [""])[0]
        return secrets.compare_digest(given.encode(), TOKEN.encode())

    def _guard(self, action):
        if not self._allowed():
            self.close_connection = True
            return self._json({"error": {"code": "forbidden"}}, 403)
        STUDIO.last_seen = time.time()
        try:
            return action(urllib.parse.urlsplit(self.path).path)
        except UserError as exc:
            return self._json({"error": {"code": exc.code, "detail": exc.detail}}, exc.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return None
        except Exception as exc:
            return self._json({"error": {"code": "internal", "detail": str(exc)}}, 500)

    def do_GET(self):
        self._guard(self._get)

    def do_POST(self):
        self._guard(self._post)

    def _get(self, path):
        if path == "/":
            with open(os.path.join(HERE, "ui", "index.html"), encoding="utf-8") as f:
                page = f.read().replace("__KEY__", TOKEN)
            with open(os.path.join(HERE, "ui", "lang.js"), encoding="utf-8") as f:
                page = page.replace("/*LANGS*/", f.read()).replace("__APP__", imza.APP)
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", [
                ("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; "
                 "style-src 'unsafe-inline'; img-src 'self' data:; media-src blob:; frame-ancestors 'none'"),
                ("Referrer-Policy", "no-referrer")])
        if path == "/api/status":
            job = dict(STUDIO.job, log=list(STUDIO.job["log"])[-60:])
            job["elapsed"] = time.time() - job.pop("since", time.time())
            return self._json({"job": job, "title": STUDIO.title, "hasSong": STUDIO.song is not None,
                               "prefs": load_settings().get("studio") or {},
                               "out": load_settings().get("out") or default_saves()})
        if path == "/api/audio":
            data, real = STUDIO.wav()
            return self._send(200, data, "audio/wav", [("X-Real-Sounds", "1" if real else "0")])
        if path == "/api/tile":
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
            return self._send(200, STUDIO._world(q).tile(int(q["x"]), int(q["z"])), "image/png")
        raise UserError("notfound", path, 404)

    def _body(self):
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_UPLOAD:
            self.close_connection = True
            raise UserError("toolarge", status=413)
        return self.rfile.read(size)

    def _post(self, path):
        body = self._body()
        if path == "/api/open":
            name = os.path.basename(urllib.parse.unquote(self.headers.get("X-Name") or "")).replace("\0", "")
            stem, ext = os.path.splitext(name)
            if ext.lower() not in MIDI_EXT + AUDIO_EXT:
                raise UserError("format", ext or "?")
            target = os.path.join(STUDIO.temp, "song" + ext.lower())
            if STUDIO.job["running"]:
                raise UserError("busy", status=409)
            with open(target, "wb") as f:
                f.write(body)
            return self._json(STUDIO.open_file(target, re.sub(r"[_\s]+", " ", stem).strip() or "Müzik"))
        data = json.loads(body or b"{}")
        if not isinstance(data, dict):
            raise UserError("internal")
        if path == "/api/demo":
            demo = {"ode": "ode_to_joy", "twinkle": "twinkle_twinkle", "elise": "fur_elise"}.get(data.get("id"))
            titles = {"ode": "Ode to Joy", "twinkle": "Twinkle Twinkle", "elise": "Für Elise"}
            if not demo:
                raise UserError("notfound", status=404)
            return self._json(STUDIO.open_file(os.path.join(HERE, "demos", demo + ".mid"), titles[data["id"]]))
        if path == "/api/arrange":
            return self._json(STUDIO.arrange(data))
        if path == "/api/world":
            return self._json(STUDIO.world(data))
        if path == "/api/prefs":
            # The port changes at every start, so the browser cannot remember these itself.
            save_settings(studio={k: str(data[k])[:200] for k in ("lang", "mode", "world") if data.get(k)})
            return self._json({})
        if path == "/api/worlds":
            return self._json({"worlds": [dict(w, old=w["data"] < datapack.MIN_VERSION)
                                          for w in saves.worlds(str(data.get("out") or default_saves()))]})
        if path == "/api/map":
            world = STUDIO._world(data)
            return self._json(dict(world.info(), machines=datapack.installed(world.folder)))
        if path == "/api/spot":
            return self._json(STUDIO.spot(data))
        if path == "/api/install":
            return self._json(STUDIO.install(data))
        if path == "/api/cancel":
            STUDIO.cancel.set()
            return self._json({})
        if path == "/api/folder":
            return self._json({"folder": pick_folder(str(data.get("start") or ""))})
        if path == "/api/reveal":
            if STUDIO.last_world and os.path.isdir(STUDIO.last_world) and hasattr(os, "startfile"):
                os.startfile(STUDIO.last_world)
            return self._json({})
        if path == "/api/bye":
            STUDIO.last_seen = time.time() - IDLE_EXIT + 6      # a reload pings again before this runs out
            return self._json({})
        raise UserError("notfound", path, 404)


def open_window(url):
    """A plain app window in Edge or Chrome; the default browser otherwise."""
    roots = [os.environ.get(k) for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    for tail in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            exe = os.path.join(root, tail)
            if os.path.isfile(exe):
                subprocess.Popen([exe, "--app=" + url, "--window-size=1280,900"])
                return
    webbrowser.open(url)


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 0
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    url = "http://127.0.0.1:%d/?k=%s" % (server.server_address[1], TOKEN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if "--no-window" in sys.argv:
        if "--url-file" in sys.argv:         # the windowed exe has no console to print to
            with open(sys.argv[sys.argv.index("--url-file") + 1], "w") as f:
                f.write(url)
        else:
            print(url, flush=True)
    else:
        open_window(url)
    try:
        while time.time() - STUDIO.last_seen < IDLE_EXIT or STUDIO.job["running"]:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    STUDIO.cancel.set()
    shutil.rmtree(STUDIO.temp, ignore_errors=True)


if __name__ == "__main__":
    main()
