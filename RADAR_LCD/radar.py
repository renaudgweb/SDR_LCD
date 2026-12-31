#!/usr/bin/env python3
"""Radar d'avions : carte sur le TFT ILI9341, avion le plus proche sur l'OLED SH1106.

Les avions viennent de dump1090 (clé RTL-SDR, 1090 MHz), lancé et relancé d'ici ; sa page web est ouverte au réseau
local, sur le port 8080. C'est le fork renaudgweb/dump1090, installé par ../installer.sh. Le pilote des écrans
et la lecture du GPS sont ceux de ../GPS_LCD. Le centre du radar est, dans l'ordre : le GPS s'il est branché,
la position de config.ini, la dernière position du GPS (position.txt), sinon une estimation d'après les avions reçus.
Le fond de carte et les espaces aériens se choisissent dans config.ini.
"""
import glob
import json
import math
import subprocess
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "GPS_LCD"))
import ui
from fond import Fond, mercator, pixel

POSITION = HERE / "position.txt"
URL = "http://127.0.0.1:8080/data.json"
DUMP1090 = ["dump1090", "--interactive", "--net", "--interactive-ttl", "300"]  # s avant d'oublier un avion perdu
SOURCES = Path.home() / "Documents/SDR/dump1090"  # dump1090 lit gmap.html et openaip.txt dans le dossier courant
KEYS = {"2832", "2838"}  # identifiants USB des clés RTL-SDR
RETRY = 5                # s entre deux lancements de dump1090
RANGES = (25, 50, 100, 200, 400)  # km : la plus petite portée qui contient tous les avions
OLD = 15                 # s sans changement avant de griser un avion

CX, CY, R = 120, 120, 112
CITIES = (  # par priorité d'étiquetage
    ("Paris", 48.86, 2.35), ("Lyon", 45.76, 4.84), ("Marseille", 43.30, 5.37), ("Toulouse", 43.60, 1.44),
    ("Bordeaux", 44.84, -0.58), ("Nantes", 47.22, -1.55), ("Strasbourg", 48.57, 7.75), ("Lille", 50.63, 3.06),
    ("Nice", 43.70, 7.27), ("Genève", 46.20, 6.14), ("Turin", 45.07, 7.69), ("Rennes", 48.11, -1.68),
    ("Grenoble", 45.19, 5.72), ("Montpellier", 43.61, 3.88), ("Clermont", 45.78, 3.08), ("Dijon", 47.32, 5.04),
    ("Valence", 44.93, 4.89), ("St-Étienne", 45.44, 4.39), ("Avignon", 43.95, 4.81), ("Limoges", 45.83, 1.26),
    ("Tours", 47.39, 0.69), ("Brest", 48.39, -4.49), ("Perpignan", 42.69, 2.90), ("Le Puy", 45.04, 3.88),
    ("Annecy", 45.90, 6.13), ("Gap", 44.56, 6.08), ("Mâcon", 46.31, 4.83), ("Montélimar", 44.56, 4.75))


def parse(planes):
    """data.json de dump1090 -> unités métriques, None pour ce qui n'est pas encore reçu."""
    # vitesse et cap arrivent dans le même message : sans vitesse, le cap 0 veut dire inconnu
    return [dict(hex=p["hex"], name=p["flight"].strip() or p["hex"].upper(),
                 pos=(p["lat"], p["lon"]) if p["lat"] else None,
                 alt=round(p["altitude"] * 0.3048) or None, speed=round(p["speed"] * 1.852) or None,
                 track=p["track"] if p["speed"] else None, climb=p["vert_rate"] or 0)
            for p in planes]


def offset(home, pos):
    """Écart en km vers l'est et vers le nord."""
    # ponytail: Terre plate autour du centre, erreur < 2 % jusqu'à 400 km ; haversine si on va plus loin
    return ((pos[1] - home[1]) * 111.32 * math.cos(math.radians(home[0])), (pos[0] - home[0]) * 110.57)


class Radar:
    def __init__(self, home=None):
        self.home, self.exact = home, home is not None
        self.sum, self.count = [0.0, 0.0], 0
        self.trails, self.planes, self.state = {}, [], "off"
        self.heard = {}  # hex -> (données, heure de leur dernier changement)

    def update(self, planes, now):
        self.planes = planes
        heard = {}
        for p in planes:  # dump1090 ne dit pas depuis quand il n'entend plus un avion : ses données ne changent plus
            before, since = self.heard.get(p["hex"], (None, now))
            heard[p["hex"]] = (dict(p), since if p == before else now)
            p["old"] = now - heard[p["hex"]][1] > OLD
        self.heard = heard
        for p in planes:
            if p["pos"]:
                trail = self.trails.setdefault(p["hex"], deque(maxlen=60))
                if not trail or math.hypot(*offset(trail[-1], p["pos"])) >= 1:  # un point par km
                    trail.append(p["pos"])
                    self.sum = [a + b for a, b in zip(self.sum, p["pos"])]
                    self.count += 1
        self.trails = {h: t for h, t in self.trails.items() if any(p["hex"] == h for p in planes)}
        if not self.exact and self.count:  # arrondi à 0,1° pour que la carte ne glisse pas sans cesse
            self.home = tuple(round(s / self.count, 1) for s in self.sum)
        for p in planes:
            p["xy"] = offset(self.home, p["pos"]) if p["pos"] else None
            p["dist"] = math.hypot(*p["xy"]) if p["pos"] else math.inf
        planes.sort(key=lambda p: (p["dist"], p["name"]))

    @property
    def range(self):
        far = max((p["dist"] for p in self.planes if p["pos"]), default=RANGES[1])
        return next((r for r in RANGES if r >= far), RANGES[-1])


