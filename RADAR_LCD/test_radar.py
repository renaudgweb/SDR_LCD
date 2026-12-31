#!/usr/bin/env python3
"""Vérifie calculs et cas limites sans matériel. « python3 test_radar.py maquette » redessine aussi maquette.png."""
import json
import math
import shutil
import sys
from types import SimpleNamespace

from PIL import Image, ImageColor

import radar  # en premier : donne accès à ../GPS_LCD
import fond
from radar import Radar, offset, parse


def raw(hex_, flight="", lat=0, lon=0, alt=33000, track=54, speed=465, climb=None):
    return dict(hex=hex_, flight=flight, lat=lat, lon=lon, altitude=alt, track=track, speed=speed, squawk=None, vert_rate=climb)


# Lyon -> Marseille : 277 km au sud
x, y = offset((45.76, 4.84), (43.30, 5.37))
assert abs(math.hypot(x, y) - 277) < 4 and y < 0 < x, (x, y)

home = (43.7, 5.0)
sky = [raw("4ca8d6", "RYR3614 ", 43.906, 4.970, 36000), raw("3c7983", "CFG7FH  ", alt=38000),
       raw("4864ec", "", 43.78, 5.6, 21000, 354, climb=1500), raw("4b1620", "EDW23BD ", 43.3, 4.4, 5000, 200, 210, -900),
       raw("406752", "EZY31YX ", 44.2, 4.3, 35000, 0, 0)]
r = Radar(home)
r.state = "on"
for step in range(30):  # RYR3614 avance de 1,1 km par pas ; EZY31YX, la dernière, ne donne plus rien
    sky[0]["lat"] = 43.906 + step * 0.01
    for p in sky[:-1]:
        p["speed"] ^= 1
    r.update(parse(sky), step)
    assert [p["name"] for p in r.planes if p["old"]] == ["EZY31YX"] * (step > radar.OLD), step
assert [p["dist"] for p in r.planes] == sorted(p["dist"] for p in r.planes)
assert r.planes[-1]["name"] == "CFG7FH" and r.planes[-1]["pos"] is None       # sans position : en dernier
assert r.range == 100 and len(r.trails["4ca8d6"]) == 30, (r.range, len(r.trails["4ca8d6"]))
assert next(p for p in r.planes if p["name"] == "4864EC")["alt"] == 6401
shots = [(radar.tft(r), radar.oled(r))]

guess = Radar()                                                               # position inconnue : centre estimé
guess.state = "on"
guess.update(parse([raw("a", "AFR12AB", 43.9, 4.9), raw("b", "SWR262C", 43.7, 5.1)]), 0)
assert guess.home == (43.8, 5.0) and not guess.exact and guess.range == 25, (guess.home, guess.range)
shots.append((radar.tft(guess), radar.oled(guess)))
guess.update([], 1)
assert not guess.trails and guess.home == (43.8, 5.0)                         # avions partis, centre conservé
far = Radar(home)
far.state = "on"
far.update(parse([raw("c", "LOIN", 51.0, 5.0)]), 0)                           # au-delà de 400 km : hors carte
assert far.range == 400
radar.tft(far)
blank, off = Radar(), Radar()
blank.state = "wait"
blank.update(parse([raw("d", "TVF1")]), 0)                                    # aucun centre possible
for s in (blank, off):
    shots.append((radar.tft(s), radar.oled(s)))

for text, want in (("43.8 5.0\n", (43.8, 5.0)), ("43.8, 5.0", (43.8, 5.0)), ("-21.1,55.5", (-21.1, 55.5)), ("", None),
                   ("abc", None), ("120 4", None), ("nan, 4", None), ("43,8, 5,0", None)):
    assert radar.parse_position(text) == want, text

# centre : clé GPS branchée, puis config.ini, puis dernière position du GPS, puis estimation (None)
key, fixed, saved = (43.3, 5.4, 12.0), (43.7, 5.0), (48.9, 2.3)
for state, pos, conf_pos, last, want in (
        ("fix", key, fixed, saved, key[:2]), ("lost", key, fixed, saved, key[:2]),   # branchée : prioritaire
        ("lost", None, fixed, saved, fixed), ("off", None, fixed, saved, fixed),     # pas encore de position, ou absente
        ("off", key, fixed, saved, fixed),                                           # débranchée en marche
        ("off", key, None, saved, key[:2]), ("off", None, None, saved, saved), ("off", None, None, None, None)):
    got = radar.centre(SimpleNamespace(state=state, pos=pos), conf_pos, last)
    assert got == want, (state, pos, conf_pos, last, got)

