"""Survival paketini gercek Minecraft motorunda dener (elle calistirilir).

Oyunun kendi test sunucusunu gecici bir klasorde acar; oyuncunun dunyalarina
dokunmaz. Surum launcher'da kurulu olmali (1.21.6 ve sonrasi bu test aracini icerir).
    python tests/oyun_testi.py 26.3 [sarki.mid]
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from railtune import datapack, events, pipeline
from railtune.preview import minecraft_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORNER = (1000, 80, 1000)


def game(wanted):
    base = minecraft_dir()
    for path in glob.glob(os.path.join(base, "versions", wanted, wanted + ".json")):
        with open(path, encoding="utf-8") as f:
            info = json.load(f)
        jars = [j for j in glob.glob(os.path.join(base, "versions", "*" + info["id"], "*.jar")) if os.path.getsize(j) > 1e6]
        libs = [os.path.join(base, "libraries", *lib["downloads"]["artifact"]["path"].split("/")) for lib in info["libraries"]
                if "artifact" in lib.get("downloads", {}) and all(r.get("os", {}).get("name", "windows") == "windows" for r in lib.get("rules", []))]
        libs = [p for p in libs if os.path.isfile(p)]
        part = info["javaVersion"]["component"]
        java = glob.glob(os.path.join(os.environ["LOCALAPPDATA"], "Packages", "Microsoft.4297127D64EC6*", "LocalCache", "Local",
                                      "runtime", part, "windows-x64", part, "bin", "java.exe")) + \
            glob.glob(os.path.join(base, "runtime", part, "windows-x64", part, "bin", "java.exe"))
        if jars and java:
            return info["id"], java[0], [jars[0]] + libs
    raise SystemExit("Surum kurulu degil: " + wanted)


def driver(circuit, blocks, lo, hi, button, ticks):
    """Functions that play the player's part and report through the server log."""
    shift = tuple(button[i] - circuit.button[i] for i in range(3))
    box = "x=%d,y=%d,z=%d,dx=%d,dy=%d,dz=%d" % (lo[0] - 6, lo[1] - 6, lo[2] - 6, hi[0] - lo[0] + 12, hi[1] - lo[1] + 12, hi[2] - lo[2] + 12)
    fn, at = {}, {}
    ob = "railtune1_s"
    say = lambda what: "say SONUC " + what

    def check(name, state):
        return ["scoreboard players set #have t 0", "function t:have", "scoreboard players set #items t 0",
                "execute as @e[type=item,%s] run scoreboard players add #items t 1" % box,
                "execute if score #state %s matches %d run %s" % (ob, state, say(name + " durum-dogru")),
                "execute if score #have t matches 0 run " + say(name + " blok-yok"),
                "execute if score #have t matches %d run %s" % (len(blocks), say(name + " bloklar-tam")),
                "execute if score #items t matches 0 run " + say(name + " esya-yok")]
    names = {p: datapack._short(s) for p, s in blocks.items()}
    fn["have"] = ["execute if block %d %d %d minecraft:%s run scoreboard players add #have t 1" % (*p, k) for p, k in names.items()]
    notes = [(tuple(p[i] + shift[i] for i in range(3)), t) for p, t in circuit.notes.items()]
    fn["listen"] = ["execute unless score #n%d t matches 0.. if block %d %d %d minecraft:note_block[powered=true] run scoreboard players operation #n%d t = #t t"
                    % (i, *p, i) for i, (p, _) in enumerate(notes)]
    at[1] = ["forceload add %d %d %d %d" % (lo[0] - 8, lo[2] - 8, hi[0] + 8, hi[2] + 8),
             "scoreboard players set #state %s 9" % ob]
    mid = tuple((a + b) // 2 for a, b in zip(lo, hi))
    at[100] = ["setblock %d %d %d minecraft:stone" % lo, "setblock %d %d %d minecraft:stone" % mid, "setblock %d %d %d minecraft:cave_air" % hi, "function railtune1:again"]
    at[210] = ["execute if score #state %s matches 0 run %s" % (ob, say("dolu-alanda-bekledi")),
               "execute if score #left %s matches 2 run %s" % (ob, say("kalan-2-blok")), "setblock %d %d %d minecraft:air" % lo]
    at[270] = ["execute if score #left %s matches 1 run %s" % (ob, say("kalan-1-blok")), "setblock %d %d %d minecraft:air" % mid]
    sign = "%d %d %d" % tuple(circuit.sign[i] + shift[i] for i in range(3))
    at[340] = check("kurulum", 1) + [
        "execute if data block %s {front_text:{messages:['Railtune',\"Ali'nin şarkısı\",'','']}} run %s" % (sign, say("imza-dogru")),
        "say IMZA", "data get block %s front_text" % sign]
    start = 350
    at[start] = ["setblock %d %d %d minecraft:stone_button[face=floor,facing=east,powered=true]" % button]
    end = start + 2 * ticks + 30
    fn["timing"] = ["scoreboard players set #lo t 9999", "scoreboard players set #hi t -9999", "scoreboard players set #heard t 0"]
    for i, (_, t) in enumerate(notes):
        fn["timing"] += ["execute if score #n%d t matches 0.. run scoreboard players add #heard t 1" % i,
                         "scoreboard players remove #n%d t %d" % (i, start + 2 * t),
                         "scoreboard players operation #lo t < #n%d t" % i, "scoreboard players operation #hi t > #n%d t" % i]
    fn["timing"].append("execute if score #heard t matches %d run %s" % (len(notes), say("butun-notalar-caldi")))
    for k in range(-40, 41):
        fn["timing"] += ["execute if score #lo t matches %d run %s" % (k, say("en-erken %d" % k)),
                         "execute if score #hi t matches %d run %s" % (k, say("en-gec %d" % k))]
    at[end] = ["function t:timing"] + check("calma-sonrasi", 1)
    plain = next(p for p, k in names.items() if k == "smooth_stone" and (p[0], p[1] + 1, p[2]) in names)
    at[end + 10] = ["setblock %d %d %d minecraft:air destroy" % plain]
    at[end + 24] = check("tas-kirildi", 2)
    gold = [p for p, k in names.items() if k in datapack.VALUABLE]
    at[end + 30] = ["function railtune1:again"]
    at[end + 100] = check("yeniden-kurulum", 1) + ["setblock %d %d %d minecraft:air destroy" % gold[0]]
    at[end + 103] = check("altin-kirildi", 2)
    at[end + 110] = ["function railtune1:again"]
    edge = next(p for p in gold if p[2] == lo[2] and (p[0], p[1], p[2] + 1) not in blocks)
    at[end + 180] = check("ucuncu-kurulum", 1) + [
        "setblock %d %d %d minecraft:piston[facing=south]" % (edge[0], edge[1], edge[2] - 1),
        "setblock %d %d %d minecraft:redstone_block" % (edge[0], edge[1], edge[2] - 2)]
    at[end + 200] = check("piston-itti", 2) + [
        "execute store result score #g t run fill %d %d %d %d %d %d minecraft:air replace minecraft:%s" % (
            lo[0] - 1, edge[1] - 1, lo[2] - 1, hi[0] + 1, edge[1] + 1, hi[2] + 1, names[edge]),
        "execute if score #g t matches 0 run " + say("pistonla-altin-kacmadi")]
    at[end + 205] = ["function railtune1:again"]
    top = next(p for p in sorted(blocks, key=lambda p: -p[1]) if names[p] == "note_block")
    at[end + 280] = check("dorduncu-kurulum", 1) + ["summon minecraft:tnt %d %d %d {fuse:1}" % (top[0], hi[1] + 1, top[2])]
    at[end + 300] = check("tnt-patladi", 2) + [say("BITTI")]
    fn["tick"] = ["scoreboard players add #t t 1"]
    fn["tick"] += ["execute if score #t t matches %d run function t:at%d" % (k, k) for k in at]
    fn["tick"].append("execute if score #t t matches %d..%d run function t:listen" % (start, end - 1))
    fn["load"] = ["scoreboard objectives add t dummy", "scoreboard players set #t t 0"]
    fn.update({"at%d" % k: v for k, v in at.items()})
    return fn, end + 320


def main():
    version, java, jars = game(sys.argv[1])
    song = events.read_song(sys.argv[2] if len(sys.argv) > 2 and sys.argv[2][0] != "-" else os.path.join(ROOT, "demos", "ode_to_joy.mid"))
    opts = pipeline.make_options(mix=False, plain_blocks=True, sustain=False, layer="off", max_poly=6, end=20.0, instruments={0: "bell"})
    way = "forward" if "--ileri" in sys.argv else "up"
    _, circuit, problems = pipeline.build(song, opts, "compact", direction=way)
    files = datapack.build(circuit, CORNER, attended=False, title="Ali'nin şarkısı")
    blocks, lo, hi, button = datapack.placed(circuit, CORNER)
    fn, ticks = driver(circuit, blocks, lo, hi, button, max(circuit.notes.values()))
    work = tempfile.mkdtemp(prefix="railtune_oyun_")
    try:
        packs = os.path.join(work, "packs")
        # A test that passes by itself; its setup time keeps the server running long enough.
        test = {"type": "minecraft:function", "environment": "minecraft:default", "function": "minecraft:always_pass",
                "structure": "minecraft:empty", "max_ticks": 1, "setup_ticks": ticks, "required": False}
        extra = {"pack.mcmeta": files["pack.mcmeta"], "data/t/test_instance/run.json": json.dumps(test),
                 "data/minecraft/tags/function/load.json": '{"values":["t:load"]}', "data/minecraft/tags/function/tick.json": '{"values":["t:tick"]}'}
        extra.update({"data/t/function/%s.mcfunction" % k: "\n".join(v) + "\n" for k, v in fn.items()})
        # The same pack as players get it, only to see that the game accepts every line.
        real = datapack.build(circuit, (3000, 80, 3000), ns="railtune2", lang="ru")
        for folder, body in (("a_muzik", files), ("c_gercek", real), ("b_deneme", extra)):
            for rel, text in body.items():
                path = os.path.join(packs, folder, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
        with open(os.path.join(work, "args.txt"), "w", encoding="utf-8") as f:
            f.write('-cp "%s"' % ";".join(jars).replace("\\", "/"))
        run = subprocess.run([java, "-Xmx1500M", "@args.txt", "net.minecraft.gametest.Main", "--packs", packs, "--tests", "t:run"],
                             cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=280)
        log = run.stdout + run.stderr
        with open(os.path.join(tempfile.gettempdir(), "railtune_oyun_testi_%s_%s.log" % (version, way)), "w", encoding="utf-8") as f:
            f.write(log)
        print("Minecraft", version, "| blok", len(blocks), "| nota", len(circuit.notes), way, [b - a + 1 for a, b in zip(*circuit.bounds())], "| simulasyon sorunu", len(problems))
        for line in re.findall(r"SONUC (.*)", log):
            print("  ", line)
        for line in log.splitlines():
            if re.search(r"ERROR|WARN\]|Exception|Failed to load|overloaded|Couldn't", line):
                print("  !", line[:260])
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
