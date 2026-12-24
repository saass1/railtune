"""Uygulamanin imzasi. Gorundugu her yer (arayuz, tabela, dosya bilgisi) burayi kullanir."""
import json

APP = "Railtune"
SIGN = "minecraft:oak_wall_sign", "minecraft:oak_sign"


def lines(title=""):
    """Four sign lines; a sign fits about 15 letters."""
    title = " ".join(str(title).split())
    return [APP, title if len(title) <= 15 else title[:14].rstrip() + "…", "", ""]


def sign_nbt(title=""):
    """Block entity as 1.19.4 stores it; newer versions convert it when the world opens."""
    texts = {"Text%d" % (i + 1): json.dumps({"text": t}, ensure_ascii=False) for i, t in enumerate(lines(title))}
    return dict({"id": "minecraft:sign", "Color": "black"}, **texts)


def _quoted(text):
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def sign_command(pos, title="", modern=True):
    """Text became plain in 1.21.5; before that every line is a piece of JSON."""
    said = [_quoted(t if modern else json.dumps({"text": t}, ensure_ascii=False)) for t in lines(title)]
    old = "" if modern else ",".join("Text%d:%s" % (i + 1, t) for i, t in enumerate(said)) + ","
    return "data merge block %d %d %d {%sfront_text:{messages:[%s]},is_waxed:1b}" % (*pos, old, ",".join(said))
