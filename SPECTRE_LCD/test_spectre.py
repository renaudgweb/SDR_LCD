#!/usr/bin/env python3
"""Vérifie calculs, config et cas limites avec des signaux synthétiques, sans matériel. « python3 test_spectre.py maquette » redessine aussi maquette.png."""
import sys

import numpy as np
from PIL import Image

import spectre
from spectre import RATE, Band, Spectrum, parse_band

rng = np.random.default_rng(1)


def air(*tones):
    """Fausse antenne : porteuses (MHz, amplitude) dans du bruit ; hors de la bande captée, rien n'est reçu."""
    def samples(center, count):
        t = np.arange(count) / RATE
        z = rng.normal(0, 1, count) + 1j * rng.normal(0, 1, count) + 3  # +3 : composante continue de la clé
        for mhz, amp in tones:
            if abs(mhz * 1e6 - center) < RATE / 2:
                z = z + amp * np.exp(2j * np.pi * (mhz * 1e6 - center) * t)
        return z.astype(np.complex64)
    return samples


shots = []
for name, text, tones in (("fm", "87.5 - 108", ((88.8, 3), (92.4, 9), (99.8, 5), (103.4, 12), (107.9, 4))),
                          ("433", "433.05 - 434.79", ((433.9203, 2), (434.42, .5))),
                          ("pmr", "446 - 446.2", ((446.00625, 1), (446.19375, .4)))):
    s = Spectrum(name, Band(*parse_band(text)))
    for _ in range(12):
        s.add(s.band.spectrum(air(*tones)))
    got = sorted(hz / 1e6 for hz, _, _ in s.peaks())
    assert len(got) == len(tones) and all(abs(g - m) * 1e6 <= s.band.px for g, (m, _) in zip(got, tones)), (name, got)
    loudest = max(tones, key=lambda t: t[1])[0]
    assert abs(s.peaks(1)[0][0] / 1e6 - loudest) * 1e6 <= s.band.px, name
    assert s.fall[:12].any() and not s.fall[12:].any()                        # la cascade descend d'une ligne à la fois
    shots.append((spectre.tft(s), spectre.oled(s)))
assert len(Band(87.5e6, 108e6).centers) == 11 and len(Band(433.05e6, 434.79e6).centers) == 1
assert Band(87.5e6, 108e6).label(103.4e6) == "103,4" and [t for _, t in Band(87.5e6, 108e6).ticks()][0] == "90"

quiet = Spectrum("868", Band(863e6, 870e6))
for _ in range(5):
    quiet.add(quiet.band.spectrum(air()))
assert not quiet.peaks(), quiet.peaks()                                       # bruit et composante continue : aucun signal
off = Spectrum("fm", Band(87.5e6, 108e6))
off.error = "clé SDR absente ou occupée"
shots += [(spectre.tft(x), spectre.oled(x)) for x in (quiet, off)]
spectre.tft(Spectrum("fm", off.band)), spectre.oled(Spectrum("fm", off.band))  # avant la première mesure

for lo, hi in ((24, 1766), (100, 100.1), (174, 230), (1088, 1092)):           # chaque colonne lit une raie proche
    b = Band(lo * 1e6, hi * 1e6)
    assert len(b.starts) == 320 and (np.diff(b.starts) >= 0).all()

for text, want in (("88 - 108", (88e6, 108e6)), ("433,05-434,79", (433.05e6, 434.79e6)), ("108 - 88", None), ("fm", None),
                   ("10 - 20", None), ("100 - 2000", None), ("100 - 100.01", None), ("", None), ("nan - 100", None)):
    got = parse_band(text)
    assert got == want or np.allclose(got, want), (text, got)
conf = spectre.HERE / "test-config.tmp"
try:
    for text, name, lo, gain in (("bande = 433\ngain = 40,2", "433", 433.05e6, 40.2), ("bande = 430 - 440", "bande", 430e6, 30),
                                 ("bande = zzz\ngain = fort", "fm", 87.5e6, 30), ("", "fm", 87.5e6, 30)):
        conf.write_text(f"[spectre]\n{text}\n[bandes]\nfm = 87.5 - 108\n433 = 433.05 - 434.79\n")
        n, b, g, _ = spectre.load(conf)
        assert (n, g) == (name, gain) and abs(b.lo - lo) < 1, (text, n, b.lo, g)
finally:
    conf.unlink()
real = spectre.configparser.ConfigParser()
real.read(spectre.HERE / "config.exemple.ini", encoding="utf-8")
assert all(parse_band(v) for v in real["bandes"].values()) and real["spectre"]["bande"] in real["bandes"]

sheet = Image.new("RGB", (5 * 340 + 20, 410), "#2A2F36")
for i, (big, small) in enumerate(shots):
    sheet.paste(big, (20 + i * 340, 20))
    sheet.paste(small.convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(spectre.HERE / "maquette.png")
print("test_spectre : OK")
