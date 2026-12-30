#!/usr/bin/env python3
"""Vérifie l'écran d'état sans matériel. « python3 test_etat.py maquette » redessine aussi maquette.png."""
import sys

from PIL import Image

import etat
from etat import ui

now = etat.view()
assert now["host"] and len(now["pids"]) == len(etat.PROGRAMS) and etat.view().keys() == now.keys()
etat.tft(now)

# les zones couvrent tout l'écran sans se chevaucher, sinon une partie ne serait jamais rafraîchie
cover = Image.new("L", (320, 240))
for x0, y0, x1, y1 in etat.ZONES:
    assert cover.crop((x0, y0, x1, y1)).getbbox() is None
    cover.paste(1, (x0, y0, x1, y1))
assert cover.getextrema() == (1, 1)

ok = dict(host="raspberrypi", ip="192.168.1.42", date="30/12/2026", time="14:32", temp=48, pids=[["1234"], ["1250"]])
wide = dict(ok, host="un-raspberry-pi-au-nom-vraiment-tres-long-pour-cet-ecran", ip="192.168.188.188", temp=67,
            pids=[["4188888"], ["812", "4188888", "4188889"]])
down = dict(ok, ip=None, temp=83, pids=[["1234"], []])
none = dict(ok, ip=None, temp=None, pids=[[], []])
views = ok, wide, down, none

ink = lambda v, box: {c for _, c in etat.tft(v).crop(box).getcolors(99999)}
rgb = lambda c: tuple(bytes.fromhex(c[1:]))
gauge = (12, 224, 13, 229)
for v, color in zip(views, (ui.GREEN, ui.ORANGE, ui.RED, ui.LINE)):
    assert ink(v, gauge) == {rgb(color)}, v
    for box in ((0, 32, 8, 157), (312, 32, 320, 157), (102, 160, 111, 240), (312, 160, 320, 240)):  # rien ne déborde
        assert ink(v, box) == {rgb(ui.BG)}, (v, box)
assert rgb(ui.RED) in ink(down, (124, 212, 320, 240)) and rgb(ui.RED) not in ink(down, (124, 186, 320, 211))

sheet = Image.new("RGB", (4 * 340 + 20, 280), "#2A2F36")
for i, v in enumerate(views):
    sheet.paste(etat.tft(v), (20 + i * 340, 20))
if "maquette" in sys.argv:  # sinon l'aperçu suivi par git changerait à chaque test
    sheet.save(etat.HERE / "maquette.png")
print("test_etat : OK")
