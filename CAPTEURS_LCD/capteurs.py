#!/usr/bin/env python3
"""Capteurs sans fil 433 MHz : une tuile par capteur sur le TFT ILI9341, le dernier reçu sur l'OLED SH1106.

Thermomètres, stations météo, détecteurs… sont décodés par rtl_433 (clé RTL-SDR). Le pilote des écrans est celui
de ../GPS_LCD, le lancement du décodeur celui de ../MESSAGES_LCD. Noms et réglages sont dans config.ini.
"""
import configparser
import json
import re
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "GPS_LCD"), str(HERE.parent / "MESSAGES_LCD")]
import ui
from messages import RETRY, START, Decoder, clean, wrap

OLD = 30 * 60      # s sans nouvelle avant de griser un capteur
FORGET = 24 * 3600  # s avant de l'oublier, sauf s'il a un nom dans config.ini
PAGE = 10          # s d'affichage de chaque page quand il y a plus de six capteurs
TILES = [(x, y, x + 158, y + 64) for y in (24, 90, 156) for x in (1, 161)]

READINGS = (  # champ de rtl_433, facteur, présentation ; par ordre d'importance
    (r"temperature(_\d)?_C", 1, "{:.1f} °C"), (r"humidity(_\d)?", 1, "{:.0f} %"), (r"moisture", 1, "sol {:.0f} %"),
    (r"wind_avg_km_h", 1, "vent {:.0f} km/h"), (r"wind_avg_m_s", 3.6, "vent {:.0f} km/h"),
    (r"wind_max_km_h", 1, "rafales {:.0f}"), (r"wind_max_m_s", 3.6, "rafales {:.0f}"),
    (r"rain_mm", 1, "pluie {:.1f} mm"), (r"pressure_hPa", 1, "{:.0f} hPa"), (r"pressure_kPa", .01, "{:.1f} bar"),
    (r"power_W", 1, "{:.0f} W"), (r"energy_kWh", 1, "{:.1f} kWh"), (r"current_A", 1, "{:.1f} A"),
    (r"depth_cm", 1, "{:.0f} cm"), (r"co2_ppm", 1, "CO2 {:.0f} ppm"), (r"pm2_5_ug_m3", 1, "PM2,5 {:.0f}"),
    (r"light_lux", 1, "{:.0f} lux"), (r"uvi", 1, "UV {:.0f}"), (r"strike_count", 1, "{:.0f} éclairs"),
    (r"setpoint_C", 1, "réglé à {:.1f} °C"))
FLAGS = {"motion": ("mouvement", None), "detect_wet": ("eau détectée", "sec"), "closed": ("fermé", "ouvert"),
         "contact_open": ("ouvert", "fermé"), "tamper": ("sabotage", None), "alarm": ("alarme", None)}  # si 1, si 0
WORDS = {"open": "ouvert", "opened": "ouvert", "closed": "fermé", "close": "fermé", "on": "marche", "off": "arrêt",
         "motion": "mouvement"}
META = {"id", "channel", "battery_ok", "flags", "flags1", "flags2", "flags3", "protocol", "sequence", "startup"}  # pas des mesures


def readings(data):
    """Valeurs lisibles d'un message de rtl_433, la plus importante d'abord."""
    out = []
    for pattern, factor, form in READINGS:
        for key, value in data.items():
            if isinstance(value, (int, float)) and re.fullmatch(pattern, key):
                out.append(form.format(value * factor + 0.0).replace(".", ","))
    for key, (yes, no) in FLAGS.items():
        if key in data:
            text = yes if data[key] in (1, "1") else no if data[key] in (0, "0") else None
            out += [text] if text else []
    for key, form in (("state", "{}"), ("event", "{}"), ("command", "{}"), ("cmd", "commande {}"), ("button", "bouton {}")):
        if key in data:
            out.append(form.format(WORDS.get(str(data[key]).lower(), clean(str(data[key])))))
    # mesures sans présentation prévue : montrées telles quelles
    return out or [f"{k} {v}".replace(".", ",") for k, v in data.items() if type(v) in (int, float) and k not in META] or ["signal reçu"]


def battery_low(data):
    return data.get("battery_ok", 1) in (0, "0")


