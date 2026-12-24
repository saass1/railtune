"""Survival dunyasina kurulan veri paketi.

Dunya dosyalarina dokunulmaz: paket oyunun icinde once alanin bosaltilmasini
bekler, sonra sistemi kurar ve korur. Sistemden bir blok eksilirse butun sistem
esya birakmadan silinir; boylece bedava bloklar toplanamaz.
"""
import json
import os
import re
import shutil

from . import imza
from .instruments import AIR

MIN_VERSION = 3337                 # 1.19.4: `execute if loaded`
MIN_FORMAT, MAX_FORMAT = 15, 9999  # one pack for all; newer games refuse a range that starts below 15
WAIT, READY, GONE, ERASE = 0, 1, 2, 3
VALUABLE = {"gold_block", "emerald_block", "iron_block", "glowstone", "bone_block", "hay_block", "packed_ice"}
DROPS = {"redstone_wire": "redstone", "clay": "clay_ball", "glowstone": "glowstone_dust", "stone": "cobblestone",
         "oak_wall_sign": "oak_sign"}
PER_FILE = 4000

TEXT = {
    "tr": ["Müzik sistemi için %s ile %s arasını boşalt.", "Boşaltılacak blok: ", "Alan boş. Kurulması için alandan çık.",
           "Müzik sistemi kuruldu. Çalmak için taş düğmeye bas: %s. Sistemden bir blok kırılırsa hepsi silinir.",
           "Müzik sisteminden bir blok eksildi, sistem silindi.", "[Yeniden kur]", "[Sistemi kaldır]", "Müzik sistemi kaldırıldı."],
    "en": ["Clear everything between %s and %s for the music machine.", "Blocks left to clear: ", "The space is clear. Step out so it can be built.",
           "The music machine is ready. Press the stone button to play: %s. Breaking any block of it removes all of it.",
           "A block of the music machine is missing, so the machine was removed.", "[Build it again]", "[Remove the machine]", "The music machine was removed."],
    "de": ["Räume alles zwischen %s und %s für die Musikmaschine frei.", "Noch zu entfernende Blöcke: ", "Der Platz ist frei. Geh heraus, damit gebaut werden kann.",
           "Die Musikmaschine ist fertig. Drücke den Steinknopf: %s. Wird ein Block abgebaut, verschwindet alles.",
           "Ein Block der Musikmaschine fehlt, daher wurde sie entfernt.", "[Neu bauen]", "[Maschine entfernen]", "Die Musikmaschine wurde entfernt."],
    "es": ["Despeja todo entre %s y %s para la máquina musical.", "Bloques por despejar: ", "El espacio está libre. Sal para que se construya.",
           "La máquina musical está lista. Pulsa el botón de piedra: %s. Si se rompe un bloque, desaparece entera.",
           "Falta un bloque de la máquina musical, así que se ha eliminado.", "[Construir de nuevo]", "[Quitar la máquina]", "Se ha quitado la máquina musical."],
    "fr": ["Dégage tout entre %s et %s pour la machine musicale.", "Blocs à dégager : ", "L'espace est libre. Sors pour lancer la construction.",
           "La machine musicale est prête. Appuie sur le bouton en pierre : %s. Si un bloc est cassé, tout disparaît.",
           "Il manque un bloc à la machine musicale, elle a donc été supprimée.", "[Reconstruire]", "[Retirer la machine]", "La machine musicale a été retirée."],
    "pt": ["Limpe tudo entre %s e %s para a máquina musical.", "Blocos a remover: ", "O espaço está livre. Saia para que ela seja construída.",
           "A máquina musical está pronta. Aperte o botão de pedra: %s. Se um bloco for quebrado, tudo desaparece.",
           "Falta um bloco da máquina musical, então ela foi removida.", "[Construir de novo]", "[Remover a máquina]", "A máquina musical foi removida."],
    "ru": ["Освободи всё между %s и %s для музыкальной машины.", "Осталось убрать блоков: ", "Место свободно. Выйди, чтобы началась постройка.",
           "Музыкальная машина готова. Нажми каменную кнопку: %s. Если сломать хоть один блок, исчезнет вся машина.",
           "В музыкальной машине не хватает блока, поэтому она удалена.", "[Построить снова]", "[Убрать машину]", "Музыкальная машина убрана."],
}


