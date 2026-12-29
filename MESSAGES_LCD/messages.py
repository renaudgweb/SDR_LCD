#!/usr/bin/env python3
"""Messages radio : les derniers reçus sur le TFT ILI9341, le tout dernier sur l'OLED SH1106.

ACARS (avions, 131 MHz) par acarsdec, APRS (radioamateurs, 144,8 MHz) par rtl_fm et multimon-ng. La clé RTL-SDR
n'écoute que l'un des deux à la fois : ils alternent. Le pilote des écrans est celui de ../GPS_LCD, les villes
viennent de ../RADAR_LCD. Les réglages sont dans config.ini.
"""
import configparser
import json
import math
import os
import re
import select
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "GPS_LCD"), str(HERE.parent / "RADAR_LCD")]
import ui
from radar import CITIES, offset

DEFAULTS = {"acars": "131.525, 131.725, 131.825, 131.850", "aprs": "144.800"}  # MHz, Europe
COLORS = {"acars": ui.BLUE, "aprs": ui.ORANGE}
SPREAD = 1.95    # MHz entre la première et la dernière fréquence ACARS : largeur vue par acarsdec
RETRY = 5        # s entre deux lancements d'un décodeur
START = 2        # s sans arrêt pour considérer que le décodeur a bien pris la clé
REPEAT = 60      # s pendant lesquelles un même message (relayé, répété) n'est affiché qu'une fois

LABELS = {  # codes ACARS dont le sens est documenté ; les autres s'affichent tels quels
    "_d": "accusé de réception", "Q0": "test de liaison", "SQ": "balise d'une station au sol",
    ":;": "changement de fréquence", "SA": "état de la liaison", "H1": "systèmes de bord", "RA": "réponse du sol",
    "5U": "demande de météo", "80": "compte rendu automatique", "A9": "ATIS", "B9": "demande d'ATIS",
    "A1": "clairance océanique", "B1": "demande de clairance océanique",
    "A3": "clairance de départ", "B3": "demande de clairance de départ",
    "AA": "message du contrôleur", "BA": "message au contrôleur", "A6": "suivi ADS-C", "B6": "suivi ADS-C"}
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
    """Relevé météo APRS (pieds, degrés Fahrenheit, nœuds) en unités françaises ; vide si rien n'est lisible."""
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


def clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def parse_aprs(line):
    """Ligne de multimon-ng -> message, ou None si ce n'est pas un paquet APRS."""
    m = re.match(r"(?:APRS: )?([A-Za-z0-9-]{3,9})>([^:]+):(.+)", line, re.S)
    if not m:
        return None
    who, to, info = m.groups()
    kind, body, prefix, found = info[0], info[1:], "", None
    if kind == "}":  # paquet relayé depuis internet : le vrai est à l'intérieur
        return parse_aprs(body)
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
    return dict(kind="aprs", who=who, what=what, text=clean(text))


def parse_acars(line):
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
    return dict(kind="acars", who=clean(who), what=f"{clean(tail)}, {what}" if flight and tail else what, text=text)


