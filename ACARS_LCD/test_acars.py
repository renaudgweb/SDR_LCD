#!/usr/bin/env python3
"""Vérifie lecture des messages, config et cas limites sans matériel. « python3 test_acars.py maquette » redessine aussi maquette.png."""
import sys
import time

from PIL import Image

import acars
from acars import parse
from messages import oled, tft

lines = ('{"label":"5V","ack":false,"tail":"PH-BXR","flight":"KL1681","msgno":"S53A"}',
         '{"label":"Q0","tail":"LN-DYY","flight":"DY083J"}',
         '{"label":"H1","tail":"F-GTAE","flight":"AF7728","text":"#DFB00000/V206,05,124,183,02,00,00000/V3XX,XX,XXX,XXX,XXXX/V4XX,XX,XXX,XXX,XXXX/V5XX,XX,XXX,XXX,XXXX/V6XX,XX,XXX,XXX,XXXX/V7044,078,00081,22222222222111/V8042,083,00061,22222222222111/"}',
         '{"label":"_d","ack":"5","tail":"LN-DYY"}',
         '{"label":"QQ","tail":"..F-GKXA","flight":"AF1234","depa":"LFPG","dsta":"LFLL","text":"LFPGLFLL\\r\\n1012"}',
         '{"label":"SQ","tail":"","text":"00XSZRH"}')
got = [parse(line) for line in lines]
assert [m["who"] for m in got] == ["KL1681", "DY083J", "AF7728", "LN-DYY", "AF1234", "Sol"]
assert got[1]["what"] == "LN-DYY, test de liaison" and got[0]["what"] == "PH-BXR, code 5V" and got[3]["what"] == "accusé de réception"
assert got[4]["text"] == "LFPG → LFLL LFPGLFLL 1012" and got[4]["what"] == "F-GKXA, mouvement de l'avion", got[4]
assert parse("exiting ...") is None and parse("[1]") is None and parse("{}") is None

conf = acars.HERE / "test-config.tmp"
default = [131.525, 131.725, 131.825, 131.850]
try:
    for text, want in (("frequences = 131.725, 131.550\ngain = 30\ncorrection = 2", ([131.725, 131.55], 30, 2)),
                       ("frequences = 118.0, 136.9\ngain = fort", (default, 40, 0)),  # plage trop large
                       ("frequences = zzz", (default, 40, 0)), ("", (default, 40, 0))):
        conf.write_text(f"[acars]\n{text}\n")
        assert acars.load(conf) == want, (text, acars.load(conf))
finally:
    conf.unlink()
assert acars.load(acars.HERE / "config.exemple.ini") == (default, 40, 0)
assert acars.commands(default, 40.0, 0) == [["acarsdec", "-o", "4", "-g", "40", "-p", "0", "-r", "0", "131.525", "131.725", "131.825", "131.850"]]

now = time.time()
full, empty, off = (acars.inbox(default) for _ in range(3))
full.state, empty.state, off.state = "on", "on", "off"
for i, m in enumerate(got):
    full.add(m, now - 600 + 60 * i)
sheet = Image.new("RGB", (3 * 340 + 20, 410), "#2A2F36")
for i, s in enumerate((full, empty, off)):
    sheet.paste(tft(s), (20 + i * 340, 20))
    sheet.paste(oled(s).convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(acars.HERE / "maquette.png")
print("test_acars : OK")
