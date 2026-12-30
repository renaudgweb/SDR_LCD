#!/usr/bin/env python3
"""Messages APRS des radioamateurs (144,8 MHz) : les derniers reçus sur le TFT ILI9341, le tout dernier sur l'OLED SH1106.

Ils sont décodés par rtl_fm (clé RTL-SDR) et multimon-ng. L'affichage est celui de ../COMMUN, les villes viennent de
../RADAR_LCD. Les réglages sont dans config.ini.
"""
import configparser
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("GPS_LCD", "RADAR_LCD", "COMMUN")]
import ui
from messages import Inbox, clean, number, run
from radar import CITIES, offset

SYMBOLS = {">": "voiture", "-": "maison", "_": "météo", "#": "relais", "&": "passerelle", "k": "camion", "[": "piéton",
           "b": "vélo", "<": "moto", "O": "ballon", "'": "petit avion", "^": "avion", "X": "hélicoptère",
           "Y": "voilier", "s": "bateau", "r": "répéteur", "v": "fourgon", "j": "Jeep", "R": "camping-car"}

PLAIN = re.compile(r"(\d\d)([\d ]{2}\.[\d ]{2})([NS])(.)([01]\d\d)([\d ]{2}\.[\d ]{2})([EW])(.)(.*)")
PACKED = re.compile(r"[/\\A-Za-j]([!-{]{4})([!-{]{4})(.)...(.*)")


def base91(text):
    n = 0
    for c in text:
        n = n * 91 + ord(c) - 33
    return n