class Decoder:
    """Décodeur en sous-processus, éventuellement plusieurs à la chaîne. Il s'arrête de lui-même sans clé."""

    def __init__(self, commands):
        self.procs, self.rest = [], b""
        try:
            for command in commands:
                source = self.procs[-1].stdout if self.procs else subprocess.DEVNULL
                self.procs.append(subprocess.Popen(command, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
                if len(self.procs) > 1:
                    source.close()  # seul le programme suivant doit lire, sinon il ne verrait pas la fin
        except OSError:
            self.stop()
            raise

    def lines(self, wait):
        """Lignes reçues avant wait secondes, ou None si le décodeur s'est arrêté."""
        out = self.procs[-1].stdout
        if not select.select([out], [], [], wait)[0]:
            return []
        data = os.read(out.fileno(), 65536)
        if not data:
            return None
        # découpe sur \n seulement : str.splitlines couperait aussi sur des caractères valides en APRS
        *full, self.rest = (self.rest + data).split(b"\n")
        return [line.decode("utf-8", "replace").rstrip("\r") for line in full]

    def stop(self):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if self.procs:
            self.procs[-1].stdout.close()


def commands(mode, freqs, gain, ppm):
    if mode == "acars":
        return [["acarsdec", "-o", "4", "-g", f"{gain:g}", "-p", str(ppm), "-r", "0", *(f"{f:.3f}" for f in freqs)]]
    return [["rtl_fm", "-f", f"{freqs[0] * 1e6:.0f}", "-s", "22050", "-g", f"{gain:g}", "-p", str(ppm)],
            ["multimon-ng", "-q", "-t", "raw", "-a", "AFSK1200", "-A", "-"]]


PARSE = {"acars": parse_acars, "aprs": parse_aprs}


class Inbox:
    """État affiché : messages reçus, le plus récent d'abord, et écoute en cours."""

    def __init__(self, mode, freqs):
        self.mode, self.freqs = mode, freqs
        self.messages, self.count, self.state, self.next = deque(maxlen=20), 0, "wait", ""

    def add(self, message, now=None):
        message["at"] = now or time.time()
        for old in self.messages:
            if message["at"] - old["at"] < REPEAT and all(message[k] == old[k] for k in ("kind", "who", "what", "text")):
                return
        self.messages.appendleft(message)
        self.count += 1


def wrap(text, font, width, lines):
    """Coupe text à la largeur de l'écran, de préférence sur un espace ; « … » s'il en reste."""
    out = []
    while text and len(out) < lines:
        n = min(len(text), 100)
        while font.getlength(text[:n]) > width:
            n -= 1
        if n < len(text) and text[n] != " " and (space := text.rfind(" ", 0, n)) > n // 2:
            n = space
        out.append(text[:n])
        text = text[n:].lstrip()
    if text:
        last = out[-1]
        while font.getlength(last + "…") > width:
            last = last[:-1]
        out[-1] = last + "…"
    return out


def mhz(freqs):
    return " – ".join(f"{f:.3f}".rstrip("0").replace(".", ",") for f in sorted({min(freqs), max(freqs)}))


def tft(box):
    im = Image.new("RGB", (320, 240), ui.BG)
    d = ImageDraw.Draw(im)
    d.ellipse((6, 5, 15, 14), fill={"on": ui.GREEN, "wait": ui.ORANGE, "off": ui.RED}[box.state])
    title = box.mode.upper()
    d.text((22, 10), title, font=ui.TITLE, fill=COLORS[box.mode], anchor="lm")
    d.text((30 + d.textlength(title, font=ui.TITLE), 10), f"{mhz(box.freqs)} MHz", font=ui.LABEL, fill=ui.DIM, anchor="lm")
    d.text((314, 10), time.strftime("%H:%M"), font=ui.TITLE, fill=ui.FG, anchor="rm")
    d.line((0, 20, 320, 20), fill=ui.LINE)
    y = 24
    if not box.messages:
        d.text((160, 110), "En écoute" if box.state != "off" else "clé SDR absente ou occupée", font=ui.H3,
               fill=ui.DIM if box.state != "off" else ui.RED, anchor="mm")
        if box.state != "off":
            d.text((160, 136), "les messages s'afficheront ici", font=ui.LABEL, fill=ui.DIM, anchor="mm")
    for m in box.messages:
        lines = wrap(m["text"], ui.LABEL, 300, 3)
        height = 18 + 15 * len(lines)
        if y + height > 222:
            break
        d.rectangle((2, y + 2, 4, y + height - 3), fill=COLORS[m["kind"]])
        d.text((10, y + 8), m["who"], font=ui.SMALL, fill=COLORS[m["kind"]], anchor="lm")
        left = 18 + d.textlength(m["who"], font=ui.SMALL)
        what = wrap(m["what"], ui.LABEL, 280 - left, 1)
        d.text((left, y + 8), what[0] if what else "", font=ui.LABEL, fill=ui.DIM, anchor="lm")
        d.text((314, y + 8), time.strftime("%H:%M", time.localtime(m["at"])), font=ui.LABEL, fill=ui.DIM, anchor="rm")
        for i, line in enumerate(lines):
            d.text((10, y + 24 + 15 * i), line, font=ui.LABEL, fill=ui.FG, anchor="lm")
        y += height + 4
    d.line((0, 222, 320, 222), fill=ui.LINE)
    note = "clé SDR absente ou occupée" if box.state == "off" and box.messages else f"{box.count} message{'s' * (box.count > 1)}"
    d.text((6, 231), note, font=ui.LABEL, fill=ui.RED if note[0] == "c" else ui.DIM, anchor="lm")
    d.text((314, 231), box.next, font=ui.LABEL, fill=ui.DIM, anchor="rm")
    return im


def oled(box):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    if not box.messages:
        big, small = ("SDR", "clé absente ou occupée") if box.state == "off" else (box.mode.upper(), f"en écoute, {mhz(box.freqs[:1])} MHz")
        d.text((64, 22), big, font=ui.OLED_BIG, fill=1, anchor="mm")
        d.text((64, 48), small, font=ui.OLED_SMALL, fill=1, anchor="mm")
        return im
    m = box.messages[0]
    d.text((0, 11), m["who"], font=ui.OLED_BIG, fill=1, anchor="lm")
    at = time.strftime("%H:%M", time.localtime(m["at"]))
    if d.textlength(m["who"], font=ui.OLED_BIG) + d.textlength(at, font=ui.OLED_SMALL) < 124:
        d.text((127, 11), at, font=ui.OLED_SMALL, fill=1, anchor="rm")
    for i, line in enumerate((wrap(m["what"], ui.OLED_SMALL, 128, 1) + wrap(m["text"], ui.OLED_SMALL, 128, 2))[:3]):
        d.text((0, 30 + 13 * i), line, font=ui.OLED_SMALL, fill=1, anchor="lm")
    return im


def load(path=HERE / "config.ini"):
    """({mode: fréquences} dans l'ordre d'écoute, minutes, gain, correction) ; une valeur fausse est signalée et remplacée."""
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(path, encoding="utf-8")

    def number(key, default, low, high):
        text = conf.get("messages", key, fallback="").strip().replace(",", ".")
        try:
            if low <= float(text or default) <= high:
                return float(text or default)
        except ValueError:
            pass
        print(f"config.ini : {key} « {text} » illisible ou hors de {low} à {high}, {default} utilisé")
        return default

    def frequencies(mode):
        text = conf.get("frequences", mode, fallback="") or DEFAULTS[mode]
        try:
            freqs = [float(f) for f in text.split(",")]
            if all(24 <= f <= 1766 for f in freqs) and max(freqs) - min(freqs) <= SPREAD and len(freqs) <= 16:
                return freqs
        except ValueError:
            pass
        print(f"config.ini : fréquences {mode} « {text} » illisibles ou trop écartées, {DEFAULTS[mode]} utilisé")
        return [float(f) for f in DEFAULTS[mode].split(",")]

    asked = [m.strip().lower() for m in conf.get("messages", "ecoute", fallback="acars, aprs").split(",")]
    modes = [m for m in asked if m in DEFAULTS]
    if not modes or len(modes) < len(asked):
        print(f"config.ini : ecoute « {', '.join(asked)} », attendu acars, aprs ou les deux")
    return ({m: frequencies(m) for m in modes or DEFAULTS}, number("minutes", 5, 1, 1440),
            number("gain", 40, 0, 49.6), round(number("correction", 0, -200, 200)))


def main():
    import atexit
    import signal

    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106

    from main import TFT

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    ui.ZONES = [(0, y, 320, y + 20) for y in range(0, 240, 20)]  # bandes comparées et renvoyées séparément par TFT.show
    screen = TFT()  # avant l'OLED, voir GPS_LCD/main.py
    atexit.register(screen.clear)
    small = sh1106(spi())
    listen, minutes, gain, ppm = load()
    modes = list(listen)
    box = Inbox(modes[0], listen[modes[0]])
    decoder, retry_at, drawn_at = None, 0, 0
    turn = time.monotonic() + minutes * 60
    while True:
        now = time.monotonic()
        if len(modes) > 1 and now >= turn:
            modes.append(modes.pop(0))
            box.mode, box.freqs, turn, retry_at = modes[0], listen[modes[0]], now + minutes * 60, 0
            if decoder:
                decoder.stop()
                decoder = None
        if decoder is None and now >= retry_at:
            retry_at = now + RETRY
            try:
                decoder, started = Decoder(commands(box.mode, box.freqs, gain, ppm)), now
            except OSError as e:
                print(e)
                box.state = "off"
        if decoder is None:
            time.sleep(0.5)
        else:
            lines = decoder.lines(0.5)
            if lines is None:
                if box.state != "off":
                    print(f"{box.mode} : décodeur arrêté, clé SDR absente ou occupée")
                decoder.stop()
                decoder, box.state = None, "off"
            else:
                for line in lines:
                    message = PARSE[box.mode](line)
                    if message:
                        print(box.mode, line.strip())
                        box.add(message)
                if now - started > START:
                    box.state = "on"
        if now - drawn_at >= 1 or decoder is None:
            drawn_at = now
            left = math.ceil(max(0, turn - now) / 60)
            box.next = f"{modes[1].upper()} dans {left} min" if len(modes) > 1 else ""
            screen.show(tft(box))
            small.display(oled(box))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