def color(p):
    if p["old"] or p["alt"] is None:
        return ui.DIM
    return ui.ORANGE if p["alt"] < 3000 else ui.GREEN if p["alt"] < 8000 else ui.BLUE


def altitude(p):
    if p["alt"] is None:
        return "--"
    arrow = " ↑" if p["climb"] > 300 else " ↓" if p["climb"] < -300 else ""  # pieds par minute
    return f"{p['alt']:,} m".replace(",", " ") + arrow


def tft(radar, fond=None):
    im = Image.new("RGB", (320, 240), ui.BG)
    d = ImageDraw.Draw(im)
    reach, boxes = radar.range, []
    back = fond and fond.get(radar.home, reach)
    mapped = back and back.mapped
    line, trace = (ui.DIM, ui.FG) if mapped else (ui.LINE, ui.OLD)
    if back:
        im.paste(back.image)
    if radar.home:
        (hx, hy), unit = mercator(radar.home), pixel(radar.home, reach, R)

    def px(pos):
        x, y = mercator(pos)  # même projection que le fond de carte
        return CX + (x - hx) / unit, CY + (y - hy) / unit

    def inside(x, y):
        return math.hypot(x - CX, y - CY) <= R

    def label(x, y, text, font, fill):
        """Étiquette à droite ou à gauche du point, omise s'il n'y a pas la place."""
        for at, anchor in ((x + 7, "lm"), (x - 7, "rm")):
            b = d.textbbox((at, y), text, font=font, anchor=anchor)
            if b[0] >= 0 and b[2] <= 238 and not any(
                    b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3] for o in boxes):
                d.text((at, y), text, font=font, fill=fill, anchor=anchor, stroke_width=1, stroke_fill=ui.BG)
                boxes.append(b)
                return

    for r in (R // 2, R):
        d.ellipse((CX - r, CY - r, CX + r, CY + r), outline=line)
    d.line((CX - R, CY, CX + R, CY), fill=line)
    d.line((CX, CY - R, CX, CY + R), fill=line)
    d.text((CX, CY - R + 9), "N", font=ui.TINY, fill=ui.RED, anchor="mm", stroke_width=1, stroke_fill=ui.BG)
    boxes.append((CX - 6, CY - R, CX + 6, CY - R + 17))

    if radar.home:
        cities = [] if mapped else [(n, *px((la, lo))) for n, la, lo in CITIES]  # la carte a déjà ses noms
        cities = [c for c in cities if inside(*c[1:])]
        for _, x, y in cities:
            d.rectangle((x - 1, y - 1, x + 1, y + 1), fill=ui.OLD)
        located = [(p, *px(p["pos"])) for p in radar.planes if p["pos"]]
        located = [l for l in located if inside(*l[1:])]
        for p, x, y in located:
            trail = [px(t) for t in radar.trails[p["hex"]]] + [(x, y)]
            d.line([t for t in trail if inside(*t)], fill=trace)
        for p, x, y in reversed(located):  # le plus proche au-dessus
            if p["track"] is None:
                d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color(p))
            else:
                a = math.radians(p["track"])
                d.polygon([(x + math.sin(a + t) * r, y - math.cos(a + t) * r)
                           for t, r in ((0, 8), (2.5, 7), (math.pi, 3), (-2.5, 7))], fill=color(p), outline=ui.BG)
            boxes.append((x - 6, y - 6, x + 6, y + 6))
        for i, (p, x, y) in enumerate(located):
            label(x, y, p["name"], ui.TINY, ui.DIM if p["old"] else ui.FG)
        for name, x, y in cities:
            label(x, y, name, ui.LABEL, ui.OLD)

    if back:
        d.text((2, 238), fond.credit, font=ui.OLED_SMALL, fill=ui.FG, anchor="ls", stroke_width=1, stroke_fill=ui.BG)
    d.line((240, 0, 240, 240), fill=ui.LINE)
    d.text((248, 14), time.strftime("%H:%M"), font=ui.TITLE, fill=ui.FG, anchor="lm")
    d.ellipse((302, 9, 312, 19), fill={"on": ui.GREEN, "wait": ui.ORANGE, "off": ui.RED}[radar.state])
    n = len(radar.planes)
    d.text((248, 34), f"{n} avion{'s' * (n > 1)}", font=ui.SMALL, fill=ui.DIM, anchor="lm")
    for i, p in enumerate(radar.planes[:5]):
        d.text((248, 54 + i * 31), p["name"], font=ui.SMALL, fill=color(p), anchor="lm")
        d.text((248, 69 + i * 31), altitude(p), font=ui.LABEL, fill=ui.DIM, anchor="lm")
    d.text((248, 214), f"↔ {reach} km", font=ui.SMALL, fill=ui.FG, anchor="lm")
    if not radar.exact:
        d.text((248, 230), "centre estimé", font=ui.LABEL, fill=ui.ORANGE, anchor="lm")
    return im


