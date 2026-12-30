#!/usr/bin/env python3
"""Messages ACARS des avions (131 MHz) : les derniers reçus sur le TFT ILI9341, le tout dernier sur l'OLED SH1106.

Ils sont décodés par acarsdec (clé RTL-SDR). L'affichage est celui de ../COMMUN. Les réglages sont dans config.ini.
"""
import configparser
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "GPS_LCD"), str(HERE.parent / "COMMUN")]
import ui
from messages import Inbox, clean, number, run

DEFAULT = "131.525, 131.725, 131.825, 131.850"  # MHz, Europe
SPREAD = 1.95    # MHz entre la première et la dernière fréquence : largeur vue par acarsdec

LABELS = {  # codes ACARS dont le sens est documenté ; les autres s'affichent tels quels
    "_d": "accusé de réception", "Q0": "test de liaison", "SQ": "balise d'une station au sol",
    ":;": "changement de fréquence", "SA": "état de la liaison", "H1": "systèmes de bord", "RA": "réponse du sol",
    "5U": "demande de météo", "80": "compte rendu automatique", "A9": "ATIS", "B9": "demande d'ATIS",
    "A1": "clairance océanique", "B1": "demande de clairance océanique",
    "A3": "clairance de départ", "B3": "demande de clairance de départ",
    "AA": "message du contrôleur", "BA": "message au contrôleur", "A6": "suivi ADS-C", "B6": "suivi ADS-C"}


def parse(line):
    """Ligne JSON d'acarsdec -> message, ou None si elle est illisible."""
    try:
        m = json.loads(line)
        label = m["label"]
    except (ValueError, KeyError, TypeError):
        return None
    if label[:1] == "Q" and label not in LABELS:
        what = "mouvement de l'avion"
    else:
        what = LABELS.get(label, f"code {label}")
    tail = m.get("tail", "").strip(".")
    flight = m.get("flight", "")
    route = " → ".join(m[k] for k in ("depa", "dsta") if m.get(k))
    text = clean(" ".join((route, m.get("text", ""))))
    who = flight or tail or "Sol"
    return dict(who=clean(who), what=f"{clean(tail)}, {what}" if flight and tail else what, text=text)


def inbox(freqs):
    return Inbox("ACARS", ui.BLUE, freqs)


def load(path=HERE / "config.ini"):
    """(fréquences, gain, correction) ; une valeur fausse est signalée et remplacée."""
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(path, encoding="utf-8")

    def frequencies():
        text = conf.get("acars", "frequences", fallback="") or DEFAULT
        try:
            freqs = [float(f) for f in text.split(",")]
            if all(24 <= f <= 1766 for f in freqs) and max(freqs) - min(freqs) <= SPREAD and len(freqs) <= 16:
                return freqs
        except ValueError:
            pass
        print(f"config.ini : fréquences « {text} » illisibles ou trop écartées, {DEFAULT} utilisé")
        return [float(f) for f in DEFAULT.split(",")]

    return frequencies(), number(conf, "acars", "gain", 40, 0, 49.6), round(number(conf, "acars", "correction", 0, -200, 200))


def commands(freqs, gain, ppm):
    return [["acarsdec", "-o", "4", "-g", f"{gain:g}", "-p", str(ppm), "-r", "0", *(f"{f:.3f}" for f in freqs)]]


def main():
    freqs, gain, ppm = load()
    run(inbox(freqs), parse, commands(freqs, gain, ppm))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
