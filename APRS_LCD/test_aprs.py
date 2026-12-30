#!/usr/bin/env python3
"""Vérifie lecture des messages, config et cas limites sans matériel. « python3 test_aprs.py maquette » redessine aussi maquette.png."""
import random
import sys
import time

from PIL import Image

import aprs
from aprs import near, parse
from messages import oled, tft


def close(got, want):
    return all(abs(g - w) < 1e-3 for g, w in zip(got, want))


# positions : exemples de la norme APRS 1.0.1
assert close(aprs.locate("4903.50N/07201.75W-Test")[0], (49.0583, -72.0292))
assert close(aprs.locate("/5L!!<*e7>7P[")[0], (49.5, -72.75)) and aprs.locate("/5L!!<*e7>7P[")[1] == ">"
pos, symbol, text = aprs.mic_e("S32U6T", '`(_fn"Oj/')
assert close(pos, (33 + 25.64 / 60, -(12 + 7.74 / 60))) and symbol == "j" and text == "37 km/h ", (pos, symbol, text)
assert aprs.locate("ceci n'est pas une position") is None and aprs.mic_e("APRS", "`abc") is None
assert near((45.76, 4.84)) == "Lyon" and near((45.84, 4.95)) == "Lyon, 12 km NE" and near((0, 0)) == "0.00, 0.00" and near((95, 0)) == ""

for line, who, what, text in (
        ("APRS: F4ABC-9>APU25N,WIDE1-1*:=4550.40N/00457.00E>088/036/A=001234En route", "F4ABC-9", "voiture, Lyon, 12 km NE", "67 km/h En route alt. 376 m"),
        ("F1ZZZ>APRS:@092345z4445.60N/00453.40E_220/004g005t045r000p000P000h80b10132wRSW", "F1ZZZ", "météo, Valence, 19 km S", "7 °C, vent 7 km/h, humidité 80 %, 1013 hPa"),
        ("F1ZZZ>APRS:_10090556c220s004g005t077r000p000P000h00b09900", "F1ZZZ", "météo", "25 °C, vent 6 km/h, humidité 100 %, 990 hPa"),
        ("F4ABC>APRS::F5XYZ    :Bonjour à tous{003", "F4ABC", "message pour F5XYZ", "Bonjour à tous"),
        ("F4ABC>APRS::F5XYZ    :ack003", "F4ABC", "message pour F5XYZ", "bien reçu"),
        ("F4ABC>APRS::F4ABC    :PARM.Batterie,Temp", "F4ABC", "télémesure", "PARM.Batterie,Temp"),
        ("F4ABC>APRS:>QRV 145.500", "F4ABC", "statut", "QRV 145.500"),
        ("F4ABC>APRS:;F5ZAA    *092345z4545.60N/00450.40Er145.600MHz", "F4ABC", "F5ZAA, répéteur, Lyon", "145.600MHz"),
        ("F4ABC>APRS:)Relais!4545.60N/00450.40E#", "F4ABC", "Relais, relais, Lyon", ""),
        ("F1REL>APRS:}F4ABC-7>APRS,TCPIP,F1REL*:>statut relayé", "F4ABC-7", "statut", "statut relayé"),
        ("AE4WA>HB9JNX:test", "AE4WA", "autre", "test")):
    m = parse(line)
    assert (m["who"], m["what"], m["text"]) == (who, what, text), (line, m)
for line in ("", "APRS: ", "bruit", "F4ABC>APRS:", "}}}"):
    assert parse(line) is None, line
rng = random.Random(1)
for _ in range(20000):  # des paquets quelconques ne doivent jamais arrêter le programme
    info = "".join(chr(rng.randrange(28, 128)) for _ in range(rng.randrange(1, 40)))
    parse("F4ABC>" + rng.choice(("APRS", "S32U6T", "T5PPYZ")) + ":" + rng.choice("!=/@`';):>_T}") + info)

conf = aprs.HERE / "test-config.tmp"
try:
    for text, want in (("frequence = 145,825\ngain = 30\ncorrection = 2", (145.825, 30, 2)),
                       ("frequence = zzz\ngain = 99", (144.8, 40, 0)), ("", (144.8, 40, 0))):
        conf.write_text(f"[aprs]\n{text}\n")
        assert aprs.load(conf) == want, (text, aprs.load(conf))
finally:
    conf.unlink()
assert aprs.load(aprs.HERE / "config.exemple.ini") == (144.8, 40, 0)
assert aprs.commands(144.8, 40.0, 0)[0] == ["rtl_fm", "-f", "144800000", "-s", "22050", "-g", "40", "-p", "0"]

now = time.time()
full, empty, off = (aprs.inbox(144.8) for _ in range(3))
full.state, empty.state, off.state = "on", "on", "off"
for i, line in enumerate(("F1ZZZ>APRS:@092345z4445.60N/00453.40E_220/004g005t045h80b10132", "F4ABC>APRS::F5XYZ    :Bonjour, rendez-vous sur 145.500 à 21 h ?{003",
                          "F4ABC-9>APU25N:=4550.40N/00457.00E>088/036/A=001234En route")):
    full.add(parse(line), now - 200 + 60 * i)
sheet = Image.new("RGB", (3 * 340 + 20, 410), "#2A2F36")
for i, s in enumerate((full, empty, off)):
    sheet.paste(tft(s), (20 + i * 340, 20))
    sheet.paste(oled(s).convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(aprs.HERE / "maquette.png")
print("test_aprs : OK")
