#!/usr/bin/env python3
"""Vérifie lecture des messages, config, décodeurs et cas limites sans matériel. « python3 test_messages.py maquette » redessine aussi maquette.png."""
import random
import sys
import time

from PIL import Image

import messages
from messages import Decoder, Inbox, near, parse_acars, parse_aprs, ui, wrap


def close(got, want):
    return all(abs(g - w) < 1e-3 for g, w in zip(got, want))


# positions : exemples de la norme APRS 1.0.1
assert close(messages.locate("4903.50N/07201.75W-Test")[0], (49.0583, -72.0292))
assert close(messages.locate("/5L!!<*e7>7P[")[0], (49.5, -72.75)) and messages.locate("/5L!!<*e7>7P[")[1] == ">"
pos, symbol, text = messages.mic_e("S32U6T", '`(_fn"Oj/')
assert close(pos, (33 + 25.64 / 60, -(12 + 7.74 / 60))) and symbol == "j" and text == "37 km/h ", (pos, symbol, text)
assert messages.locate("ceci n'est pas une position") is None and messages.mic_e("APRS", "`abc") is None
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
    m = parse_aprs(line)
    assert (m["who"], m["what"], m["text"]) == (who, what, text), (line, m)
for line in ("", "APRS: ", "bruit", "F4ABC>APRS:", "}}}"):
    assert parse_aprs(line) is None, line
rng = random.Random(1)
for _ in range(20000):  # des paquets quelconques ne doivent jamais arrêter le programme
    info = "".join(chr(rng.randrange(28, 128)) for _ in range(rng.randrange(1, 40)))
    parse_aprs("F4ABC>" + rng.choice(("APRS", "S32U6T", "T5PPYZ")) + ":" + rng.choice("!=/@`';):>_T}") + info)

acars = ('{"label":"5V","ack":false,"tail":"PH-BXR","flight":"KL1681","msgno":"S53A"}',
         '{"label":"Q0","tail":"LN-DYY","flight":"DY083J"}',
         '{"label":"H1","tail":"F-GTAE","flight":"AF7728","text":"#DFB00000/V206,05,124,183,02,00,00000/V3XX,XX,XXX,XXX,XXXX/V4XX,XX,XXX,XXX,XXXX/V5XX,XX,XXX,XXX,XXXX/V6XX,XX,XXX,XXX,XXXX/V7044,078,00081,22222222222111/V8042,083,00061,22222222222111/"}',
         '{"label":"_d","ack":"5","tail":"LN-DYY"}',
         '{"label":"QQ","tail":"..F-GKXA","flight":"AF1234","depa":"LFPG","dsta":"LFLL","text":"LFPGLFLL\\r\\n1012"}',
         '{"label":"SQ","tail":"","text":"00XSZRH"}')
got = [parse_acars(line) for line in acars]
assert [m["who"] for m in got] == ["KL1681", "DY083J", "AF7728", "LN-DYY", "AF1234", "Sol"]
assert got[1]["what"] == "LN-DYY, test de liaison" and got[0]["what"] == "PH-BXR, code 5V" and got[3]["what"] == "accusé de réception"
assert got[4]["text"] == "LFPG → LFLL LFPGLFLL 1012" and got[4]["what"] == "F-GKXA, mouvement de l'avion", got[4]
assert parse_acars("exiting ...") is None and parse_acars("[1]") is None and parse_acars("{}") is None

# un message relayé ou répété n'est compté qu'une fois
box = Inbox("aprs", [144.8])
now = time.time()
for delay in (0, 10, 30, 300):
    box.add(parse_aprs("F4ABC>APRS:>QRV"), now + delay)
assert box.count == 2 and [m["at"] - now for m in box.messages] == [300, 0]

assert wrap("un deux trois", ui.LABEL, 1000, 2) == ["un deux trois"] and wrap("", ui.LABEL, 100, 2) == []
cut = wrap("mot " * 60 + "X" * 300, ui.LABEL, 300, 3)
assert len(cut) == 3 and cut[-1].endswith("…") and all(ui.LABEL.getlength(c) <= 300 for c in cut)
assert all(ui.LABEL.getlength(c) <= 300 for c in wrap("W" * 400, ui.LABEL, 300, 3))

# décodeurs : chaîne de programmes, ligne reçue en deux fois, caractère 0x1c, fin, arrêt d'un programme qui tourne
d = Decoder([["printf", r"un\034\r\nde"], ["cat"]])
time.sleep(0.3)
assert d.lines(1) == ["un\x1c"] and d.rest == b"de" and d.lines(1) is None
d.stop()
d = Decoder([["sh", "-c", "echo pret; exec sleep 60"], ["cat"]])
assert d.lines(1) == ["pret"] and d.lines(0.1) == []
d.stop()
assert all(p.returncode is not None for p in d.procs)
try:
    Decoder([["programme-absent"]])
    raise AssertionError("un décodeur absent doit être signalé")
except OSError:
    pass

conf = messages.HERE / "test-config.tmp"
try:
    for text, modes, minutes, gain in (("ecoute = aprs", ["aprs"], 5, 40), ("ecoute = APRS, acars\nminutes = 2,5\ngain = 30", ["aprs", "acars"], 2.5, 30),
                                       ("ecoute = zzz\nminutes = 0\ngain = fort", ["acars", "aprs"], 5, 40), ("", ["acars", "aprs"], 5, 40)):
        conf.write_text(f"[messages]\n{text}\n[frequences]\nacars = 118.0, 136.9\naprs = 145.825\n")
        listen, m, g, _ = messages.load(conf)
        assert (list(listen), m, g) == (modes, minutes, gain), (text, listen, m, g)
        assert listen["aprs"] == [145.825] and listen.get("acars", [131.525])[0] == 131.525  # plage trop large : valeurs par défaut
finally:
    conf.unlink()
listen, *_ = messages.load(messages.HERE / "config.exemple.ini")
assert listen == {"acars": [131.525, 131.725, 131.825, 131.850], "aprs": [144.8]}
assert messages.commands("acars", listen["acars"], 40.0, 0)[0][-4:] == ["131.525", "131.725", "131.825", "131.850"]
assert messages.commands("aprs", listen["aprs"], 40.0, 0)[0][:3] == ["rtl_fm", "-f", "144800000"]

shots = []
full = Inbox("acars", listen["acars"])
full.state, full.next = "on", "APRS dans 4 min"
for i, m in enumerate(got):
    full.add(m, now - 600 + 60 * i)
shots.append(full)
mixed = Inbox("aprs", listen["aprs"])
mixed.state, mixed.next = "on", "ACARS dans 2 min"
for i, line in enumerate(("F1ZZZ>APRS:@092345z4445.60N/00453.40E_220/004g005t045h80b10132", "F4ABC>APRS::F5XYZ    :Bonjour, rendez-vous sur 145.500 à 21 h ?{003",
                          "F4ABC-9>APU25N:=4550.40N/00457.00E>088/036/A=001234En route")):
    mixed.add(parse_aprs(line), now - 200 + 60 * i)
shots += [mixed, Inbox("acars", listen["acars"]), Inbox("aprs", listen["aprs"])]
shots[2].state, shots[2].next, shots[3].state = "on", "APRS dans 5 min", "off"
sheet = Image.new("RGB", (4 * 340 + 20, 410), "#2A2F36")
for i, s in enumerate(shots):
    sheet.paste(messages.tft(s), (20 + i * 340, 20))
    sheet.paste(messages.oled(s).convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(messages.HERE / "maquette.png")
print("test_messages : OK")
