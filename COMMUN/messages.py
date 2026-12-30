"""Ce que partagent ACARS_LCD et APRS_LCD : lancement du décodeur, messages reçus et dessin des deux écrans.

Les derniers messages sont sur le TFT ILI9341, le tout dernier sur l'OLED SH1106. Le pilote des écrans est celui de
../GPS_LCD. ../CAPTEURS_LCD utilise aussi le lancement du décodeur.
"""
import os
import select
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "GPS_LCD"))
import ui

RETRY = 5        # s entre deux lancements d'un décodeur
START = 2        # s sans arrêt pour considérer que le décodeur a bien pris la clé
REPEAT = 60      # s pendant lesquelles un même message (relayé, répété) n'est affiché qu'une fois


def clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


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


class Inbox:
    """État affiché : messages reçus, le plus récent d'abord, et écoute en cours."""

    def __init__(self, title, color, freqs):
        self.title, self.color, self.freqs = title, color, freqs
        self.messages, self.count, self.state = deque(maxlen=20), 0, "wait"

    def add(self, message, now=None):
        message["at"] = now or time.time()
        for old in self.messages:
            if message["at"] - old["at"] < REPEAT and all(message[k] == old[k] for k in ("who", "what", "text")):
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
    d.text((22, 10), box.title, font=ui.TITLE, fill=box.color, anchor="lm")
    d.text((30 + d.textlength(box.title, font=ui.TITLE), 10), f"{mhz(box.freqs)} MHz", font=ui.LABEL, fill=ui.DIM, anchor="lm")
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
        d.rectangle((2, y + 2, 4, y + height - 3), fill=box.color)
        d.text((10, y + 8), m["who"], font=ui.SMALL, fill=box.color, anchor="lm")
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
    return im


def oled(box):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    if not box.messages:
        big, small = ("SDR", "clé absente ou occupée") if box.state == "off" else (box.title, f"en écoute, {mhz(box.freqs[:1])} MHz")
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


def number(conf, section, key, default, low, high):
    """Nombre lu dans config.ini ; une valeur fausse est signalée et remplacée."""
    text = conf.get(section, key, fallback="").strip().replace(",", ".")
    try:
        if low <= float(text or default) <= high:
            return float(text or default)
    except ValueError:
        pass
    print(f"config.ini : {key} « {text} » illisible ou hors de {low} à {high}, {default} utilisé")
    return default


def run(box, parse, commands):
    """Affiche sans fin les messages que parse lit dans les lignes du décodeur lancé par commands."""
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
    decoder, retry_at, drawn_at = None, 0, 0
    while True:
        now = time.monotonic()
        if decoder is None and now >= retry_at:
            retry_at = now + RETRY
            try:
                decoder, started = Decoder(commands), now
            except OSError as e:
                print(e)
                box.state = "off"
        if decoder is None:
            time.sleep(0.5)
        else:
            lines = decoder.lines(0.5)
            if lines is None:
                if box.state != "off":
                    print("décodeur arrêté, clé SDR absente ou occupée")
                decoder.stop()
                decoder, box.state = None, "off"
            else:
                for line in lines:
                    message = parse(line)
                    if message:
                        print(line.strip())
                        box.add(message)
                if now - started > START:
                    box.state = "on"
        if now - drawn_at >= 1 or decoder is None:
            drawn_at = now
            screen.show(tft(box))
            small.display(oled(box))