class Sensors:
    """État affiché : dernier message de chaque capteur, écoute en cours."""

    def __init__(self, mhz, names=None, tyres=False):
        self.mhz, self.names, self.tyres = mhz, names or {}, tyres
        self.seen, self.last, self.count, self.state = {}, None, 0, "wait"

    def add(self, line, now=None):
        """Ligne JSON de rtl_433 ; rend le capteur mis à jour, ou None si elle est illisible ou écartée."""
        try:
            data = json.loads(line)
            model = clean(str(data["model"]))
        except (ValueError, KeyError, TypeError):
            return None
        if data.get("type") == "TPMS" and not self.tyres:
            return None
        number = clean(str(data.get("id", "")))
        key = model, number, str(data.get("channel", ""))
        name = self.names.get(number.lower()) or self.names.get(model.lower())
        now = now or time.time()
        old = self.seen.get(key, {"first": now, "data": {}})
        # certains capteurs répartissent leurs mesures sur plusieurs messages : les valeurs précédentes sont gardées
        known = {k: v for k, v in old["data"].items() if re.search(r"_(C|mm|h|s|hPa)$|humidity", k)}
        data = {**known, **data}
        self.last = self.seen[key] = dict(first=old["first"], at=now, data=data, name=name, model=model, number=number)
        self.count += 1
        return self.last

    def shown(self, now=None):
        """Capteurs à afficher : ceux qui ont un nom d'abord, puis par ordre d'arrivée, pour que rien ne saute."""
        now = now or time.time()
        self.seen = {k: s for k, s in self.seen.items() if s["name"] or now - s["at"] < FORGET}
        return sorted(self.seen.values(), key=lambda s: (s["name"] is None, s["first"]))


def label(s, font, width):
    """Nom choisi, sinon modèle raccourci suivi du numéro, qui sert à nommer le capteur dans config.ini."""
    if s["name"]:
        return wrap(s["name"], font, width, 1)[0]
    number = " " + s["number"] if s["number"] else ""
    return wrap(s["model"], font, max(30, width - font.getlength(number)), 1)[0] + number