# fond de carte, sans réseau : chaque tuile est unie, sa couleur dit laquelle c'est
assert [int(c * 2 ** 8) for c in fond.mercator((45.76, 4.84))] == [131, 91]     # Lyon, tuile 8/131/91
conf = radar.HERE / "test-config.tmp"
MAP = "[radar]\nfond = {}\nluminosite = 1\n[x]\nurl = http://x/{{z}}\nzoom_max = 9\n[k]\nurl = http://x/{{cle}}\ncle =\n"
try:
    conf.write_text(MAP.format("x"))
    f = fond.Fond(240, 112, conf)
    f.tile = lambda z, x, y: Image.new("RGB", (256, 256), (z, x % 256, y % 256))
    for reach in radar.RANGES:
        im = f.build((45.76, 4.84), reach)
        z, x, y = im.getpixel((120, 120))
        assert im.size == (240, 240) and [x, y] == [int(c * 2 ** z) % 256 for c in fond.mercator((45.76, 4.84))], (reach, z, x, y)
    f.tile = lambda *_: (_ for _ in ()).throw(OSError("hors ligne"))
    f.load((45.76, 4.84), 50)
    back = f.get((45.76, 4.84), 50)                                             # échec : fond noir, pas de nouvel essai immédiat
    assert not back.mapped and not back.complete and f.thread is None
    for name in ("aucun", "inconnu", "k", "radar"):                             # k : clé manquante
        conf.write_text(MAP.format(name))
        assert fond.Fond(240, 112, conf).get(home, 50) is None, name

    # espaces aériens, sans réseau : une CTR carrée autour du centre, une TMA à l'écart, une zone R à ignorer
    def zone(kind, lon, lat, r):
        ring = [[lon - r, lat - r], [lon + r, lat - r], [lon + r, lat + r], [lon - r, lat + r], [lon - r, lat - r]]
        return {"properties": {"type": kind}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    fond.CACHE = radar.HERE / "test-cache.tmp"
    data = json.dumps({"features": [zone("CTR", 5.0, 43.7, .1), zone("TMA", 5.4, 43.7, .1), zone("R", 4.6, 43.7, .1)]})
    fond.download = lambda url: data.encode()
    AREAS = "[radar]\nfond = aucun\n[espaces]\nafficher = {}\ntypes = ctr, TMA\nurl = http://x\n"
    conf.write_text(AREAS.format("non"))
    assert fond.Fond(240, 112, conf).get(home, 50) is None
    conf.write_text(AREAS.format("Oui"))
    f = fond.Fond(240, 112, conf)
    f.load(home, 50)
    back = f.get(home, 50)
    assert back.complete and not back.mapped and sorted(a[0] for a in f.areas) == ["CTR", "TMA"]
    base = ImageColor.getrgb(radar.ui.BG)
    edge = 120 + round(offset(home, (43.7, 5.1))[0] * 112 / 50)                 # bord est de la CTR, en pixels
    dark = lambda x, y: back.image.getpixel((x, y)) == base
    assert not dark(120, 120) and not dark(edge, 120) and dark(edge + 4, 120) and dark(120 - 71, 120), edge
    def broken(url): raise OSError("hors ligne")
    fond.download = broken
    f = fond.Fond(240, 112, conf)
    f.load(home, 50)
    assert f.get(home, 50).complete                                             # hors ligne : le cache suffit
    shutil.rmtree(fond.CACHE)
    f = fond.Fond(240, 112, conf)
    f.load(home, 50)
    assert not f.get(home, 50).complete                                         # ni réseau ni cache : le radar continue
    fond.download = lambda url: b'{"features": [{}]}'
    f.load(home, 50)
    assert not f.get(home, 50).complete                                         # fichier inattendu : idem
finally:
    conf.unlink()
    shutil.rmtree(radar.HERE / "test-cache.tmp", ignore_errors=True)

sheet = Image.new("RGB", (4 * 340 + 20, 410), "#2A2F36")
for i, (big, small) in enumerate(shots):
    sheet.paste(big, (20 + i * 340, 20))
    sheet.paste(small.convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(radar.HERE / "maquette.png")
print("test_radar : OK")