def oled(radar):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    near = next((p for p in radar.planes if p["pos"]), None)
    if radar.state == "off" or near is None:
        n = len(radar.planes)
        big, small = (("SDR", "clé absente ou occupée") if radar.state == "off" else
                      ("RADAR", f"{n} avion{'s' * (n > 1)} sans position" if n else "en écoute sur 1090 MHz"))
        d.text((64, 22), big, font=ui.OLED_BIG, fill=1, anchor="mm")
        d.text((64, 48), small, font=ui.OLED_SMALL, fill=1, anchor="mm")
        return im
    x, y = near["xy"]
    point = ui.POINTS[round(math.degrees(math.atan2(x, y)) / 45) % 8]
    d.text((0, 12), near["name"], font=ui.OLED_BIG, fill=1, anchor="lm")
    d.text((0, 36), f"{'' if radar.exact else '~'}{near['dist']:.0f} km {point}", font=ui.OLED_BIG, fill=1, anchor="lm")
    d.text((0, 62), altitude(near), font=ui.OLED_SMALL, fill=1, anchor="ls")
    d.text((127, 62), f"{near['speed'] or '--'} km/h", font=ui.OLED_SMALL, fill=1, anchor="rs")
    return im


def key_present():
    return any(Path(f).read_text().strip() == "0bda" and Path(f).with_name("idProduct").read_text().strip() in KEYS
               for f in glob.glob("/sys/bus/usb/devices/*/idVendor"))


def parse_position(text):
    """« latitude, longitude » en degrés décimaux, ou None si le texte est vide ou faux."""
    try:
        lat, lon = map(float, text.replace(",", " ").split())
        return (lat, lon) if abs(lat) <= 85 and abs(lon) <= 180 else None  # 85° : limite des cartes web
    except ValueError:
        return None


def load_position():
    return parse_position(POSITION.read_text()) if POSITION.exists() else None


def centre(gps, fixed, saved):
    """Centre du radar, ou None s'il faut l'estimer. fixed : config.ini ; saved : dernière position du GPS."""
    if gps.pos and (gps.state != "off" or not fixed):  # branché, même si le signal est perdu un moment
        return gps.pos[:2]
    return fixed or saved


def main():
    import atexit
    import signal

    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106

    from gps import GPS
    from main import TFT

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    # un avion bouge n'importe où : TFT.show compare et renvoie des carreaux au lieu des zones du GPS
    ui.ZONES = [(x, y, x + 40, y + 40) for y in range(0, 240, 40) for x in range(0, 320, 40)]
    screen = TFT()  # avant l'OLED, voir GPS_LCD/main.py
    atexit.register(screen.clear)
    small = sh1106(spi())
    radar, gps, fond, saved = Radar(), GPS(), Fond(2 * CX, R), load_position()
    text = fond.conf.get("radar", "position", fallback="").strip()
    fixed = parse_position(text)
    if text and not fixed:
        print(f"config.ini : position « {text} » illisible, attendu par exemple : 48.8584, 2.2945")
    proc, retry_at, next_at = None, 0, 0
    while True:
        gps.poll()  # attend 0,2 s au plus
        now = time.monotonic()
        if now < next_at:
            continue
        next_at = now + 1

        here = centre(gps, fixed, saved)
        if here and (not radar.exact or math.hypot(*offset(radar.home, here)) > 0.5):
            radar.home, radar.exact = here, True
            if gps.pos and here == gps.pos[:2]:
                POSITION.write_text("%.5f %.5f\n" % here)

        present = key_present()
        if proc and (not present or proc.poll() is not None):
            proc.kill()
            proc.wait()
            proc = None
        if proc is None and present and now >= retry_at:
            retry_at = now + RETRY
            proc = subprocess.Popen(DUMP1090, cwd=SOURCES, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        planes = []
        if proc:
            try:
                planes = parse(json.load(urllib.request.urlopen(URL, timeout=1)))
                radar.state = "on"
            except (OSError, ValueError):  # dump1090 démarre
                radar.state = "wait"
        else:
            radar.state = "off"
        radar.update(planes, now)
        screen.show(tft(radar, fond))
        small.display(oled(radar))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