def placed(circuit, corner):
    """World coordinates: ({pos: state}, (low corner), (high corner), button)."""
    (x0, y0, z0), (x1, y1, z1) = circuit.bounds()
    dx, dy, dz = corner[0] - x0, corner[1] - y0, corner[2] - z0
    blocks = {(x + dx, y + dy, z + dz): s for (x, y, z), s in circuit.blocks.items() if s != AIR}
    bx, by, bz = circuit.button
    return blocks, tuple(corner), (x1 + dx, y1 + dy, z1 + dz), (bx + dx, by + dy, bz + dz)


def _state(s):
    name, props = s
    return name + ("[%s]" % ",".join("%s=%s" % p for p in props) if props else "")


def _short(state):
    return state[0].split(":")[1]


def _xyz(p):
    return "%d %d %d" % p


def build(circuit, corner, ns="railtune1", lang="tr", attended=True, title=""):
    """{relative path: text} of the whole pack. attended=False works without players (tests)."""
    text = TEXT.get(lang, TEXT["en"])
    blocks, lo, hi, button = placed(circuit, corner)
    fn = {}
    ob = ns + "_s"                 # state; the objective named ns is the /trigger
    near = lambda r: "@a[x=%d,y=%d,z=%d,dx=%d,dy=%d,dz=%d]" % (
        lo[0] - r, lo[1] - r, lo[2] - r, hi[0] - lo[0] + 2 * r, hi[1] - lo[1] + 2 * r, hi[2] - lo[2] + 2 * r)

    def tell(*parts, to=None):
        return "tellraw %s %s" % (to or near(48), json.dumps(list(parts), ensure_ascii=False))

    def click(label, value, color):
        run = "/trigger %s set %d" % (ns, value)
        # The first key is read up to 1.21.4, the second from 1.21.5 on; each ignores the other.
        return {"text": " " + label, "color": color, "underlined": True,
                "clickEvent": {"action": "run_command", "value": run}, "click_event": {"action": "run_command", "command": run}}

    def scan(name, cells):
        fn[name] = ["execute unless block %s minecraft:%s run scoreboard players set #bad %s 1"
                    % (_xyz(p), _short(blocks[p]), ob) for p in cells]

    # Bottom up; the sign hangs on another block, so it comes last and leaves first.
    order = sorted(blocks, key=lambda p: (blocks[p][0] in imza.SIGN, p[1], p[0], p[2]))
    kinds = sorted({_short(s) for s in blocks.values()})
    chunks = sorted({(x >> 4, z >> 4) for x in (*range(lo[0], hi[0], 16), hi[0]) for z in (*range(lo[2], hi[2], 16), hi[2])})
    # No `return` anywhere: versions before 1.20 do not have it.
    loaded = "execute %s run function %s:" % (" ".join("if loaded %d %d %d" % (cx * 16, lo[1], cz * 16) for cx, cz in chunks), ns)

    # ---- life cycle ----
    fn["load"] = ["scoreboard objectives add %s dummy" % ob, "scoreboard objectives add %s trigger" % ns]
    fn["load"] += ["scoreboard objectives add %s_m%d minecraft.mined:minecraft.%s" % (ns, i, k) for i, k in enumerate(kinds)]
    fn["load"] += ["execute unless score #state %s matches 0.. run function %s:again" % (ob, ns)]
    fn["tick"] = ["scoreboard players enable @a %s" % ns,
                  "execute as @a[scores={%s=1..}] run function %s:menu" % (ns, ns),
                  "execute if score #state %s matches %d run function %s:wait" % (ob, WAIT, ns),
                  "execute if score #state %s matches %d run function %s:guard" % (ob, READY, ns),
                  "execute if score #state %s matches %d run function %s:erase" % (ob, ERASE, ns)]

    # ---- waiting for the player to dig ----
    height = hi[1] - lo[1] + 1
    fn["wait"] = [("execute if entity %s run " % near(32) if attended else "") + loaded + "waiting"]
    fn["waiting"] = []
    for k in range(height):
        fn["waiting"].append("execute if score #layer %s matches %d run function %s:count/%d" % (ob, k, ns, k))
        fn["count/%d" % k] = [
            "execute positioned %d %d %d unless block ~ ~ ~ #%s:empty run function %s:found" % (x, lo[1] + k, z, ns, ns)
            for x in range(lo[0], hi[0] + 1) for z in range(lo[2], hi[2] + 1)]
    fn["waiting"] += ["scoreboard players add #layer %s 1" % ob,
                   "execute if score #layer %s matches %d.. run function %s:counted" % (ob, height, ns)]
    fn["found"] = ["scoreboard players add #n %s 1" % ob,
                   "execute if score #left %s matches 1..60 run particle minecraft:happy_villager ~0.5 ~1.1 ~0.5 0.2 0.2 0.2 0 3 force" % ob]
    fn["counted"] = ["scoreboard players set #layer %s 0" % ob, "scoreboard players operation #left %s = #n %s" % (ob, ob),
                     "scoreboard players set #n %s 0" % ob,
                     "execute unless score #told %s matches 1 run %s" % (ob, tell({"text": text[0] % (_xyz(lo), _xyz(hi)), "color": "gold"})),
                     "scoreboard players set #told %s 1" % ob, "function %s:outline" % ns,
                     "execute if score #left %s matches 1.. run title %s actionbar %s" % (ob, near(32), json.dumps(
                         [{"text": text[1]}, {"score": {"name": "#left", "objective": ob}}], ensure_ascii=False)),
                     "execute if score #left %s matches 0 if entity %s run title %s actionbar %s" % (
                         ob, near(0), near(32), json.dumps({"text": text[2]}, ensure_ascii=False)),
                     "execute if score #left %s matches 0 unless entity %s run function %s:install" % (ob, near(0), ns)]
    fn["outline"] = []
    x0, y0, z0, x1, y1, z1 = lo[0], lo[1], lo[2], hi[0] + 1, hi[1] + 1, hi[2] + 1
    edge = {(x, y, z) for x in range(x0, x1 + 1) for y in (y0, y1) for z in (z0, z1)}
    edge |= {(x, y, z) for x in (x0, x1) for y in range(y0, y1 + 1) for z in (z0, z1)}
    edge |= {(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in range(z0, z1 + 1)}
    for p in sorted(edge):
        fn["outline"].append("particle minecraft:end_rod %s 0 0 0 0 1 force" % _xyz(p))

    # ---- building ----
    files = [order[i:i + PER_FILE] for i in range(0, len(order), PER_FILE)]
    fn["install"] = []
    for k, cells in enumerate(files):
        fn["put/%d" % k] = ["setblock %s %s" % (_xyz(p), _state(blocks[p])) for p in cells]
        fn["install"].append("function %s:put/%d" % (ns, k))
    sign = tuple(circuit.sign[i] + lo[i] - circuit.bounds()[0][i] for i in range(3))
    fn["sign"] = [imza.sign_command(sign, title, modern=False)]
    fn["install"].append("function %s:sign" % ns)
    fn["install"] += ["scoreboard players reset @a %s_m%d" % (ns, i) for i in range(len(kinds))]
    fn["install"] += ["scoreboard players set #bad %s 0" % ob, "scoreboard players set #part %s 0" % ob,
                      "scoreboard players set #state %s %d" % (ob, READY),
                      "playsound minecraft:block.note_block.bell block %s %s 3 1" % (near(48), _xyz(button)),
                      tell({"text": text[3] % _xyz(button), "color": "green"})]

    # ---- protecting ----
    precious = [p for p in order if _short(blocks[p]) in VALUABLE]
    plain = [p for p in order if _short(blocks[p]) not in VALUABLE]
    size = max(1200, -(-len(plain) // 8))
    parts = [plain[i:i + size] for i in range(0, len(plain), size)]
    scan("scan/precious", precious)
    for k, cells in enumerate(parts):
        scan("scan/%d" % k, cells)
    fn["guard"] = [loaded + "guarding"]
    fn["guarding"] = ["execute if entity @a[scores={%s_m%d=1..}] run scoreboard players set #mined %s 1" % (ns, i, ob)
                    for i in range(len(kinds))]
    fn["guarding"] += ["function %s:scan/precious" % ns] if precious else []
    fn["guarding"] += ["execute if score #part %s matches %d run function %s:scan/%d" % (ob, k, ns, k) for k in range(len(parts))]
    fn["guarding"] += ["scoreboard players add #part %s 1" % ob,
                    "execute if score #part %s matches %d.. run scoreboard players set #part %s 0" % (ob, len(parts), ob),
                    "execute if score #mined %s matches 1 run function %s:mined" % (ob, ns),
                    "execute if score #bad %s matches 1 run function %s:broken" % (ob, ns)]
    fn["mined"] = ["scoreboard players set #mined %s 0" % ob]
    fn["mined"] += ["scoreboard players reset @a %s_m%d" % (ns, i) for i in range(len(kinds))]
    fn["mined"] += ["function %s:scan/%d" % (ns, k) for k in range(len(parts))]
    again = click(text[5], 2, "aqua")
    fn["broken"] = [tell({"text": text[4], "color": "red"}, again),
                    "playsound minecraft:block.beacon.deactivate block %s %s 3 1" % (near(48), _xyz(button)),
                    "scoreboard players set #state %s %d" % (ob, ERASE), "function %s:erase" % ns]

    # ---- removing: top down, so nothing pops off or falls ----
    fn["erase"] = [loaded + "erasing"]
    fn["erasing"] = ["function %s:drops" % ns]
    for k, cells in enumerate(reversed(files)):
        fn["cut/%d" % k] = ["execute if block %s minecraft:%s run setblock %s minecraft:air" % (_xyz(p), _short(blocks[p]), _xyz(p))
                            for p in reversed(cells)]
        fn["erasing"].append("function %s:cut/%d" % (ns, k))
    # A block being pushed away by a piston at this very moment.
    for y in range(lo[1] - 2, hi[1] + 3, 10):
        fn["erasing"].append("fill %d %d %d %d %d %d minecraft:air replace minecraft:moving_piston" % (
            lo[0] - 2, y, lo[2] - 2, hi[0] + 2, min(y + 9, hi[1] + 2), hi[2] + 2))
    fn["erasing"] += ["function %s:drops" % ns, "scoreboard players set #state %s %d" % (ob, GONE)]
    fn["drops"] = ["execute as %s run function %s:drop" % (near(4).replace("@a[", "@e[type=minecraft:item,"), ns)]
    fn["drop"] = ["execute store result score #age %s run data get entity @s Age" % ob]
    items = sorted({"minecraft:" + DROPS.get(k, k) for k in kinds})
    fn["drop"] += ['execute if score #age %s matches ..12 if data entity @s {Item:{id:"%s"}} run kill @s' % (ob, i) for i in items]

    # ---- /trigger ----
    fn["menu"] = ["scoreboard players operation #ask %s = @s %s" % (ob, ns), "scoreboard players set @s %s 0" % ns,
                  "execute if entity @s[x=%d,y=%d,z=%d,dx=%d,dy=%d,dz=%d] run function %s:answer" % (
                      lo[0] - 64, lo[1] - 64, lo[2] - 64, hi[0] - lo[0] + 128, hi[1] - lo[1] + 128, hi[2] - lo[2] + 128, ns)]
    ask = "execute if score #ask %s matches %%s if score #state %s matches %%d run " % (ob, ob)
    fn["answer"] = [ask % ("1", WAIT) + tell({"text": text[0] % (_xyz(lo), _xyz(hi)), "color": "gold"}, to="@s"),
                    ask % ("1", READY) + tell({"text": text[3] % _xyz(button), "color": "green"}, click(text[6], 3, "red"), to="@s"),
                    ask % ("1", GONE) + tell({"text": text[7], "color": "yellow"}, again, to="@s"),
                    ask % ("2", GONE) + "function %s:again" % ns,
                    ask % ("3", READY) + "function %s:remove" % ns]
    fn["again"] = ["scoreboard players set #%s %s 0" % (v, ob) for v in ("layer", "n", "left", "told")]
    fn["again"].append("scoreboard players set #state %s %d" % (ob, WAIT))
    fn["remove"] = [tell({"text": text[7], "color": "yellow"}, again), "scoreboard players set #state %s %d" % (ob, ERASE),
                    "function %s:erase" % ns]

    about = {"description": "%s (%s)" % (imza.APP, ns), "pack_format": MIN_FORMAT,
             "supported_formats": {"min_inclusive": MIN_FORMAT, "max_inclusive": MAX_FORMAT},
             "min_format": MIN_FORMAT, "max_format": MAX_FORMAT}
    # Signs hold plain text from 1.21.5 (format 71) on.
    newer = {"directory": "yeni", "formats": {"min_inclusive": 71, "max_inclusive": MAX_FORMAT}, "min_format": 71, "max_format": MAX_FORMAT}
    out = {"pack.mcmeta": json.dumps({"pack": about, "overlays": {"entries": [newer]}}, ensure_ascii=False, indent=1),
           "yeni/data/%s/function/sign.mcfunction" % ns: imza.sign_command(sign, title) + "\n",
           "railtune.json": json.dumps({"ns": ns, "lo": lo, "hi": hi, "button": button})}
    # 1.21 renamed these folders. Both are written, so the pack also survives a world upgrade.
    for functions, blocktags in (("functions", "blocks"), ("function", "block")):
        out["data/minecraft/tags/%s/load.json" % functions] = json.dumps({"values": [ns + ":load"]})
        out["data/minecraft/tags/%s/tick.json" % functions] = json.dumps({"values": [ns + ":tick"]})
        out["data/%s/tags/%s/empty.json" % (ns, blocktags)] = json.dumps({"values": ["minecraft:air", "minecraft:cave_air", "minecraft:void_air"]})
        for name, lines in fn.items():
            out["data/%s/%s/%s.mcfunction" % (ns, functions, name)] = "\n".join(lines) + "\n"
    return out


def installed(world):
    """[{ns, lo, hi, button}] of the music packs already in a world."""
    root, found = os.path.join(world, "datapacks"), []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        try:
            with open(os.path.join(root, name, "railtune.json"), encoding="utf-8") as f:
                found.append(json.load(f))
        except (OSError, ValueError):
            continue
    return found


def write(world, files):
    """Add the pack to <world>/datapacks as a new folder; never replaces anything."""
    ns = json.loads(files["railtune.json"])["ns"]
    if not re.fullmatch(r"railtune\d+", ns):
        raise ValueError(ns)
    target = os.path.join(world, "datapacks", ns)
    if os.path.exists(target):
        raise FileExistsError(target)
    part = target + ".yaziliyor"
    shutil.rmtree(part, ignore_errors=True)
    try:
        for rel, body in files.items():
            path = os.path.join(part, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(body)
        os.rename(part, target)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    return target


def next_name(world):
    root = os.path.join(world, "datapacks")
    used = set(os.listdir(root)) if os.path.isdir(root) else set()
    k = 1
    while "railtune%d" % k in used or "railtune%d.yaziliyor" % k in used:
        k += 1
    return "railtune%d" % k
