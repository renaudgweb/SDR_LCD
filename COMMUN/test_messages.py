#!/usr/bin/env python3
"""Vérifie sans matériel ce que partagent ACARS_LCD et APRS_LCD : répétitions, coupe du texte, décodeurs, nombres de config.ini."""
import configparser
import time

from messages import Decoder, Inbox, number, ui, wrap

# un message relayé ou répété n'est compté qu'une fois
box = Inbox("APRS", ui.ORANGE, [144.8])
now = time.time()
for delay in (0, 10, 30, 300):
    box.add(dict(who="F4ABC", what="statut", text="QRV"), now + delay)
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

conf = configparser.ConfigParser()
conf.read_string("[aprs]\ngain = 2,5\ncorrection = fort\nfrequence = 0")
assert number(conf, "aprs", "gain", 40, 0, 49.6) == 2.5 and number(conf, "aprs", "correction", 0, -200, 200) == 0
assert number(conf, "aprs", "frequence", 144.8, 24, 1766) == 144.8 and number(conf, "absente", "gain", 40, 0, 49.6) == 40
print("test_messages : OK")
