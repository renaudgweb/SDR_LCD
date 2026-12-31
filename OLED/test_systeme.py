#!/usr/bin/env python3
"""Vérifie l'écran système sans matériel. « python3 test_systeme.py maquette » redessine aussi maquette.png."""
import math
import sys

from PIL import Image, ImageChops

import systeme
from systeme import oled, uptime

for seconds, text in ((0, "0 min"), (3599, "59 min"), (3600, "1 h 00"), (15127, "4 h 12"), (86399, "23 h 59"), (86400, "1 j 0 h"),
                      (1062720, "12 j 7 h")):
    assert uptime(seconds) == text, (seconds, uptime(seconds))

now = systeme.view([0.5])
assert 0 < now["ram"] < now["total"]
oled(now)

calm = [.35 + .18 * math.sin(i / 9) + (1.1 * math.exp((60 - i) / 22) if i >= 60 else 0) for i in range(128)]
ok = dict(loads=calm, up="4 h 12", temp=48, ram=352, total=906)
busy = dict(loads=[.3 + 3.9 / (1 + math.exp((80 - i) / 10)) for i in range(128)], up="12 j 7 h", temp=71, ram=742, total=906)
wide = dict(loads=[0] * 100 + [23.45] * 28, up="288 j 20 h", temp=100, ram=15888, total=15888)
start = dict(loads=[0], up="0 min", temp=None, ram=0, total=906)
views = ok, busy, wide, start

empty = lambda v, box: oled(v).crop(box).getbbox() is None
column = lambda v, x: oled(v).crop((x, 15, x + 1, 48)).getbbox()  # hauteur de la courbe à cet endroit
for v in views:
    assert oled(v).size == (128, 64)
    assert empty(v, (0, 15, 128, 17)) and empty(v, (0, 48, 128, 53)), v  # chiffres, courbe et RAM ne se touchent pas
    # au moins 3 pixels vides séparent la charge, la durée et la température
    bare = oled(dict(v, up=""))
    x0, _, x1, _ = ImageChops.logical_xor(oled(v), bare).getbbox()
    assert bare.crop((x0 - 3, 0, x1 + 3, 15)).getbbox() is None, v
assert column(wide, 127)[1] == 2 and column(wide, 50)[1] == 32  # le maximum touche le haut, zéro reste en bas
assert column(dict(ok, loads=[.5]), 127) and not column(dict(ok, loads=[.5]), 126)  # au démarrage, la courbe part de la droite
bar = lambda v, x: oled(v).getpixel((x, 57))
assert bar(ok, 30) and not bar(ok, 60) and bar(busy, 60)

if "maquette" in sys.argv:  # sinon l'aperçu suivi par git changerait à chaque test
    sheet = Image.new("RGB", (4 * 276 + 20, 168), "#2A2F36")
    for i, v in enumerate(views):
        sheet.paste(oled(v).convert("RGB").resize((256, 128), 0), (20 + i * 276, 20))
    sheet.save(systeme.HERE / "maquette.png")
print("test_systeme : OK")