def tft(sensors, page=0, now=None):
    now = now or time.time()
    im = Image.new("RGB", (320, 240), ui.BG)
    d = ImageDraw.Draw(im)
    shown = sensors.shown(now)
    pages = max(1, -(-len(shown) // len(TILES)))
    page %= pages
    d.ellipse((6, 5, 15, 14), fill={"on": ui.GREEN, "wait": ui.ORANGE, "off": ui.RED}[sensors.state])
    d.text((22, 10), "CAPTEURS", font=ui.TITLE, fill=ui.FG, anchor="lm")
    info = "clé SDR absente ou occupée" if sensors.state == "off" else f"{sensors.mhz:g} MHz".replace(".", ",")
    if pages > 1:
        info += f"   {page + 1}/{pages}"
    d.text((30 + d.textlength("CAPTEURS", font=ui.TITLE), 10), info, font=ui.LABEL,
           fill=ui.RED if sensors.state == "off" else ui.DIM, anchor="lm")
    d.text((314, 10), time.strftime("%H:%M", time.localtime(now)), font=ui.TITLE, fill=ui.FG, anchor="rm")
    if not shown:
        off = sensors.state == "off"
        d.text((160, 120), "clé SDR absente ou occupée" if off else "En écoute", font=ui.H3, fill=ui.RED if off else ui.DIM, anchor="mm")
        if not off:
            d.text((160, 146), "un capteur émet souvent toutes les 30 s à 1 min", font=ui.LABEL, fill=ui.DIM, anchor="mm")
    for s, (x0, y0, x1, y1) in zip(shown[page * len(TILES):], TILES):
        old, values = now - s["at"] > OLD, readings(s["data"])
        d.rectangle((x0, y0, x1, y1), outline=ui.LINE)
        at = time.strftime("%H:%M", time.localtime(s["at"]))
        d.text((x1 - 5, y0 + 10), at, font=ui.LABEL, fill=ui.ORANGE if old else ui.DIM, anchor="rm")
        room = x1 - x0 - 16 - d.textlength(at, font=ui.LABEL)
        d.text((x0 + 6, y0 + 10), label(s, ui.SMALL, room), font=ui.SMALL, fill=ui.BLUE if s["name"] else ui.DIM, anchor="lm")
        low = battery_low(s["data"])
        big = next((f for f in (ui.H2, ui.H3, ui.TITLE) if f.getlength(values[0]) <= 146), ui.LABEL)
        d.text((x0 + 6, y0 + 33), wrap(values[0], big, 146, 1)[0], font=big, fill=ui.OLD if old else ui.FG, anchor="lm")
        if low:
            d.text((x1 - 5, y0 + 54), "pile faible", font=ui.LABEL, fill=ui.RED, anchor="rm")
        rest = wrap(", ".join(values[1:]), ui.LABEL, 88 if low else 146, 1)
        d.text((x0 + 6, y0 + 54), rest[0] if rest else "", font=ui.LABEL, fill=ui.OLD if old else ui.DIM, anchor="lm")
    d.text((6, 231), f"{len(shown)} capteur{'s' * (len(shown) > 1)}", font=ui.LABEL, fill=ui.DIM, anchor="lm")
    d.text((314, 231), f"{sensors.count} réception{'s' * (sensors.count > 1)}", font=ui.LABEL, fill=ui.DIM, anchor="rm")
    return im


def oled(sensors):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    s = sensors.last
    if sensors.state == "off" or not s:
        big, small = ("SDR", "clé absente ou occupée") if sensors.state == "off" else (f"{int(sensors.mhz)} MHz", "en écoute")
        d.text((64, 22), big, font=ui.OLED_BIG, fill=1, anchor="mm")
        d.text((64, 48), small, font=ui.OLED_SMALL, fill=1, anchor="mm")
        return im
    values = readings(s["data"])
    d.text((0, 6), label(s, ui.OLED_SMALL, 94), font=ui.OLED_SMALL, fill=1, anchor="lm")
    d.text((127, 6), time.strftime("%H:%M", time.localtime(s["at"])), font=ui.OLED_SMALL, fill=1, anchor="rm")
    d.text((0, 30), wrap(values[0], ui.OLED_BIG, 128, 1)[0], font=ui.OLED_BIG, fill=1, anchor="lm")
    rest = wrap(", ".join((["pile faible"] if battery_low(s["data"]) else []) + values[1:]), ui.OLED_SMALL, 128, 1)
    d.text((0, 56), rest[0] if rest else "", font=ui.OLED_SMALL, fill=1, anchor="lm")
    return im


def load(path=HERE / "config.ini"):
    """(fréquence, gain, correction, pneus, noms) ; une valeur fausse est signalée et remplacée."""
    conf = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    conf.read(path, encoding="utf-8")

    def number(key, default, low, high):
        text = conf.get("capteurs", key, fallback="").strip().replace(",", ".")
        try:
            if low <= float(text or default) <= high:
                return float(text or default)
        except ValueError:
            pass
        print(f"config.ini : {key} « {text} » illisible ou hors de {low} à {high}, {default} utilisé")
        return default

    tyres = conf.get("capteurs", "pneus", fallback="non").strip().lower() in ("oui", "yes", "1", "true")
    names = {k: v.strip() for k, v in conf["noms"].items() if v.strip()} if conf.has_section("noms") else {}
    return (number("frequence", 433.92, 24, 1766), number("gain", 40, 0, 49.6),
            round(number("correction", 0, -200, 200)), tyres, names)


def command(mhz, gain, ppm):
    return ["rtl_433", "-f", f"{mhz * 1e6:.0f}", "-g", f"{gain:g}", "-p", str(ppm), "-C", "si", "-F", "json"]


def main():
    import atexit
    import signal

    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106

    from main import TFT

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    ui.ZONES = [(0, 0, 320, 23), *((x0 - 1, y0 - 1, x1 + 1, y1 + 1) for x0, y0, x1, y1 in TILES), (0, 222, 320, 240)]
    screen = TFT()  # avant l'OLED, voir GPS_LCD/main.py
    atexit.register(screen.clear)
    small = sh1106(spi())
    mhz, gain, ppm, tyres, names = load()
    sensors, decoder, retry_at, drawn_at = Sensors(mhz, names, tyres), None, 0, 0
    while True:
        now = time.monotonic()
        if decoder is None and now >= retry_at:
            retry_at = now + RETRY
            try:
                decoder, started = Decoder([command(mhz, gain, ppm)]), now
            except OSError as e:
                print(e)
                sensors.state = "off"
        if decoder is None:
            time.sleep(0.5)
        else:
            lines = decoder.lines(0.5)
            if lines is None:
                if sensors.state != "off":
                    print("rtl_433 arrêté, clé SDR absente ou occupée")
                decoder.stop()
                decoder, sensors.state = None, "off"
            else:
                for line in lines:
                    if sensors.add(line):
                        print(line.strip())
                if now - started > START:
                    sensors.state = "on"
        if now - drawn_at >= 1 or decoder is None:
            drawn_at = now
            screen.show(tft(sensors, int(now // PAGE)))
            small.display(oled(sensors))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
