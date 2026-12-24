"""Paketteki her komutu, secilen Minecraft surumunun kendi komut agaci ve blok listesiyle denetler.

Oyunun veri uretecini gecici klasorde calistirir. Test sunucusu olmayan eski
surumler (1.19.4 - 1.21.4) icindir.   python tests/komut_denetimi.py 1.19.4
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oyun_testi import CORNER, ROOT, game
from railtune import datapack, events, pipeline

WORDS = {"minecraft:block_pos": 3, "minecraft:vec3": 3, "minecraft:column_pos": 2, "minecraft:vec2": 2}
REST = {"minecraft:component", "minecraft:message", "minecraft:nbt_compound_tag"}


def split(line):
    """Words, keeping [..], {..} and quoted text together."""
    out, depth, quote, word = [], 0, False, ""
    for i, ch in enumerate(line):
        if ch == '"' and line[i - 1] != "\\":
            quote = not quote
        if not quote:
            depth += ch in "[{"
            depth -= ch in "]}"
        if ch == " " and not depth and not quote:
            out.append(word)
            word = ""
        else:
            word += ch
    return out + [word]


def accepts(root, node, words):
    if not words:
        return bool(node.get("executable"))
    if "redirect" in node:
        node = root["children"][node["redirect"][0]]
    elif not node.get("children") and not node.get("executable"):
        node = root                                     # `execute ... run`
    children = node.get("children", {})
    if words[0] in children and children[words[0]]["type"] == "literal":
        if accepts(root, children[words[0]], words[1:]):
            return True
    for child in children.values():
        if child["type"] == "argument":
            n = len(words) if child["parser"] in REST else WORDS.get(child["parser"], 1)
            if len(words) >= n and accepts(root, child, words[n:]):
                return True
    return False


def main():
    version, java, jars = game(sys.argv[1])
    work = tempfile.mkdtemp(prefix="railtune_komut_")
    try:
        with open(os.path.join(work, "args.txt"), "w", encoding="utf-8") as f:
            f.write('-cp "%s"' % ";".join(jars).replace("\\", "/"))
        run = subprocess.run([java, "-Xmx1500M", "@args.txt", "net.minecraft.data.Main", "--reports", "--output", "out"],
                             cwd=work, capture_output=True, text=True, errors="replace", timeout=110)
        reports = os.path.join(work, "out", "reports")
        if not os.path.isdir(reports):
            raise SystemExit(version + ": rapor uretilemedi " + (run.stdout + run.stderr)[-400:])
        with open(os.path.join(reports, "commands.json"), encoding="utf-8") as f:
            tree = json.load(f)
        with open(os.path.join(reports, "blocks.json"), encoding="utf-8") as f:
            blocks = json.load(f)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    song = events.read_song(os.path.join(ROOT, "demos", "ode_to_joy.mid"))
    bad, seen = [], set()
    for inst in ("harp", "bell", "bit", "chime", "xylophone", "iron_xylophone", "cow_bell", "didgeridoo", "banjo", "pling", "flute"):
        _, circuit, _ = pipeline.build(song, pipeline.make_options(mix=False, plain_blocks=True, sustain=False, layer="off", end=8.0,
                                                                   instruments={0: inst}), "compact")
        for name, body in datapack.build(circuit, CORNER).items():
            for line in filter(None, body.splitlines()) if name.endswith(".mcfunction") else ():
                shape = re.sub(r"-?\d+", "0", line)
                if shape not in seen:
                    seen.add(shape)
                    if not accepts(tree, tree, split(line)):
                        bad.append(line)
        for name, props in set(circuit.blocks.values()):
            known = blocks.get(name)
            if known is None or any(v not in known.get("properties", {}).get(k, ()) for k, v in props):
                bad.append("%s %s" % (name, props))
    assert not accepts(tree, tree, split("execute if hicbiri 1 2 3 run say x")) and not accepts(tree, tree, ["setblock", "1", "2"])
    print(version, "| farkli komut", len(seen), "| kabul edilmeyen", len(bad))
    for line in sorted(set(bad))[:8]:
        print("   ", line[:220])


if __name__ == "__main__":
    main()