def mic_e(to, info):
    """Position compacte des postes mobiles : la latitude est cachée dans le destinataire du paquet."""
    if len(info) < 9 or not re.fullmatch(r"[0-9A-LP-Z]{6}", to[:6]):
        return None
    digits = [int(c) if c.isdigit() else 0 if c in "KLZ" else (ord(c) - 65) % 15 for c in to[:6]]
    lat = digits[0] * 10 + digits[1] + (digits[2] * 10 + digits[3] + digits[4] / 10 + digits[5] / 100) / 60
    d, m, h, sp, dc, se = (ord(c) - 28 for c in info[1:7])
    d += 100 * (to[4] >= "P")
    d -= 80 if 180 <= d <= 189 else 190 if 190 <= d <= 199 else 0
    lon = d + (m % 60 + h / 100) / 60
    knots = (sp * 10 + dc // 10) % 800
    pos = (lat if to[3] >= "P" else -lat, -lon if to[5] >= "P" else lon)
    text = info[9:]
    if text[:1] in ("`", "'"):  # marque du poste : un caractère devant, deux derrière
        text = text[1:-2]
    elif text[:1] in (">", "]"):
        text = text[1:]
    text = re.sub(r"^[!-{]{3}\}", "", text)  # altitude
    return pos, info[7], (f"{knots * 1.852:.0f} km/h " if knots > 1 else "") + text


def locate(text):
    """Position en clair ou compressée au début de text -> (position, symbole, suite), sinon None."""
    if m := PLAIN.match(text):
        la, lam, ns, _, lo, lom, ew, symbol, rest = m.groups()
        lat, lon = (int(deg) + float(minute.replace(" ", "0")) / 60 for deg, minute in ((la, lam), (lo, lom)))
        return (lat if ns == "N" else -lat, lon if ew == "E" else -lon), symbol, rest
    if m := PACKED.match(text):
        return (90 - base91(m[1]) / 380926, base91(m[2]) / 190463 - 180), m[3], m[4]
    return None


def near(pos):
    """« Lyon, 12 km NE » d'après la ville connue la plus proche ; les coordonnées si elle est trop loin."""
    if abs(pos[0]) > 85 or abs(pos[1]) > 180:
        return ""
    name, (x, y) = min(((n, offset((la, lo), pos)) for n, la, lo in CITIES), key=lambda c: math.hypot(*c[1]))
    km = math.hypot(x, y)
    if km > 150:
        return f"{pos[0]:.2f}, {pos[1]:.2f}"
    return name if km < 5 else f"{name}, {km:.0f} km {ui.POINTS[round(math.degrees(math.atan2(x, y)) / 45) % 8]}"


def weather(text):
    """Relevé météo (pieds, degrés Fahrenheit, nœuds) en unités françaises ; vide si rien n'est lisible."""
    out = []
    if m := re.search(r"t(-\d\d|\d{3})", text):
        out.append(f"{(int(m[1]) - 32) / 1.8:.0f} °C")
    if m := re.match(r"\d{3}/(\d{3})", text):
        out.append(f"vent {int(m[1]) * 1.852:.0f} km/h")
    elif m := re.search(r"s(\d{3})", text):
        out.append(f"vent {int(m[1]) * 1.609:.0f} km/h")
    if m := re.search(r"h(\d\d)", text):
        out.append(f"humidité {int(m[1]) or 100} %")
    if m := re.search(r"b(\d{5})", text):
        out.append(f"{int(m[1]) / 10:.0f} hPa")
    return ", ".join(out)


def parse(line):
    """Ligne de multimon-ng -> message, ou None si ce n'est pas un paquet APRS."""
    m = re.match(r"(?:APRS: )?([A-Za-z0-9-]{3,9})>([^:]+):(.+)", line, re.S)
    if not m:
        return None
    who, to, info = m.groups()
    kind, body, prefix, found = info[0], info[1:], "", None
    if kind == "}":  # paquet relayé depuis internet : le vrai est à l'intérieur
        return parse(body)
    if kind in "`'":
        found = mic_e(to, info)
    elif kind in "!=":
        found = locate(body)
    elif kind in "/@":
        found = locate(body[7:])  # après l'heure
    elif kind == ";" and len(body) > 17:
        prefix, found = body[:9].strip() + ", ", locate(body[17:])
    elif kind == ")" and (m := re.match(r"([^!_]{3,9})[!_](.*)", body)):
        prefix, found = m[1].strip() + ", ", locate(m[2])
    what, text = "autre", body
    if found:
        pos, symbol, text = found
        what = prefix + ", ".join(filter(None, (SYMBOLS.get(symbol, "position"), near(pos))))
        if symbol == "_":
            text = weather(text) or text
        elif m := re.match(r"(\d{3})/(\d{3})", text):
            text = (f"{int(m[2]) * 1.852:.0f} km/h " if int(m[2]) > 1 else "") + text[7:]
        if m := re.search(r"/A=(-\d{5}|\d{6})", text):
            text = f"{text[:m.start()]} {text[m.end():]} alt. {int(m[1]) * 0.3048:.0f} m"
        text = re.sub(r"\|[!-{]{4,14}\||![!-~][!-{ ]{2}!", " ", text)  # télémesure et décimales de position
    elif kind == ":" and body[9:10] == ":":
        to, text = body[:9].strip(), body[10:]
        what = "télémesure" if re.match(r"PARM\.|UNIT\.|EQNS\.|BITS\.", text) else f"message pour {to}"
        text = re.sub(r"\{\w{1,5}\}?\w*$", "", text)
        if m := re.fullmatch(r"(ack|rej)\w+", text.strip()):
            text = "bien reçu" if m[1] == "ack" else "refusé"
    elif kind == ">":
        what = "statut"
    elif kind == "T":
        what = "télémesure"
    elif kind == "_":
        what, text = "météo", weather(body[8:]) or body
    else:
        text = info  # type inconnu : rien à retirer
    return dict(who=who, what=what, text=clean(text))


def inbox(mhz):
    return Inbox("APRS", ui.ORANGE, [mhz])


def load(path=HERE / "config.ini"):
    """(fréquence, gain, correction) ; une valeur fausse est signalée et remplacée."""
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(path, encoding="utf-8")
    return (number(conf, "aprs", "frequence", 144.8, 24, 1766), number(conf, "aprs", "gain", 40, 0, 49.6),
            round(number(conf, "aprs", "correction", 0, -200, 200)))


def commands(mhz, gain, ppm):
    return [["rtl_fm", "-f", f"{mhz * 1e6:.0f}", "-s", "22050", "-g", f"{gain:g}", "-p", str(ppm)],
            ["multimon-ng", "-q", "-t", "raw", "-a", "AFSK1200", "-A", "-"]]


def main():
    mhz, gain, ppm = load()
    run(inbox(mhz), parse, commands(mhz, gain, ppm))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
